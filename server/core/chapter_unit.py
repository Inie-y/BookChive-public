"""Per-work chapter unit (화/권/부/장/편) inferred from the chapters' own titles.

The library list/hero labels show a chapter count. A fixed unit is wrong for
some works (a 권-style collection is not "N화"), so the unit is detected per
work and the DEFAULT IS NO UNIT (empty string -> the UI shows a bare number).
Conservative on purpose: a unit counts only when it opens a title or subtitle
as "N<unit>" / "제N<unit>" and is not glued to a following word, and it must
cover at least half of the chapters.
"""
import re
from collections import Counter
from typing import Any

_UNITS = "화권부장편"
_UNIT_RE = re.compile(rf"^[\[\(]?\s*(?:제\s*)?\d+\s*([{_UNITS}])(?![가-힣A-Za-z0-9])")


def _unit_of_text(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    m = _UNIT_RE.match(text.strip())
    return m.group(1) if m else ""


def detect_chapter_unit(chapters: list[Any]) -> str:
    """Most frequent unit across `chapters` (dicts with title/subtitle), or ''
    when fewer than half of the chapters carry one."""
    if not chapters:
        return ""
    found: Counter[str] = Counter()
    for chapter in chapters:
        if not isinstance(chapter, dict):
            continue
        unit = _unit_of_text(chapter.get("title")) or _unit_of_text(chapter.get("subtitle"))
        if unit:
            found[unit] += 1
    if not found:
        return ""
    unit, hits = found.most_common(1)[0]
    return unit if hits * 2 >= len(chapters) else ""
