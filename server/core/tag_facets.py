"""Tag counts for the search page: one count per WORK, not per file.

A web novel saved as 300 chapter files used to add 300 to each of its tags, although it is one series.
A work is a series (every file registered under one series id) or, with no series, the file itself.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any


MIN_TAG_WORKS = 2


def latest_added_by_tag(books: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    """{tag: firstAddedAt (ms) of the newest file that carries it}."""
    latest: dict[str, int] = {}
    for book in books:
        try:
            added = int(book.get("firstAddedAt") or 0)
        except (TypeError, ValueError):
            added = 0
        for tag in book.get("tags") or []:
            name = str(tag).strip()
            if name:
                latest[name] = max(latest.get(name, 0), added)
    return latest


def common_tag_counts(
    counts: Mapping[str, int], latest: Mapping[str, int], min_works: int = MIN_TAG_WORKS,
) -> tuple[list[tuple[str, int]], int]:
    """(tags used by >= min_works works, newest-added first then most used then alphabetical; how many rarer tags were left out).
    The count stays in each row (the UI shades by it) but no longer decides the order."""
    common = sorted(
        ((name, n) for name, n in counts.items() if n >= min_works),
        key=lambda item: (-latest.get(item[0], 0), -item[1], item[0]),
    )
    return common, len(counts) - len(common)


def count_tags_by_work(books: Iterable[Mapping[str, Any]], series_of: Mapping[str, str]) -> dict[str, int]:
    """{tag: number of distinct works that carry it}. `series_of` is {file_id: series_id}."""
    works: dict[str, set[str]] = {}
    for n, book in enumerate(books):
        file_id = str(book.get("id") or book.get("file_id") or "")
        work = series_of.get(file_id) or file_id or f"row:{n}"
        for tag in book.get("tags") or []:
            name = str(tag).strip()
            if name:
                works.setdefault(name, set()).add(work)
    return {name: len(members) for name, members in works.items()}
