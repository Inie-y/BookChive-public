"""Single source of truth for resolving bookchive.db's on-disk path.

var/bookchive.db is the live, active database (see
core/settings.py::_migrate_var_files()). A repo where that migration never
ran, or skipped because var/bookchive.db already existed by the time it ran,
can still have a stale copy sitting at the repo root. Several modules used to
each hardcode `ROOT / "bookchive.db"` independently instead of preferring
var/ -- silently forking books/absorbed_books/platform_credentials data
across two files (see DEVLOG [Bug P1]). This mirrors the fallback rule db.py
already had right (var/ preferred, root only as a pre-migration fallback).
"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from core.settings import BASE_DIR, VAR_DIR


class _KeepOpen(sqlite3.Connection):
    """close() ends the caller's work (an uncommitted write is discarded, no lock is left) but keeps the connection for the next call."""

    def close(self) -> None:
        if self.in_transaction:
            self.rollback()


_lifecycle_local = threading.local()


def connect_lifecycle_db(path) -> sqlite3.Connection:
    """The lifecycle sqlite DB (bookchive.db / the auth store) with the shared settings: Row results, WAL, synchronous=NORMAL,
    one connection per thread and file. Every caller opens, works, commits and closes; opening a new connection for each of
    those cost 53 ms per registered book in a rebuild (open, an fsync commit, a WAL checkpoint on close). Was 2
    byte-identical `_db()` copies in core/identity.py and core/auth_store.py (2026-09-04, devlogs/TODO.md [Forked code, P3])."""
    conns: dict[str, sqlite3.Connection] = _lifecycle_local.__dict__.setdefault("conns", {})
    con = conns.get(str(path))
    if con is None:
        con = sqlite3.connect(str(path), timeout=10, factory=_KeepOpen)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        conns[str(path)] = con
    elif con.in_transaction:
        con.rollback()                  # a caller that raised before commit() / close(): its half-done write must not ride on the next commit
    return con


def resolve_bookchive_db_path() -> Path:
    """Prefer var/bookchive.db; fall back to the repo-root copy only if
    var/bookchive.db does not exist yet."""
    var_path = VAR_DIR / "bookchive.db"
    root_path = BASE_DIR / "bookchive.db"
    if not var_path.exists() and root_path.exists():
        return root_path
    return var_path


def output_files_id_variants(file_id: str) -> tuple[str, str, str]:
    """The 3 literal forms bookchive.db's output_files.id might be stored
    as for one app-wide extension-less file_id: bare, '.txt'-suffixed,
    '.thread.txt'-suffixed. In practice output_files.id is always one of
    the latter two (see db.py::mark_pending_for_file()'s insert branch and
    db.py::_scan_output_files()) -- but every caller across the app passes
    the extension-less file_id used everywhere else (library/index.json,
    overrides/, etc). A query against output_files.id that only matches the
    bare form silently matches nothing.

    core.chapter_delete.purge_book_from_indexes() and
    scripts/consolidate_series.py both hit this independently (each wrote
    their own exact-match `WHERE id=?`) before this helper existed -- see
    devlogs/TODO.md for the bug history. Use this instead of writing a new
    3-variant tuple by hand.
    """
    file_id = str(file_id or "").strip()
    return (file_id, f"{file_id}.txt", f"{file_id}.thread.txt")


_local = threading.local()


def thread_connection(path: Path, schema: str) -> sqlite3.Connection:
    """One open connection per thread and file, in WAL mode with synchronous=NORMAL, creating `schema` on first use.
    Connecting per call cost 13 ms a read (a WAL database checkpoints when its last connection closes) and a
    default-synchronous commit 12 ms on this disk; a rebuild makes thousands of small calls."""
    conns: dict[str, sqlite3.Connection] = _local.__dict__.setdefault("conns", {})
    con = conns.get(str(path))
    if con is None:
        path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(path), timeout=30, isolation_level=None)      # autocommit; a caller opens its own transaction
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        con.execute(schema)
        conns[str(path)] = con
    return con
