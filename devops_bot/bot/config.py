"""Загрузка .env и настройки отдельного бота для PostgreSQL."""
from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _port(name: str, default: int) -> int:
    try:
        return int(_env(name) or default)
    except ValueError:
        return default


def _int(name: str, default: int, minimum: int = 1, maximum: int = 200) -> int:
    try:
        value = int(_env(name) or default)
    except ValueError:
        return default
    return max(minimum, min(maximum, value))


def _bool(name: str, default: bool = False) -> bool:
    value = _env(name).casefold()
    if not value:
        return default
    return value in {"1", "true", "yes", "y", "on", "да"}


TOKEN = _env("TOKEN")

# SSH к Master: читаем /var/log/postgresql/*.log
SSH_CONFIG = {
    "host": _env("RM_HOST"),
    "port": _port("RM_PORT", 22),
    "user": _env("RM_USER"),
    "password": _env("RM_PASSWORD"),
}

# SSH к Slave. Если отдельные RM_REPL_* не заданы, берём хост из DB_REPL_HOST
# и те же учётные данные, что и для Master.
REPL_SSH_CONFIG = {
    "host": _env("RM_REPL_HOST") or _env("DB_REPL_HOST"),
    "port": _port("RM_REPL_PORT", SSH_CONFIG["port"]),
    "user": _env("RM_REPL_USER") or SSH_CONFIG["user"],
    "password": _env("RM_REPL_PASSWORD") or SSH_CONFIG["password"],
}

# Master: сюда пишем найденные email/телефоны и отсюда читаем по умолчанию.
DB_CONFIG = {
    "host": _env("DB_HOST"),
    "port": _port("DB_PORT", 5432),
    "dbname": _env("DB_DATABASE"),
    "user": _env("DB_USER"),
    "password": _env("DB_PASSWORD"),
}

# Slave: состояние репликации и, при DB_READ_FROM_REPLICA=true, чтение таблиц.
REPLICA_CONFIG = {
    "host": _env("DB_REPL_HOST"),
    "port": _port("DB_REPL_PORT", 5432),
    "dbname": _env("DB_DATABASE"),
    "user": _env("DB_REPL_USER"),
    "password": _env("DB_REPL_PASSWORD"),
}

DB_READ_FROM_REPLICA = _bool("DB_READ_FROM_REPLICA", False)
REPL_LOG_LINES = _int("REPL_LOG_LINES", 20)

LOG_DIR = BASE_DIR / "logs"
LOG_FILE = LOG_DIR / "bot.log"
OUTBOX_DIR = LOG_DIR / "outbox"


def setup_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    level_name = (_env("LOG_LEVEL") or "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler = RotatingFileHandler(
        LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()
    root.addHandler(file_handler)
    root.addHandler(console_handler)

    logging.getLogger("telebot").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("paramiko").setLevel(logging.WARNING)
    logging.getLogger("psycopg2").setLevel(logging.WARNING)
