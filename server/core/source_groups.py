"""One raw file per source document.

Which crawled items share ONE raw file is decided here and nowhere else. Items that come from
the same source url (the sections of one page, the tweets of one thread) stay together; every
other item is its own file. A series url, a channel url or a Joara book url expands into many
posts, and an import file can hold many works -- none of those may be merged by the crawler.
Putting posts into a series is the Merge tab's job (core.merge_suggestions proposes it,
core.series_registry records it); it never rewrites or joins raw files.

Replaces core.cluster.cluster_series, which merged same-author / same-series items into one
multi-chapter file at crawl time (deleted 2026-10-14, user order).
"""
from __future__ import annotations

from typing import Iterable


def source_key(item: dict) -> str:
    """The url that identifies the document an item came from ('' if it has none)."""
    return str(item.get("source_url") or item.get("url") or "").strip()


def _new_group(item: dict, key: str) -> dict:
    return {
        "key": key or str(item.get("title") or ""),
        "author": str(item.get("author") or "").strip(),
        "items": [item],
    }


def group_by_source(items: Iterable[dict]) -> list[dict]:
    """[{'key', 'author', 'items'}] in order of first appearance.

    A `_force_separate` item (a work from an import file) and an item with no url are always
    alone; items sharing one non-empty url are grouped.
    """
    groups: list[dict] = []
    by_url: dict[str, dict] = {}
    for item in items or []:
        key = source_key(item)
        if item.get("_force_separate") or not key:
            groups.append(_new_group(item, key))
            continue
        group = by_url.get(key)
        if group is None:
            group = by_url[key] = _new_group(item, key)
            groups.append(group)
        else:
            group["items"].append(item)
    return groups
