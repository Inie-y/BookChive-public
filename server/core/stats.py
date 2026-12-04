"""Stat, view-count, and metadata field parsing utilities.

Extracted from core/utils.py. Covers raw API values (int/str/None)
and nested metadata dict traversal — no IO, no HTTP.
"""
import re
from typing import Any

# Shared label vocabulary for "this text names a view count" -- used by
# core.merge._consume_chapter_header_lines() (an inline "views: N" line at
# the start of a chapter's body) and the TOC line's "조회수:N" text.
# Found duplicated as two independently-written regexes on 2026-08-27 (one
# per call site, same three label spellings); consolidated here so a future
# new label spelling (e.g. "hit_count") only needs updating in one place.
# Each caller wraps this in its own anchoring/capture group since their
# surrounding text shapes differ (a whole line vs. a value embedded mid-line).
VIEW_COUNT_LABELS = r'조회수|views?|view_count'


def _walk_values(obj: Any) -> Any:
    """Recursively yield (key, value) pairs from nested dicts/lists."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield key, value
            yield from _walk_values(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _walk_values(value)


def int_stat(value: Any) -> int:
    """Parse a raw API stat value (int/str/None) to int. Returns 0 on failure."""
    if value in (None, '', False, True):
        return 0
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0, int(value))
    text = str(value).strip().replace(',', '')
    try:
        return max(0, int(text))
    except Exception:
        return 0


def normalize_view_count(value: Any) -> str:
    """Normalize view count string/number to comma-formatted string. e.g. 1234 → '1,234'"""
    if value in (None, ''):
        return ''
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'{int(value):,}'
    text = str(value).strip()
    m = re.search(r'[\d,]+', text)
    if not m:
        return text
    try:
        return f'{int(m.group(0).replace(",", "")):,}'
    except Exception:
        return text


def first_metadata_value(data: Any, keys: Any) -> str:
    """Return first scalar value from a nested dict matching any key in keys."""
    if not isinstance(data, dict):
        return ''
    for key, value in _walk_values(data):
        if str(key or '') in keys and value not in (None, ''):
            if isinstance(value, (dict, list)):
                continue
            return str(value).strip()
    return ''
