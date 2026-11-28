"""Отдельный Telegram-бот для PostgreSQL: таблицы, логи репликации, запись найденного."""
from __future__ import annotations

import logging
import tempfile
from functools import wraps
from pathlib import Path

import telebot
from telebot import types

from config import OUTBOX_DIR, TOKEN, setup_logging
from database import TABLES, fetch_all, read_source_label, save_many
from patterns import find_emails, find_phones
from replication_logs import get_repl_logs
from text_utils import format_found, format_table_rows, split_text
from monitoring import (
    APT_ALL_COMMAND,
    COMMAND_HELP as MONITOR_HELP,
    MONITOR_COMMANDS,
    apt_search_command,
    run_ssh,
)

setup_logging()
logger = logging.getLogger("bot")

# validate_token=False: понятная ошибка в main(), а не падение при пустом .env.
telegram_bot = telebot.TeleBot(TOKEN, validate_token=False)

COMMAND_DESCRIPTIONS = {
    "start": "Запустить бота",
    "help": "Показать список команд",
    "cancel": "Отменить текущий диалог",
    "find_email": "Найти email в тексте и предложить записать в БД",
    "find_phone_number": "Найти телефоны в тексте и предложить записать в БД",
    "get_emails": "Показать email-адреса из таблицы",
    "get_phone_numbers": "Показать номера телефонов из таблицы",
    "get_repl_logs": "Логи репликации из /var/log/postgresql/",
    **MONITOR_HELP,
}

SAVE_EMAIL = "save:email"
SAVE_PHONE = "save:phone"
CANCEL_SAVE = "cancel_save"
CALLBACK_DATA = {SAVE_EMAIL, SAVE_PHONE, CANCEL_SAVE}
MAX_FOUND_ITEMS = 50
MAX_MESSAGES = 12

# Простое in-memory состояние: (chat_id, user_id) -> состояние / ожидающие записи.
STATES: dict[tuple[int, int], str] = {}
PENDING: dict[tuple[int, int], dict] = {}


def state_key(message) -> tuple[int, int]:
    user_id = message.from_user.id if message.from_user else 0
    return (message.chat.id, user_id)


def call_key(call) -> tuple[int, int]:
    return (call.message.chat.id, call.from_user.id)


def set_state(message, state: str) -> None:
    STATES[state_key(message)] = state


def get_state(message) -> str | None:
    return STATES.get(state_key(message))


def clear_key(key: tuple[int, int]) -> None:
    STATES.pop(key, None)
    PENDING.pop(key, None)


def clear_state(message) -> None:
    clear_key(state_key(message))


def extract_command(message) -> str:
    first = (message.text or "").split(maxsplit=1)[0]
    return first.lstrip("/").split("@", 1)[0].lower()


def safe_message(handler):
    @wraps(handler)
    def wrapper(message):
        try:
            return handler(message)
        except Exception:
            logger.exception("Ошибка в обработчике %s", handler.__name__)
            try:
                telegram_bot.reply_to(
                    message, "Внутренняя ошибка. Подробности в logs/bot.log."
                )
            except Exception:
                logger.exception("Не удалось отправить сообщение об ошибке")
    return wrapper


def safe_callback(handler):
    @wraps(handler)
    def wrapper(call):
        try:
            return handler(call)
        except Exception:
            logger.exception("Ошибка в callback %s", handler.__name__)
            try:
                telegram_bot.answer_callback_query(call.id)
            except Exception:
                pass
            try:
                telegram_bot.send_message(
                    call.message.chat.id,
                    "Внутренняя ошибка. Подробности в logs/bot.log.",
                )
            except Exception:
                logger.exception("Не удалось отправить сообщение об ошибке")
    return wrapper


def send_long(chat_id: int, text: str, topic: str = "") -> None:
    if not text.strip():
        telegram_bot.send_message(chat_id, "Данных нет.")
        return

    parts = split_text(text, limit=3500)
    if len(parts) <= MAX_MESSAGES:
        for i, part in enumerate(parts, 1):
            prefix = f"Часть {i}/{len(parts)}\n" if len(parts) > 1 else ""
            telegram_bot.send_message(chat_id, prefix + part)
        return

    OUTBOX_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        suffix=".txt",
        prefix="db-output-",
        dir=OUTBOX_DIR,
        delete=False,
    ) as tmp:
        tmp.write(text)
        path = Path(tmp.name)
    try:
        with path.open("rb") as fh:
            telegram_bot.send_document(
                chat_id,
                fh,
                caption=topic or "Вывод слишком длинный, отправлен файлом.",
            )
    finally:
        path.unlink(missing_ok=True)


def report_save_result(chat_id: int, result: dict) -> None:
    if result.get("ok"):
        inserted = result.get("inserted", 0)
        duplicates = result.get("duplicates", 0)
        text = (
            "✅ Запись в БД выполнена. "
            f"Добавлено: {inserted}. Уже было в таблице: {duplicates}."
        )
    else:
        text = f"❌ Ошибка записи в БД: {result.get('error', 'неизвестная ошибка')}"
    telegram_bot.send_message(chat_id, text)


