"""A series' comments (한줄평): a LIST, each one added / edited / deleted on its own.

Storage: `comments` in overrides/<file_id>.json, `[{id, text, createdAt}]`, written to every file of the series
(core.series_scope). The old single-string `memo` is migrated on READ (one comment) and never written again: every write
goes through canonical_comment_fields(), so an old client, the Edit page or a phone still sending `memo` replaces the
list with that one comment instead of being silently ignored behind a newer `comments` list.

Pure: no I/O, no imports from core.overrides (which imports this).
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any

MAX_COMMENTS = 100
MAX_TEXT_LEN = 2000
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,40}$")


def _text_id(text: str) -> str:
    """The id of a comment that has none: derived from its text, so the same text gets the same id on every file and device."""
    return "m" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean(value: Any, *, stamp: bool) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []
    out: list[dict[str, str]] = []
    used: set[str] = set()
    for raw in value:
        if isinstance(raw, str):
            raw = {"text": raw}
        if not isinstance(raw, dict):
            continue
        text = str(raw.get("text") or "").strip()[:MAX_TEXT_LEN].strip()
        if not text:
            continue
        given = str(raw.get("id") or "")
        base = given if _ID_RE.match(given) else _text_id(text)
        comment_id, n = base, 2
        while comment_id in used:
            comment_id = f"{base[:36]}-{n}"
            n += 1
        used.add(comment_id)
        created = str(raw.get("createdAt") or "") or (_now() if stamp else "")
        out.append({"id": comment_id, "text": text, "createdAt": created})
        if len(out) >= MAX_COMMENTS:
            break
    return out


def normalize_comments(value: Any) -> list[dict[str, str]]:
    """What may be stored: blank texts dropped, ids valid and unique, a missing time filled in, count and length capped."""
    return _clean(value, stamp=True)


def comments_of(data: dict) -> list[dict[str, str]]:
    """The comments of an override dict / library row. An explicit `comments` list (even an empty one = cleared) wins;
    otherwise the legacy `memo` text is ONE comment. Never invents a time, so repeated reads agree."""
    if isinstance(data.get("comments"), list):
        return _clean(data["comments"], stamp=False)
    return _clean([str(data.get("memo") or "")], stamp=False)


def merge_comment_lists(lists: Iterable[list[dict[str, str]]]) -> list[dict[str, str]]:
    """Union by id (the first one seen wins), oldest first; comments with no time (legacy) come before dated ones."""
    seen: dict[str, dict[str, str]] = {}
    for comment_list in lists:
        for comment in comment_list:
            seen.setdefault(comment["id"], comment)
    return sorted(seen.values(), key=lambda comment: comment["createdAt"])


def series_comments(items: Iterable[dict], series_of: dict[str, str]) -> dict[str, list[dict[str, str]]]:
    """{series id: the union of its members' comments}. A series whose files disagree (comments written file by file
    before this was series-wide) shows every distinct one; files outside any series are not in the map."""
    grouped: dict[str, list[list[dict[str, str]]]] = {}
    for item in items:
        series_id = series_of.get(str(item.get("id") or item.get("file_id") or ""))
        if not series_id:
            continue
        found = comments_of(item)
        if found:
            grouped.setdefault(series_id, []).append(found)
    return {series_id: merge_comment_lists(lists) for series_id, lists in grouped.items()}


def apply_series_comments(items: list[dict], series_of: dict[str, str]) -> None:
    """In place: every item ends with `comments` = its series' union (or its own when it has no series), and never a
    `memo`. An item with no comments at all has no `comments` key, so the payload stays lean."""
    by_series = series_comments(items, series_of)
    for item in items:
        series_id = series_of.get(str(item.get("id") or item.get("file_id") or ""))
        found = by_series[series_id] if series_id in by_series else comments_of(item)
        if found:
            item["comments"] = found
        else:
            item.pop("comments", None)
        item.pop("memo", None)


def canonical_comment_fields(fields: dict) -> dict:
    """`fields` as it may be written: `memo` becomes `comments` and is dropped, an explicit `comments` is normalized (and
    wins over a stray `memo`). Everything else is untouched; a `None` memo / comments means "not sent"."""
    out = dict(fields or {})
    memo = out.pop("memo", None)
    if out.get("comments") is not None:
        out["comments"] = normalize_comments(out["comments"])
    elif memo is not None:
        out["comments"] = normalize_comments([str(memo)])
    else:
        out.pop("comments", None)
    return out
