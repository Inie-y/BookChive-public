"""When a book was first added (ms epoch), kept in bookchive.db.

The value cannot be rebuilt from raw/, so it must not live in the rebuildable library.db or in a file
inside library/<id>/. It is written once and never changed; a rebuild, a recrawl or a move to dirty/
keeps it.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from core.db_paths import resolve_bookchive_db_path, thread_connection

_cache: dict[str, int] = {}      # values never change once set, so a stale cache can only miss, never lie


def _db_path() -> Path:
    return resolve_bookchive_db_path()


def _connect() -> sqlite3.Connection:
    return thread_connection(_db_path(), "CREATE TABLE IF NOT EXISTS first_added (file_id TEXT PRIMARY KEY, added_ms INTEGER NOT NULL)")


def get(file_id: str) -> int | None:
    if file_id in _cache:
        return _cache[file_id]
    con = _connect()
    if not _cache:                                   # first read in this process: one query loads every book
        _cache.update({fid: int(ms) for fid, ms in con.execute("SELECT file_id, added_ms FROM first_added")})
        if file_id in _cache:
            return _cache[file_id]
    row = con.execute("SELECT added_ms FROM first_added WHERE file_id = ?", (file_id,)).fetchone()   # added by another process since
    if row is None:
        return None
    _cache[file_id] = int(row[0])
    return _cache[file_id]


def set_if_absent(file_id: str, added_ms: int) -> None:
    con = _connect()
    con.execute("INSERT OR IGNORE INTO first_added (file_id, added_ms) VALUES (?, ?)", (file_id, int(added_ms)))
    _cache[file_id] = int(con.execute("SELECT added_ms FROM first_added WHERE file_id = ?", (file_id,)).fetchone()[0])


def forget(file_id: str) -> None:
    """Called when a book is deleted for good, so a later recrawl of it counts as new."""
    _connect().execute("DELETE FROM first_added WHERE file_id = ?", (file_id,))
    _cache.pop(file_id, None)