def finish_save_decision(message, save: bool) -> None:
    key = state_key(message)
    pending = PENDING.get(key)
    clear_key(key)

    if pending is None:
        telegram_bot.reply_to(
            message, "Запрос устарел. Отправьте команду поиска заново."
        )
        return
    if not save:
        telegram_bot.reply_to(message, "Запись в БД отменена.")
        logger.info("Пользователь отказался от записи в БД")
        return

    try:
        telegram_bot.send_chat_action(message.chat.id, "typing")
    except Exception:
        pass
    result = save_many(pending["kind"], pending["items"])
    report_save_result(message.chat.id, result)


def show_found_and_ask(message, kind: str, items: list[str]) -> None:
    key = state_key(message)
    PENDING[key] = {"kind": kind, "items": items}
    set_state(message, "wait_save_choice")

    markup = types.InlineKeyboardMarkup()
    markup.row(
        types.InlineKeyboardButton(
            "💾 Записать в БД",
            callback_data=SAVE_EMAIL if kind == "email" else SAVE_PHONE,
        ),
        types.InlineKeyboardButton(
            "❌ Не записывать", callback_data=CANCEL_SAVE
        ),
    )
    title = TABLES[kind]["title"]
    telegram_bot.reply_to(
        message,
        f"{format_found(title, items)}\n\nЗаписать найденные значения в базу данных?",
        reply_markup=markup,
    )


@telegram_bot.message_handler(commands=["start"])
@safe_message
def start(message):
    clear_state(message)
    logger.info("/start: user_id=%s", message.from_user.id if message.from_user else 0)
    telegram_bot.reply_to(
        message,
        "Я совмещаю PostgreSQL и Linux-мониторинг: показываю таблицы и логи репликации, "
        "собираю состояние Alpine по SSH, нахожу и сохраняю email/телефоны.\nСписок команд: /help",
        reply_markup=types.ReplyKeyboardRemove(),
    )


@telegram_bot.message_handler(commands=["help"])
@safe_message
def help_command(message):
    lines = ["Доступные команды:", ""]
    lines.extend(f"/{cmd} — {desc}" for cmd, desc in COMMAND_DESCRIPTIONS.items())
    lines.append("")
    lines.append(
        "/find_email и /find_phone_number работают в диалоге: команда → текст → "
        "подтверждение записи. Если ничего не найдено, диалог завершается."
    )
    telegram_bot.reply_to(message, "\n".join(lines))


@telegram_bot.message_handler(commands=["cancel"])
@safe_message
def cancel(message):
    key = state_key(message)
    existed = key in STATES or key in PENDING
    clear_key(key)
    telegram_bot.reply_to(
        message,
        "Диалог отменён." if existed else "Нечего отменять.",
        reply_markup=types.ReplyKeyboardRemove(),
    )


@telegram_bot.message_handler(commands=["find_email", "find_phone_number"])
@safe_message
def ask_text(message):
    cmd = extract_command(message)
    prompts = {
        "find_email": "Отправьте текст, в котором нужно найти email-адреса.",
        "find_phone_number": "Отправьте текст, в котором нужно найти номера телефонов.",
    }
    clear_state(message)
    set_state(message, cmd)
    logger.info("Ожидание ввода для /%s", cmd)
    telegram_bot.reply_to(
        message, prompts[cmd], reply_markup=types.ReplyKeyboardRemove()
    )


@telegram_bot.message_handler(commands=["get_emails", "get_phone_numbers"])
@safe_message
def show_table(message):
    clear_state(message)
    cmd = extract_command(message)
    kind = "email" if cmd == "get_emails" else "phone"
    try:
        rows = fetch_all(kind)
    except Exception as exc:
        logger.exception("Ошибка чтения таблицы %s", kind)
        telegram_bot.reply_to(message, f"Ошибка чтения БД: {exc}")
        return

    title = TABLES[kind]["title"]
    text = format_table_rows(title, rows, read_source_label())
    send_long(message.chat.id, text, topic=title)


@telegram_bot.message_handler(commands=["get_repl_logs"])
@safe_message
def repl_logs_command(message):
    clear_state(message)
    try:
        telegram_bot.send_chat_action(message.chat.id, "typing")
    except Exception:
        pass
    output = get_repl_logs()
    send_long(message.chat.id, output, topic="Логи репликации PostgreSQL")


@telegram_bot.message_handler(commands=list(MONITOR_COMMANDS))
@safe_message
def monitoring_command(message):
    clear_state(message)
    cmd = extract_command(message)
    output = run_ssh(MONITOR_COMMANDS[cmd])
    send_long(
        message.chat.id,
        f"/{cmd} — результат мониторинга\n\n{output}",
        topic=f"/{cmd}",
    )


