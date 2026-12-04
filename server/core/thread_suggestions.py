"""Merge suggestions for threads: the thread books of one X account (same handle) form one series."""
from __future__ import annotations

import re
import time
from collections import defaultdict
from typing import Any, Callable

PREFIX = "thread:"
_WORD = re.compile(r"\w")

Row = dict[str, Any]


def handle_of(book: Row) -> str:
    return str(book.get("authorHandle") or "").strip().lower()


def default_title(name: str, handle: str) -> str:
    shown = name if _WORD.search(name or "") else f"@{handle}"
    return f"{shown}'s Thread"


def _root_id(book_id: str) -> int:
    tail = book_id.rsplit(":", 1)[-1]
    return int(tail) if tail.isdigit() else 0


def _meta(book: Row) -> Row:
    modified = int(book.get("modified") or 0)
    return {
        "file_id": book["id"], "title": str(book.get("title") or ""), "subtitle": "",
        "chapterCount": int(book.get("tweetCount") or 1), "charCount": 0,
        "date": time.strftime("%Y-%m-%d", time.localtime(modified)) if modified else "",
        "source_url": "", "series_id": "", "platform": "twitter",
    }


def _joined_series(ids: list[str], registered: dict[str, str | None]) -> tuple[bool, str]:
    """(offer?, series id to join): nothing to offer when all are in one series, or when they span two series."""
    sids = {s for s in registered.values() if s}
    if len(sids) > 1 or (len(sids) == 1 and all(registered.values())):
        return False, ""
    return True, next(iter(sids), "")


def _row(books: list[Row], handle: str, group_key: str, title: str, registered: dict[str, str | None], joins: bool) -> Row:
    ids = [b["id"] for b in books]
    newest = max(books, key=lambda b: int(b.get("modified") or 0))
    name = str(newest.get("displayName") or newest.get("author") or "").strip()
    row: Row = {
        "group_key": group_key,
        "series_title": title or default_title(name, handle),
        "author": name or f"@{handle}",
        "book_ids": ids,
        "titles": [str(b.get("title") or b["id"]) for b in books],
        "kind": "add-to-series" if joins else "consolidate",
        "series_key": f"{PREFIX}{handle}",
        "reason": f"Same X account (@{handle}), {len(ids)} threads",
        "books_meta": [_meta(b) for b in books],
    }
    if joins:
        row["new_book_ids"] = [i for i in ids if not registered[i]]
        row["existing_book_ids"] = [i for i in ids if registered[i]]
    return row


def build_thread_suggestions(
    threads: list[Row],
    is_hidden: Callable[[str, list[str]], bool],
    registered_series_of: Callable[[str], str | None],
    series_title_of: Callable[[str], str],
) -> list[Row]:
    """One suggestion per handle with 2+ thread books that are not all in one series yet.

    A handle whose registered threads sit in two different series is left alone (never move a thread out of a
    series the user made); threads in exactly one series are offered "add to that series".
    """
    by_handle: dict[str, list[Row]] = defaultdict(list)
    for book in threads:
        if handle_of(book):
            by_handle[handle_of(book)].append(book)

    out: list[Row] = []
    for handle, books in sorted(by_handle.items()):
        if len(books) < 2:
            continue
        books.sort(key=lambda b: _root_id(b["id"]))
        ids = [b["id"] for b in books]
        registered = {i: registered_series_of(i) for i in ids}
        offer, sid = _joined_series(ids, registered)
        group_key = f"{'add' if sid else 'consolidate'}:{PREFIX}{handle}"
        if offer and not is_hidden(group_key, ids):
            out.append(_row(books, handle, group_key, series_title_of(sid) if sid else "", registered, bool(sid)))
    return out


def register_thread_group(
    book_ids: list[str], title: str, author: str, registered_series_of: Callable[[str], str | None],
) -> Row:
    """Register the accepted threads as one custom series (or join the one series some of them already have)."""
    from core.series_group import group_into_series

    sids = {registered_series_of(i) for i in book_ids} - {None}
    if len(sids) > 1:
        raise ValueError("these threads already belong to different series")
    ids = sorted(dict.fromkeys(book_ids), key=_root_id)
    return group_into_series(ids, title=title, author=author, series_id=next(iter(sids), "") or "")
