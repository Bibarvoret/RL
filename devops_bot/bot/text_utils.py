"""Разбиение длинных ответов и форматирование списков."""
from __future__ import annotations

from collections.abc import Sequence


def split_text(text: str, limit: int = 3500) -> list[str]:
    if limit < 1:
        raise ValueError("limit должен быть положительным")

    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for line in text.splitlines() or [""]:
        while len(line) > limit:
            if current:
                chunks.append("\n".join(current))
                current = []
                current_len = 0
            chunks.append(line[:limit])
            line = line[limit:]

        addition = len(line) + (1 if current else 0)
        if current and current_len + addition > limit:
            chunks.append("\n".join(current))
            current = [line]
            current_len = len(line)
        else:
            current.append(line)
            current_len += addition

    if current:
        chunks.append("\n".join(current))
    return chunks or [""]


def format_found(title: str, items: Sequence[str]) -> str:
    if not items:
        return f"{title} не найдены."
    lines = [f"Найдено: {len(items)}"]
    lines.extend(f"{i}. {item}" for i, item in enumerate(items, 1))
    return "\n".join(lines)


def format_table_rows(
    title: str,
    rows: Sequence[tuple[int, str]],
    source: str = "",
) -> str:
    header = f"{title} ({source})" if source else title
    if not rows:
        return f"{header}: записей нет."
    lines = [f"{header}: {len(rows)}"]
    lines.extend(f"id={row_id} | {value}" for row_id, value in rows)
    return "\n".join(lines)