@telegram_bot.message_handler(commands=["get_apt_list"])
@safe_message
def apt_list_command(message):
    clear_state(message)
    set_state(message, "apt_search")
    telegram_bot.reply_to(
        message, "Отправьте имя пакета для поиска или слово all для полного списка."
    )


@telegram_bot.message_handler(content_types=["text"], func=lambda m: get_state(m) is not None)
@safe_message
def process_state(message):
    state = get_state(message)
    raw_text = message.text or ""
    text = raw_text.strip()

    if text.startswith("/"):
        if extract_command(message) == "cancel":
            cancel(message)
        else:
            telegram_bot.reply_to(
                message, "Неизвестная команда. Список команд: /help. Или /cancel."
            )
        return

    if state == "apt_search":
        clear_state(message)
        command = APT_ALL_COMMAND if text.casefold() == "all" else apt_search_command(text)
        output = run_ssh(command)
        send_long(message.chat.id, f"/get_apt_list\n\n{output}", topic="Список пакетов")
        return

    if state in ("find_email", "find_phone_number"):
        if state == "find_email":
            kind, title, items = "email", TABLES["email"]["title"], find_emails(raw_text)
        else:
            kind, title, items = (
                "phone",
                TABLES["phone"]["title"],
                find_phones(raw_text),
            )

        clear_state(message)
        if not items:
            telegram_bot.reply_to(message, format_found(title, []))
            logger.info("/%s: совпадений нет, длина текста=%d", state, len(raw_text))
            return

        items = items[:MAX_FOUND_ITEMS]
        show_found_and_ask(message, kind, items)
        logger.info("/%s: найдено=%d", state, len(items))
        return

    if state == "wait_save_choice":
        answer = text.casefold()
        if answer in {"да", "записать", "save", "+", "💾 записать в бд"}:
            finish_save_decision(message, True)
        elif answer in {"нет", "не надо", "отмена", "cancel", "❌ не записывать"}:
            finish_save_decision(message, False)
        else:
            telegram_bot.reply_to(
                message,
                "Нажмите «Записать в БД» или «Не записывать». Либо отправьте /cancel.",
            )
        return

    clear_state(message)
    telegram_bot.reply_to(message, "Состояние сброшено. Отправьте /help.")


@telegram_bot.callback_query_handler(func=lambda call: call.data in CALLBACK_DATA)
@safe_callback
def save_callback(call):
    key = call_key(call)
    pending = PENDING.get(key)

    try:
        telegram_bot.answer_callback_query(call.id)
    except Exception:
        pass
    try:
        telegram_bot.edit_message_reply_markup(
            call.message.chat.id, call.message.message_id, reply_markup=None
        )
    except Exception:
        pass

    if pending is None:
        telegram_bot.send_message(
            call.message.chat.id, "Запрос устарел. Отправьте команду поиска заново."
        )
        return

    clear_key(key)
    if call.data == CANCEL_SAVE:
        telegram_bot.send_message(call.message.chat.id, "Запись в БД отменена.")
        logger.info("Пользователь отказался от записи в БД")
        return

    result = save_many(pending["kind"], pending["items"])
    report_save_result(call.message.chat.id, result)


@telegram_bot.message_handler(
    content_types=[
        "photo", "document", "audio", "video", "voice", "video_note",
        "animation", "sticker", "location", "contact",
    ],
    func=lambda m: get_state(m) is not None,
)
@safe_message
def non_text_in_state(message):
    telegram_bot.reply_to(
        message, "Сейчас ожидается текст. Отправьте /cancel, чтобы выйти из диалога."
    )


@telegram_bot.message_handler(func=lambda m: True, content_types=["text"])
@safe_message
def fallback(message):
    text = (message.text or "").strip()
    if text.startswith("/"):
        telegram_bot.reply_to(message, "Неизвестная команда. Отправьте /help.")
    else:
        telegram_bot.reply_to(message, "Выберите команду из меню или отправьте /help.")


def token_is_usable(token: str) -> bool:
    return (
        bool(token)
        and token.lower() not in {"token", "your_telegram_bot_token"}
        and token.count(":") == 1
        and not any(char.isspace() for char in token)
    )


def main() -> None:
    if not token_is_usable(TOKEN):
        logger.error("TOKEN не задан или имеет неверный формат. Проверьте .env.")
        raise SystemExit(
            "TOKEN не задан или имеет неверный формат. См. README.md и .env.example."
        )

    logger.info("Бот PostgreSQL запускается")
    try:
        telegram_bot.set_my_commands(
            [types.BotCommand(cmd, desc) for cmd, desc in COMMAND_DESCRIPTIONS.items()]
        )
        logger.info("Меню команд обновлено")
    except Exception as exc:
        logger.warning("Не удалось обновить меню команд: %s", exc)

    try:
        telegram_bot.infinity_polling(timeout=20)
    except KeyboardInterrupt:
        logger.info("Бот остановлен пользователем")


if __name__ == "__main__":
    main()
