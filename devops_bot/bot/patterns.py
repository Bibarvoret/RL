"""Регулярные выражения для поиска данных и проверки пароля."""
from __future__ import annotations

import re
from collections.abc import Iterable

EMAIL_RE = re.compile(
    r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,63}\b",
    re.IGNORECASE,
)

PHONE_RE = re.compile(
    r"""
    (?<!\w)                 # перед номером не буква/цифра/_
    (?:\+7|8)               # +7 или 8
    [\s-]*                  # пробел/дефис после кода
    \(?\d{3}\)?             # код оператора, возможно в скобках
    [\s-]*\d{3}             # первые 3 цифры
    [\s-]*\d{2}             # ещё 2
    [\s-]*\d{2}             # ещё 2
    (?!\w)                  # после номера не буква/цифра/_
    """,
    re.VERBOSE,
)

PASSWORD_RE = re.compile(
    r"""
    ^                        # начало строки
    (?=.*[A-Z])              # хотя бы одна заглавная A-Z
    (?=.*[a-z])              # хотя бы одна строчная a-z
    (?=.*\d)                 # хотя бы одна цифра
    (?=.*[^\w\s])            # хотя бы один спецсимвол, например !@#$%^&*()
    .{8,}                    # не менее 8 любых символов
    $                        # конец строки
    """,
    re.VERBOSE | re.DOTALL,
)

PACKAGE_NAME_RE = re.compile(r"^[A-Z0-9][A-Z0-9.+-]{0,79}$", re.IGNORECASE)


def _unique(items: Iterable[str]) -> list[str]:
    seen = set()
    result = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def find_emails(text: str) -> list[str]:
    return _unique(m.group(0) for m in EMAIL_RE.finditer(text))


def find_phones(text: str) -> list[str]:
    return _unique(m.group(0).strip() for m in PHONE_RE.finditer(text))


def is_strong_password(password: str) -> bool:
    return PASSWORD_RE.fullmatch(password) is not None


def is_valid_package_name(name: str) -> bool:
    return PACKAGE_NAME_RE.fullmatch(name) is not None
