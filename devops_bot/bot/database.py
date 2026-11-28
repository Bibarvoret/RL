"""Простая работа с PostgreSQL: таблицы, запись найденного, статус Slave."""
from __future__ import annotations

import logging
from typing import Any

import psycopg2
from psycopg2 import sql

from config import DB_CONFIG, DB_READ_FROM_REPLICA, REPLICA_CONFIG

logger = logging.getLogger("database")

# Только жёстко заданные имена: пользовательский текст никогда не попадает в SQL.
TABLES = {
    "email": {
        "table": "emails",
        "column": "email",
        "title": "Email-адреса",
    },
    "phone": {
        "table": "phone_numbers",
        "column": "phone_number",
        "title": "Номера телефонов",
    },
}


def _missing(cfg: dict[str, Any]) -> list[str]:
    return [key for key in ("host", "dbname", "user", "password") if not cfg.get(key)]


def connect(cfg: dict[str, Any]):
    """Открыть соединение. Пароль в логи не попадает."""
    missing = _missing(cfg)
    if missing:
        raise RuntimeError("Не заполнены параметры БД: " + ", ".join(missing))
    return psycopg2.connect(
        host=cfg["host"],
        port=int(cfg.get("port") or 5432),
        dbname=cfg["dbname"],
        user=cfg["user"],
        password=cfg["password"],
        connect_timeout=10,
    )


def read_config() -> dict[str, Any]:
    return REPLICA_CONFIG if DB_READ_FROM_REPLICA else DB_CONFIG


def read_source_label() -> str:
    return "Slave (реплика)" if DB_READ_FROM_REPLICA else "Master"


def fetch_all(kind: str) -> list[tuple[int, str]]:
    """Вернуть до 100 строк таблицы: [(id, значение), ...]."""
    spec = TABLES[kind]
    query = sql.SQL("SELECT id, {} FROM {} ORDER BY id LIMIT 100").format(
        sql.Identifier(spec["column"]),
        sql.Identifier(spec["table"]),
    )
    conn = connect(read_config())
    try:
        with conn.cursor() as cur:
            cur.execute(query)
            return cur.fetchall()
    finally:
        conn.close()


def save_many(kind: str, items: list[str]) -> dict[str, Any]:
    """Записать найденные значения в Master. Дубли пропускаются."""
    spec = TABLES[kind]
    query = sql.SQL(
        "INSERT INTO {} ({}) VALUES (%s) ON CONFLICT ({}) DO NOTHING"
    ).format(
        sql.Identifier(spec["table"]),
        sql.Identifier(spec["column"]),
        sql.Identifier(spec["column"]),
    )

    conn = None
    inserted = 0
    duplicates = 0
    try:
        conn = connect(DB_CONFIG)
        with conn.cursor() as cur:
            for value in items:
                cur.execute(query, (value,))
                if cur.rowcount == 1:
                    inserted += 1
                else:
                    duplicates += 1
        conn.commit()
        logger.info(
            "Запись в БД: тип=%s, добавлено=%d, пропущено дублей=%d",
            kind,
            inserted,
            duplicates,
        )
        return {"ok": True, "inserted": inserted, "duplicates": duplicates}
    except (psycopg2.Error, RuntimeError, OSError) as exc:
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        logger.warning("Ошибка записи в БД: %s", exc)
        return {
            "ok": False,
            "error": str(exc).strip() or exc.__class__.__name__,
        }
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def replication_status() -> str:
    """Короткий SQL-статус Slave для /get_repl_logs."""
    conn = None
    try:
        conn = connect(REPLICA_CONFIG)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT pg_is_in_recovery(), "
                "(SELECT status FROM pg_stat_wal_receiver LIMIT 1)"
            )
            in_recovery, wal_status = cur.fetchone()
        return (
            f"pg_is_in_recovery={in_recovery}; "
            f"wal_receiver={wal_status or 'нет данных'}"
        )
    except (psycopg2.Error, RuntimeError, OSError) as exc:
        logger.warning("Не удалось получить статус реплики: %s", exc)
        return f"Не удалось получить состояние Slave: {exc}"
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
