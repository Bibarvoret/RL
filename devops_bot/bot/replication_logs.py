"""Логи репликации из /var/log/postgresql/ по SSH с Master и Slave."""
from __future__ import annotations

import logging
import os
import re
import shlex
import socket
import time
from pathlib import Path
from typing import Any

import paramiko

from config import REPL_LOG_LINES, REPL_SSH_CONFIG, SSH_CONFIG
from database import replication_status

logger = logging.getLogger("replication_logs")

# START_REPLICATION / IDENTIFY_SYSTEM появляются при log_replication_commands = on.
# Остальные строки дают запуск/остановку и готовность к соединениям.
# Специально НЕ ищем просто "replication" / "connection received": иначе в вывод
# попадают логические воркеры, локальные psql и все подключения от log_connections.
REPL_LOG_PATTERN = (
    r"received replication command|START_REPLICATION|IDENTIFY_SYSTEM|"
    r"replication connection|replication terminated|replication slot|"
    r"walsender|walreceiver|started streaming WAL|streaming WAL|pg_basebackup|"
    r"standby|primary|"
    r"ready to accept|read-only connections|database system is ready|"
    r"could not receive data|could not send data|"
    r"received (smart|fast|immediate) shutdown request|shutting down|"
    r"database system is shut down"
)

NO_LOGS_HINT = (
    "Событий репликации не найдено в доступных боту log volumes. Проверьте "
    "SHOW logging_collector, SHOW log_directory и SHOW log_replication_commands "
    "на Master, а также права на общий каталог/файлы логов "
    "(/var/log/postgresql должен быть доступен боту на чтение)."
)

PATTERN = shlex.quote(REPL_LOG_PATTERN)
LIMIT = str(REPL_LOG_LINES)

# ВАЖНО: ls -1t возвращает НОВЫЕ файлы первыми. Нельзя читать grep'ом все файлы
# подряд и потом делать общий tail: tail возьмёт конец потока, то есть старый
# файл. Поэтому перебираем файлы от новых к старым и останавливаемся на первом,
# где есть совпадения; только если их нет нигде, смотрим .gz и logread.
# postmaster.log исключён: у OpenRC он обычно 0600 и не принадлежит боту.
REPL_LOG_COMMAND = r"""
{
  found=0
  for f in $(ls -1t /var/log/postgresql/*.log /var/log/postgresql/*.csv 2>/dev/null | grep -v 'postmaster\.log$' | head -n 5); do
    lines=$(grep -hiE @@PATTERN@@ "$f" 2>/dev/null | tail -n @@LIMIT@@)
    if [ -n "$lines" ]; then
      printf '%s\n' "$lines"
      found=1
      break
    fi
  done
  if [ "$found" -eq 0 ]; then
    zgrep -hiE @@PATTERN@@ /var/log/postgresql/*.gz 2>/dev/null | tail -n @@LIMIT@@ || true
    if command -v logread >/dev/null 2>&1; then
      logread 2>/dev/null | grep -iE @@PATTERN@@ | tail -n @@LIMIT@@ || true
    fi
  fi
}
""".strip().replace("@@PATTERN@@", PATTERN).replace("@@LIMIT@@", LIMIT)


def _connect_ssh(cfg: dict[str, Any]) -> paramiko.SSHClient:
    client = paramiko.SSHClient()
    client.load_system_host_keys()
    # Для учебных ВМ допустимо; в продакшене используйте known_hosts.
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(
        hostname=cfg["host"],
        port=cfg["port"],
        username=cfg["user"],
        password=cfg["password"],
        timeout=30,
        banner_timeout=30,
        auth_timeout=30,
        look_for_keys=False,
        allow_agent=False,
    )
    return client


def _ssh_hint(exc: BaseException | None) -> str:
    text = str(exc or "")
    if "No existing session" in text or "banner" in text.lower():
        return (
            "SSH-рукопожатие не завершилось: нет баннера SSH-2.0 или KEX не успел. "
            "Проверьте RM_HOST/RM_PORT, отключите VPN/прокси при необходимости, "
            "убедитесь, что sshd запущен."
        )
    return f"Ошибка SSH: {text}"


def _read_logs(cfg: dict[str, Any], label: str) -> str:
    if not cfg["host"] or not cfg["user"] or not cfg["password"]:
        return f"=== {label} ===\nSSH не настроен: проверьте RM_* / RM_REPL_* в .env."

    last_error: BaseException | None = None
    for attempt in range(1, 3):
        client = None
        try:
            client = _connect_ssh(cfg)
            full_command = f"{{ {REPL_LOG_COMMAND}; }} 2>&1"
            _, stdout, _ = client.exec_command(full_command, timeout=25)
            output = stdout.read().decode("utf-8", errors="replace").strip()
            return f"=== {label} ({cfg['host']}) ===\n" + (output or NO_LOGS_HINT)
        except paramiko.AuthenticationException as exc:
            logger.warning("%s: ошибка аутентификации SSH", label)
            return f"=== {label} ===\nОшибка аутентификации SSH: {exc}"
        except (paramiko.SSHException, OSError, socket.timeout, TimeoutError) as exc:
            last_error = exc
            logger.warning("SSH %s попытка %s/2: %s", label, attempt, exc)
            if attempt < 2:
                time.sleep(2)
        finally:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass
    return f"=== {label} ===\n" + _ssh_hint(last_error)


def _read_local_logs(directory: str, label: str) -> str:
    """Читает журналы контейнеров из общих Docker volumes."""
    path = Path(directory)
    files = sorted(
        (p for p in path.glob("*") if p.is_file() and p.name != "postmaster.log"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    pattern = re.compile(REPL_LOG_PATTERN, re.IGNORECASE)
    for file in files[:10]:
        try:
            matches = [line.rstrip() for line in file.read_text(errors="replace").splitlines()
                       if pattern.search(line)]
        except OSError as exc:
            logger.warning("Не удалось прочитать %s: %s", file, exc)
            continue
        if matches:
            return f"=== {label} ===\n" + "\n".join(matches[-REPL_LOG_LINES:])
    return f"=== {label} ===\n" + NO_LOGS_HINT


def get_repl_logs() -> str:
    if os.getenv("USE_LOCAL_REPL_LOGS", "").strip().lower() in {"1", "true", "yes", "on"}:
        return "\n\n".join([
            _read_local_logs(os.getenv("MASTER_LOG_DIR", "/var/log/postgresql/master"), "Master"),
            _read_local_logs(os.getenv("REPLICA_LOG_DIR", "/var/log/postgresql/replica"), "Slave"),
            "=== Состояние Slave (SQL) ===\n" + replication_status(),
        ])

    parts = [_read_logs(SSH_CONFIG, "Master")]

    slave_host = REPL_SSH_CONFIG["host"]
    if slave_host and slave_host != SSH_CONFIG["host"]:
        parts.append(_read_logs(REPL_SSH_CONFIG, "Slave"))
    else:
        parts.append(
            "=== Slave ===\nВторой SSH-хост не опрашивался: "
            "DB_REPL_HOST/RM_REPL_HOST не задан или совпадает с RM_HOST."
        )

    parts.append("=== Состояние Slave (SQL) ===\n" + replication_status())
    return "\n\n".join(parts)
