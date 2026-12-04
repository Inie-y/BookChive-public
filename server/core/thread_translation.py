"""The translation kept under a tweet of a saved thread, beside the original text:

    [translation: ko]
    the translated text
    [/translation]
"""
from __future__ import annotations

import re

_OPEN = re.compile(r"^\[translation: ([A-Za-z-]{2,10})\]\s*$")
_CLOSE = "[/translation]"
_BLOCK_LINE = re.compile(r"^(?:━━|\[(?:tweet_id|date)\b|\[/translation\])")       # a line that would read as thread structure


def block_lines(translation: dict | None) -> list[str]:
    """The lines to write for {"language", "text"}; [] when there is nothing to keep."""
    language = str((translation or {}).get("language") or "")
    text = str((translation or {}).get("text") or "").strip()
    if not text or not _OPEN.match(f"[translation: {language}]"):
        return []
    body = [f" {line}" if _BLOCK_LINE.match(line) else line for line in text.splitlines()]
    return [f"[translation: {language}]", *body, _CLOSE]


def take(lines: list[str]) -> tuple[dict | None, list[str]]:
    """(the translation in a tweet's lines or None, the other lines). A block that is not closed stays as text."""
    for start, line in enumerate(lines):
        opened = _OPEN.match(line)
        if not opened:
            continue
        for end in range(start + 1, len(lines)):
            if lines[end].rstrip() == _CLOSE:
                text = "\n".join(lines[start + 1:end]).strip()
                found = {"language": opened.group(1), "text": text} if text else None
                return found, lines[:start] + lines[end + 1:]
        break
    return None, lines
