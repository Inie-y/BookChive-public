"""Keep the user's own data when a duplicate is replaced (Admin Dupes: "keep this one").

The copy that gets replaced may carry what the user made: highlights, notes, bookmarks, a star rating, the comments
(`comments`, or the legacy `memo` string), a star. user_data_changes() returns the override changes that move all of it to the kept copy:

* highlights / notes / bookmarks are APPENDED to the kept copy's own (which stay first and untouched); an entry the kept copy
  already has (same chapter and same text) is not added twice, and an id that collides with one of the kept copy's is renamed;
* the rating is taken only when the kept copy has none (never overwritten);
* the comments are the kept copy's own (first, untouched) plus every one of the other copy it does not already have (same text);
* the star is set when only the other copy has it.

Pure: works on override dicts (or library-index rows, which carry the merged override keys). Nothing is invented and nothing
that already exists is changed, so the call is safe to repeat.
"""
from __future__ import annotations

from typing import Any

from core.comments import comments_of

LIST_KEYS = ("highlights", "notes", "bookmarks")
_CONTENT_FIELDS = ("chapter", "chapterIndex", "selected_text", "selectedText", "text", "start", "end", "offset", "position")
_NOISE_FIELDS = ("id", "created_at", "updated_at", "createdAt", "updatedAt")


def _items(data: dict, key: str) -> list[dict]:
    value = data.get(key)
    return [dict(item) for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _content_key(item: dict) -> tuple:
    """What makes two entries the same highlight / note / bookmark: where (chapter, offsets) and what text, not their id or time."""
    fields = [(name, str(item.get(name))) for name in _CONTENT_FIELDS if item.get(name) not in (None, "")]
    if fields:
        return tuple(fields)
    return tuple(sorted((k, str(v)) for k, v in item.items() if k not in _NOISE_FIELDS))


def _merge_list(kept_items: list[dict], other_items: list[dict]) -> list[dict]:
    seen = {_content_key(item) for item in kept_items}
    used_ids = {str(item.get("id")) for item in kept_items if item.get("id") is not None}
    merged = list(kept_items)
    for item in other_items:
        key = _content_key(item)
        if key in seen:
            continue
        seen.add(key)
        if item.get("id") is not None and str(item["id"]) in used_ids:
            base, n = str(item["id"]), 2
            while f"{base}-dup{n}" in used_ids:
                n += 1
            item["id"] = f"{base}-dup{n}"
        if item.get("id") is not None:
            used_ids.add(str(item["id"]))
        merged.append(item)
    return merged


def _rating(data: dict) -> float:
    try:
        return float(data.get("rating") or 0)
    except (TypeError, ValueError):
        return 0.0


def user_data_changes(other: dict, kept: dict) -> dict[str, Any]:
    """Override changes that give `kept` the user data of `other` (see the module docstring); {} when there is nothing to move."""
    changes: dict[str, Any] = {}
    for key in LIST_KEYS:
        kept_items, other_items = _items(kept, key), _items(other, key)
        merged = _merge_list(kept_items, other_items)
        if len(merged) != len(kept_items):
            changes[key] = merged
    if _rating(other) > 0 and _rating(kept) <= 0:
        changes["rating"] = other["rating"]
        if other.get("rating_at"):
            changes["rating_at"] = other["rating_at"]
    kept_comments, other_comments = comments_of(kept), comments_of(other)
    known = {comment["text"] for comment in kept_comments}
    new = [comment for comment in other_comments if comment["text"] not in known]
    if new:
        changes["comments"] = kept_comments + new
    if other.get("bookmarked") and not kept.get("bookmarked"):
        changes["bookmarked"] = True
    return changes


def user_data_counts(row: dict) -> dict[str, Any]:
    """What a card shows about a copy: how much of the user's own data it carries."""
    rating = _rating(row)
    return {
        "highlights": len(_items(row, "highlights")),
        "notes": len(_items(row, "notes")),
        "bookmarks": len(_items(row, "bookmarks")),
        "rating": rating if rating > 0 else 0,
        "memo": bool(comments_of(row)),                   # key kept: the Dupes cards label it comment
    }
