"""The continue-reading list (`recentReads`) and how two copies of it merge.

One policy for every place two copies meet: Flask's reader state (api/state_helpers.py), the PC's pull of what the phone
saved (cloudflare_sync._merge_state), the Worker's mergeRecentReads() (server/cloudflare/src/worker.js) and the client's
mergeRecentReadLists() (design/utils.ts): one entry per book, the newest `last_read_at` wins, newest first, 20 at most.
"""
from __future__ import annotations

import datetime
from typing import Any

MAX_RECENT_READS = 20


def recent_read_ms(entry: Any) -> float:
    ts = entry.get('last_read_at') if isinstance(entry, dict) else None
    try:
        return datetime.datetime.fromisoformat(str(ts).replace('Z', '+00:00')).timestamp()
    except (TypeError, ValueError):
        return 0


def merge_recent_reads(a: list | None, b: list | None) -> list:
    """One entry per book_id, keeping whichever side has the newer last_read_at, newest first, capped at 20.

    Flask's _normalise_reader_state() was once the only copy that did not merge: a plain `state.update(data)` let a stale
    device's posted list wipe out a newer stored entry (devlogs/TODO.md, found 2026-09-27)."""
    newest: dict[str, dict] = {}
    for entry in [*(a or []), *(b or [])]:
        if not isinstance(entry, dict) or not entry.get('book_id'):
            continue
        book_id = entry['book_id']
        if book_id not in newest or recent_read_ms(entry) > recent_read_ms(newest[book_id]):
            newest[book_id] = entry
    return sorted(newest.values(), key=recent_read_ms, reverse=True)[:MAX_RECENT_READS]
