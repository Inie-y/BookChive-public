"""Trim library rows to the fields one screen needs.

A full /api/files/output row is ~1.9 KB (cover, excerpt, stats, paths ...); the Management Edit tab reads 12 of its keys,
so asking for 5000 rows moved 18 MB for ~1.5 MB of use.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

MAX_FIELDS = 40


def parse_fields(raw: str) -> list[str]:
    """'id, title,,author' -> ['id', 'title', 'author'] (at most MAX_FIELDS, order kept, no repeats)."""
    seen: dict[str, None] = {}
    for part in raw.split(","):
        name = part.strip()
        if name:
            seen.setdefault(name, None)
    return list(seen)[:MAX_FIELDS]


def project_rows(rows: Iterable[Mapping[str, Any]], fields: Iterable[str]) -> list[dict[str, Any]]:
    """Each row reduced to `fields`; a field a row lacks is simply absent."""
    keep = tuple(fields)
    return [{key: row[key] for key in keep if key in row} for row in rows]
