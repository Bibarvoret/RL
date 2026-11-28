"""SSH-команды мониторинга Linux: Debian/Ubuntu/systemd и Alpine/OpenRC."""
from __future__ import annotations

import logging
import shlex
import socket
import time

import paramiko

from config import SSH_CONFIG

logger = logging.getLogger(__name__)

MONITOR_COMMANDS: dict[str, str] = {
    "get_release": "cat /etc/os-release 2>/dev/null || lsb_release -a 2>/dev/null",
    "get_uname": "uname -a",
    "get_uptime": "uptime",
    "get_df": "df -h",
    "get_free": "free -h 2>/dev/null || head -n 10 /proc/meminfo",
    "get_mpstat": (
        "mpstat 1 1 2>/dev/null | grep . || "
        "{ echo 'mpstat не установлен (Debian: apt install sysstat; Alpine: apk add sysstat). /proc/stat:'; "
        "head -n 12 /proc/stat; }"
    ),
    "get_w": (
        "{ echo 'Активные пользовательские сессии:'; "
        "if command -v w >/dev/null 2>&1; then w -h 2>/dev/null; fi | grep . && exit 0; "
        "if command -v who >/dev/null 2>&1; then "
        "who -a 2>/dev/null || who 2>/dev/null; fi | "
        "awk '$1 !~ /^(USER|LOGIN|NAME)$/ && "
        "$0 ~ /(^|[[:space:]])(pts.|tty|console|vc.)/ {print}' | grep . && exit 0; "
        "if command -v users >/dev/null 2>&1; then users 2>/dev/null; fi | grep . && exit 0; "
        "if command -v loginctl >/dev/null 2>&1; then "
        "loginctl list-sessions --no-legend 2>/dev/null; fi | grep . && exit 0; "
        "echo 'Записи об активных сессиях не найдены.'; "
        "echo 'На Alpine: apk add utmps coreutils procps; setup-utmp; reboot; "
        "затем откройте интерактивную SSH-сессию.'; "
        "command -v rc-service >/dev/null 2>&1 && rc-service utmpd status 2>/dev/null || true; "
        "} 2>/dev/null"
    ),
    "get_auths": (
        "last 2>/dev/null | grep -v 'wtmp begins' | head -n 10 | grep . || "
        "journalctl _COMM=sshd -n 100 --no-pager 2>/dev/null | "
        "grep -iE 'Accepted|session opened' | tail -n 10 | grep . || "
        "{ "
        "grep -hiE 'Accepted (password|publickey|keyboard-interactive)|session opened for user' "
        "/var/log/auth.log* /var/log/messages* /var/log/secure* /var/log/syslog* 2>/dev/null | "
        "grep -v 'Binary file' | tail -n 10; "
        "zgrep -hiE 'Accepted (password|publickey|keyboard-interactive)|session opened for user' "
        "/var/log/auth.log*.gz /var/log/messages*.gz 2>/dev/null | tail -n 10; "
        "logread 2>/dev/null | "
        "grep -iE 'Accepted (password|publickey|keyboard-interactive)|session opened for user' | tail -n 10; "
        "} | tail -n 10"
    ),
    "get_critical": (
        "journalctl -p crit -n 5 --no-pager 2>/dev/null | "
        "grep -iE 'crit(ical)?|emerg|alert|panic|fatal|error|failed|fail' | grep . || "
        "{ "
        "grep -hiE '<[0-2]>|crit(ical)?|emerg|alert|panic|fatal|error|failed|fail' "
        "/var/log/messages* /var/log/syslog* /var/log/auth.log* /var/log/secure* 2>/dev/null | "
        "grep -v 'Binary file' | tail -n 5; "
        "zgrep -hiE '<[0-2]>|crit(ical)?|emerg|alert|panic|fatal|error|failed|fail' "
        "/var/log/messages*.gz /var/log/syslog*.gz /var/log/auth.log*.gz 2>/dev/null | tail -n 5; "
        "dmesg 2>/dev/null | "
        "grep -iE 'crit(ical)?|emerg|alert|panic|fatal|error|failed|fail' | tail -n 5; "
        "logread 2>/dev/null | "
        "grep -iE '<[0-2]>|crit(ical)?|emerg|alert|panic|fatal|error|failed|fail' | tail -n 5; "
        "} | tail -n 5"
    ),
    "get_ps": "ps aux | head -n 50",
    "get_ss": (
        "ss -tuln 2>/dev/null | grep . || "
        "netstat -tuln 2>/dev/null || "
        "echo 'Не удалось получить список портов.'"
    ),
    "get_services": (
        "systemctl list-units --type=service --state=running --no-pager 2>/dev/null | grep . || "
        "rc-status --all 2>/dev/null | grep . || "
        "rc-status 2>/dev/null | grep . || "
        "rc-service --list 2>/dev/null | grep . || "
        "rc-update show 2>/dev/null | grep . || "
        "service --status-all 2>/dev/null | grep . || "
        "echo 'Не удалось получить список сервисов.'"
    ),
}

COMMAND_HELP: dict[str, str] = {
    "get_release": "Информация о релизе ОС",
    "get_uname": "Архитектура, имя хоста и версия ядра",
    "get_uptime": "Время работы системы",
    "get_df": "Состояние файловой системы",
    "get_free": "Состояние оперативной памяти",
    "get_mpstat": "Производительность CPU",
    "get_w": "Активные сессии пользователей (w/who/users + utmps)",
    "get_auths": "Последние 10 входов (last/логи/logread)",
    "get_critical": "Последние 5 критических событий (journal/syslog)",
    "get_ps": "Запущенные процессы",
    "get_ss": "Используемые порты",
    "get_apt_list": "Все пакеты или поиск (apk/dpkg)",
    "get_services": "Сервисы systemd/OpenRC",
}

