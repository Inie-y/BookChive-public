"""Parts of one work that share a title and are numbered only in the subtitle (user 2026-11-29).

"술래놀이" / "하나" and "술래놀이" / "둘": same author, the same title, no series id and no episode mark in the title, so
no title rule groups them. Used by core.merge_suggestions (grouping) and core.series_order (reading order).
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict

_WORDS = ("하나", "둘", "셋", "넷", "다섯", "여섯", "일곱", "여덟", "아홉", "열")
_COUNTERS = ("첫", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉", "열")   # "<counter> 번째"
_PARTS = {"상": 1, "上": 1, "중": 2, "中": 2, "하": 3, "下": 3}
_NUMBER_RE = re.compile(r"(\d{1,3})\s*[화편부장]?\.?")


def _clean(subtitle: str) -> str:
    return unicodedata.normalize("NFC", str(subtitle or "")).strip()


def word_number(subtitle: str) -> int | None:
    """1 for "하나" / "첫 번째", 2 for "둘" / "두번째" ...; None for anything else."""
    text = _clean(subtitle).rstrip(".")
    if text in _WORDS:
        return _WORDS.index(text) + 1
    counter = text.removesuffix("번째").strip() if text.endswith("번째") else ""
    return _COUNTERS.index(counter) + 1 if counter in _COUNTERS else None


def part_mark(subtitle: str) -> str:
    """The subtitle when it is only a part mark (상/중/하, 上/中/下), else ""."""
    text = _clean(subtitle)
    return text if text in _PARTS else ""


def subtitle_rank(subtitle: str) -> int | None:
    """The place a subtitle names when it is NOTHING BUT an order mark, else None."""
    if part_mark(subtitle):
        return _PARTS[part_mark(subtitle)]
    number = _NUMBER_RE.fullmatch(_clean(subtitle))
    return int(number.group(1)) if number else word_number(subtitle)


def _written_title(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")).lower())


def open_ordinal_subtitle_groups(groups: dict, loose: list[dict]) -> None:
    """Open an `ordinal:` group, in place, for books in no group yet that share a known author and the exact title and
    name at least two DIFFERENT places in their subtitles. The same place twice is a duplicate, not a series."""
    grouped = {id(m) for members in groups.values() for m in members}
    same: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for book in loose:
        if id(book) not in grouped and subtitle_rank(book.get("subtitle")) is not None:
            same[(str(book.get("author") or "").strip(), _written_title(book.get("title")))].append(book)
    for (author, title), members in same.items():
        if title and len({subtitle_rank(m.get("subtitle")) for m in members}) >= 2:
            groups[(author, f"ordinal:{title}")] = members
