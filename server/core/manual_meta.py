"""What an UPLOADED text file says about itself: the post date, the view count and hashtags near its top.

A crawled post gets these from the platform; an uploaded one has no crawler, but a saved post usually still carries
them as header lines ("2026. 6. 8. · 어영부영", "조회 5,854", "#오메가 #해앤달"). detect_post_info() reads only the
first lines (a date inside the story is not the post date), accepts only recognisable shapes, and returns nothing for
the rest -- no guessing. The import preview shows the result pre-filled; the user confirms or edits before it is saved.
Pure: no I/O.
"""
from __future__ import annotations

import re
from datetime import datetime

HEADER_LINES = 40            # non-empty lines inspected
MAX_TAGS = 12

_DATE_PATTERNS = (
    re.compile(r"(?<!\d)(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일"),
    re.compile(r"(?<!\d)(\d{4})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})(?!\d)"),
)
# A date line is a short header line: the date, optionally with a time / "작성일" / a name / a "· subtitle" -- not a
# sentence of story text that happens to contain one.
_LINE_MAX_CHARS = 60
_SENTENCE_END_RE = re.compile(r"[다요죠까.!?]\s*$")
_VIEWS_RES = (
    re.compile(r"(?:조회수?|views?)\s*[:：]?\s*([\d][\d,]*(?:\.\d+)?)\s*([천만])?", re.IGNORECASE),
    re.compile(r"([\d][\d,]*(?:\.\d+)?)\s*([천만])?\s*조회"),
)
_UNIT = {"천": 1_000, "만": 10_000}
_TAG_TOKEN_RE = re.compile(r"^#([^\s#]+)$")


def _valid_date(year: int, month: int, day: int) -> str:
    if not 2000 <= year <= 2100:
        return ""
    try:
        datetime(year, month, day)
    except ValueError:
        return ""
    return f"{year:04d}.{month:02d}.{day:02d}"


def _date_from_line(line: str) -> str:
    if len(line) > _LINE_MAX_CHARS and not _VIEWS_RES[0].search(line):
        return ""
    for pattern in _DATE_PATTERNS:
        match = pattern.search(line)
        if not match:
            continue
        date = _valid_date(*(int(g) for g in match.groups()))
        if not date:
            continue
        rest = (line[:match.start()] + " " + line[match.end():]).strip()
        if _SENTENCE_END_RE.search(rest) and len(rest) > 12:      # "오늘은 2024년 1월 2일이었다. 우리는 걸었다."
            return ""
        return date
    return ""


def _views_from_line(line: str) -> int | None:
    for pattern in _VIEWS_RES:
        match = pattern.search(line)
        if not match:
            continue
        number = float(match.group(1).replace(",", ""))
        unit = _UNIT.get(match.group(2) or "", 1)
        views = int(round(number * unit))
        if views > 0:
            return views
    return None


def _tags_from_line(line: str) -> list[str]:
    tokens = line.split()
    if not tokens or not all(_TAG_TOKEN_RE.match(t) for t in tokens):
        return []
    return [_TAG_TOKEN_RE.match(t).group(1) for t in tokens]


def detect_post_info(text: str) -> dict:
    """{'date': 'YYYY.MM.DD' | '', 'view_count': int | None, 'tags': [..]} from the top of an uploaded file."""
    date, views, tags = "", None, []
    seen = 0
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        seen += 1
        if seen > HEADER_LINES:
            break
        if not date:
            date = _date_from_line(line)
        if views is None:
            views = _views_from_line(line)
        for tag in _tags_from_line(line):
            if tag not in tags and len(tags) < MAX_TAGS:
                tags.append(tag)
    return {"date": date, "view_count": views, "tags": tags}
