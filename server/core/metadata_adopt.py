"""Fill a kept book's EMPTY metadata from its other copy (Admin Dupes: "keep this one, take its missing info").

A manual (uploaded) copy and a crawled copy of the same post are different records: the crawled one knows the post
date, view count, source URL and tags; the uploaded one may hold the better text. Choosing one used to lose the other's
facts. adopt_missing_metadata() returns the user-override changes that give the kept record what it lacks:

* only EMPTY fields are filled -- a value the kept record already has is never overwritten;
* nothing is invented -- a field the other copy does not have is simply not part of the result;
* the result is override data (date "YYYY.MM.DD", view_count, source, tags), so raw/ and the crawl are untouched.

Works on library-index rows (publishedAt / views / source_url / tags). Pure: no I/O.
"""
from __future__ import annotations

from typing import Any

from core.published_at import normalize_published_at

FIELD_ORDER = ("date", "view_count", "source", "tags")


def _views(value: Any) -> int:
    try:
        return int(str(value).replace(",", "").strip() or 0)
    except (TypeError, ValueError):
        return 0


def _date(row: dict) -> str:
    iso = normalize_published_at(row.get("publishedAt") or row.get("published_at") or row.get("date"))
    return iso[:10].replace("-", ".") if iso else ""


def _source(row: dict) -> str:
    return str(row.get("source_url") or row.get("sourceUrl") or row.get("source") or "").strip()


def adopt_missing_metadata(other: dict, kept: dict) -> dict:
    """Override changes that fill `kept`'s empty date / views / source / tags from `other`."""
    changes: dict = {}
    if not _date(kept) and _date(other):
        changes["date"] = _date(other)
    if _views(kept.get("views")) <= 0 and _views(other.get("views")) > 0:
        changes["view_count"] = _views(other.get("views"))
    if not _source(kept) and _source(other):
        changes["source"] = _source(other)
    other_tags = [str(t).strip() for t in (other.get("tags") or []) if str(t).strip()]
    if not [t for t in (kept.get("tags") or []) if str(t).strip()] and other_tags:
        changes["tags"] = other_tags
    return {key: changes[key] for key in FIELD_ORDER if key in changes}