# Имена APT_ALL_COMMAND / apt_search_command оставлены от задания /get_apt_list.
# Внутри автоматически выбирается apk (Alpine), dpkg-query или apt (Debian/Ubuntu).
APT_ALL_COMMAND = (
    "if command -v apk >/dev/null 2>&1; then "
    "(apk info -v 2>/dev/null || apk list --installed 2>/dev/null) | sort; "
    "elif command -v dpkg-query >/dev/null 2>&1; then "
    r"dpkg-query -W -f='${binary:Package}\n' 2>/dev/null | sort; "
    "else apt list --installed 2>/dev/null | sort; fi"
)


def apt_search_command(name: str) -> str:
    quoted = shlex.quote(name)
    return (
        "if command -v apk >/dev/null 2>&1; then "
        "(apk info -vv 2>/dev/null || apk list --installed 2>/dev/null) "
        f"| grep -F -i -- {quoted} | head -n 50; "
        "elif command -v dpkg-query >/dev/null 2>&1; then "
        r"dpkg-query -W -f='${binary:Package}\t${Version}\n' 2>/dev/null "
        f"| grep -F -i -- {quoted} | head -n 50; "
        "else apt list --installed 2>/dev/null "
        f"| grep -F -i -- {quoted} | head -n 50; fi"
    )


# Небольшие ВМ и Alpine с UseDNS=yes иногда поздно отдают SSH-баннер.
# 10 секунд на handshake было мало; даём 30 и один повтор.
SSH_CONNECT_ATTEMPTS = 2
SSH_CONNECT_TIMEOUT = 30
SSH_BANNER_TIMEOUT = 30
SSH_AUTH_TIMEOUT = 30


def _connect_ssh() -> paramiko.SSHClient:
    client = paramiko.SSHClient()
    client.load_system_host_keys()
    # Для учебной ВМ допустимо autos-add host key. Для продакшена используйте known_hosts.
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(
        hostname=SSH_CONFIG["host"],
        port=SSH_CONFIG["port"],
        username=SSH_CONFIG["user"],
        password=SSH_CONFIG["password"],
        timeout=SSH_CONNECT_TIMEOUT,
        banner_timeout=SSH_BANNER_TIMEOUT,
        auth_timeout=SSH_AUTH_TIMEOUT,
        look_for_keys=False,
        allow_agent=False,
    )
    return client


def _handshake_hint(exc: BaseException) -> str:
    text = str(exc)
    if "No existing session" in text or "banner" in text.lower():
        return (
            "SSH-рукопожатие не завершилось: sshd не прислал баннер или KEX не успел "
            "за отведённое время. Проверьте RM_HOST/RM_PORT (должен быть SSH-порт), "
            "что sshd запущен, firewall, UseDNS/MaxStartups. Проверьте вручную: ssh -vvv."
        )
    return f"Ошибка SSH: {text}"


def run_ssh(command: str, timeout: int = 25) -> str:
    missing = [key for key in ("host", "user", "password") if not SSH_CONFIG[key]]
    if missing:
        logger.warning("SSH не настроен, не заполнены: %s", ", ".join(missing))
        return "SSH не настроен. Заполните RM_HOST, RM_PORT, RM_USER и RM_PASSWORD в .env."

    logger.info(
        "SSH: %s@%s:%s",
        SSH_CONFIG["user"],
        SSH_CONFIG["host"],
        SSH_CONFIG["port"],
    )

    client = None
    last_error: BaseException | None = None

    for attempt in range(1, SSH_CONNECT_ATTEMPTS + 1):
        try:
            client = _connect_ssh()
            break
        except paramiko.AuthenticationException as exc:
            logger.warning("Ошибка аутентификации SSH: %s", exc)
            return "Ошибка аутентификации SSH. Проверьте RM_USER и RM_PASSWORD."
        except (paramiko.SSHException, OSError, socket.timeout, TimeoutError) as exc:
            last_error = exc
            logger.warning("SSH попытка %s/%s: %s", attempt, SSH_CONNECT_ATTEMPTS, exc)
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass
                client = None
            if attempt < SSH_CONNECT_ATTEMPTS:
                time.sleep(2)

    if client is None:
        logger.error("SSH-подключение не удалось: %s", last_error)
        return _handshake_hint(last_error or Exception("неизвестная ошибка"))

    try:
        full_command = f"{{ {command}; }} 2>&1"
        _, stdout, _ = client.exec_command(full_command, timeout=timeout)
        output = stdout.read().decode("utf-8", errors="replace").strip()
        code = stdout.channel.recv_exit_status()
        logger.info("SSH: код=%s, символов=%s", code, len(output))

        if code != 0:
            return f"Команда завершилась с кодом {code}.\n{output or '(вывода нет)'}"
        return output or "Команда выполнена, но вывода нет."
    except (socket.timeout, TimeoutError):
        logger.exception("Таймаут выполнения SSH-команды")
        return "Превышено время ожидания выполнения SSH-команды."
    except (paramiko.SSHException, OSError) as exc:
        logger.exception("Ошибка при выполнении SSH-команды")
        return f"Ошибка SSH при выполнении команды: {exc}"
    except Exception as exc:
        logger.exception("Непредвиденная ошибка SSH")
        return f"Непредвиденная ошибка: {exc}"
    finally:
        client.close()
