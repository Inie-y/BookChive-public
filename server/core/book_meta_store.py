"""The facts about a book (title, author, tags, chapters, assets, ...): one row per book in var/book_meta.db.

This replaced library/<id>/metadata.json (9,852 files). It is a derived layer: raw/ -> pipeline -> this row, so it
can be rebuilt (`manage.py rebuild-all`); it is not part of library.db because that file is swapped and locked
for minutes by the search rebuild. `modified_ns` plays the part of the old file's mtime (the index's "modified").
"""
from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from core.db_paths import thread_connection
from core.settings import VAR_DIR


def _db_path() -> Path:
    return VAR_DIR / "book_meta.db"


_SCHEMA = "CREATE TABLE IF NOT EXISTS book_meta (file_id TEXT PRIMARY KEY, data TEXT NOT NULL, modified_ns INTEGER NOT NULL)"


@contextmanager
def _use() -> Iterator[sqlite3.Connection]:
    yield thread_connection(_db_path(), _SCHEMA)


def _dump(doc: dict[str, Any]) -> str:
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":"))


def read(file_id: str) -> dict[str, Any] | None:
    got = read_with_mtime(file_id)
    return None if got is None else got[0]


def read_with_mtime(file_id: str) -> tuple[dict[str, Any], int] | None:
    """(document, modified_ns), or None when the book has no row or the row is not a JSON object."""
    with _use() as con:
        row = con.execute("SELECT data, modified_ns FROM book_meta WHERE file_id = ?", (file_id,)).fetchone()
    if row is None:
        return None
    try:
        doc = json.loads(row[0])
    except ValueError:
        return None
    return (doc, int(row[1])) if isinstance(doc, dict) else None


def exists(file_id: str) -> bool:
    with _use() as con:
        return con.execute("SELECT 1 FROM book_meta WHERE file_id = ?", (file_id,)).fetchone() is not None


def ids() -> set[str]:
    with _use() as con:
        return {row[0] for row in con.execute("SELECT file_id FROM book_meta")}


def modified_ns(file_id: str) -> int:
    with _use() as con:
        row = con.execute("SELECT modified_ns FROM book_meta WHERE file_id = ?", (file_id,)).fetchone()
    return int(row[0]) if row else 0


def write(file_id: str, doc: dict[str, Any], *, modified_ns: int | None = None) -> None:
    stamp = time.time_ns() if modified_ns is None else int(modified_ns)
    with _use() as con:
        con.execute(
            "INSERT INTO book_meta (file_id, data, modified_ns) VALUES (?, ?, ?)"
            " ON CONFLICT(file_id) DO UPDATE SET data = excluded.data, modified_ns = excluded.modified_ns",
            (file_id, _dump(doc), stamp),
        )


def update(file_id: str, mutate: Callable[[dict[str, Any]], bool | None]) -> bool:
    """Read, change in place, write back, under one write lock (no lost update). False when the book has no row, or when
    `mutate` returns False ("nothing to change": the row and its modified time stay as they are). If `mutate` raises,
    nothing is written and the error propagates."""
    with _use() as con:
        con.execute("BEGIN IMMEDIATE")
        try:
            row = con.execute("SELECT data FROM book_meta WHERE file_id = ?", (file_id,)).fetchone()
            if row is None:
                con.execute("ROLLBACK")
                return False
            doc = json.loads(row[0])
            if mutate(doc) is False:
                con.execute("ROLLBACK")
                return False
            con.execute("UPDATE book_meta SET data = ?, modified_ns = ? WHERE file_id = ?", (_dump(doc), time.time_ns(), file_id))
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
    return True


def delete(file_id: str) -> None:
    with _use() as con:
        con.execute("DELETE FROM book_meta WHERE file_id = ?", (file_id,))


def export_json(file_id: str) -> str | None:
    """The row as the pretty JSON the old metadata.json held (for a folder moved aside to dirty/)."""
    doc = read(file_id)
    return None if doc is None else json.dumps(doc, ensure_ascii=False, indent=2)


_FILE_NAME = "metadata.json"


def stash_into(file_id: str, folder: Path) -> bool:
    """A book folder leaves library/ (trash, dirty/): the row goes with it as folder/metadata.json. False when there is no row."""
    text = export_json(file_id)
    if text is None:
        return False
    (Path(folder) / _FILE_NAME).write_text(text, encoding="utf-8")
    delete(file_id)
    return True


def take_from(file_id: str, folder: Path) -> bool:
    """The inverse: folder/metadata.json becomes the row again (its mtime is kept as modified) and the file is removed."""
    path = Path(folder) / _FILE_NAME
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        stamp = path.stat().st_mtime_ns
    except (OSError, ValueError):
        return False
    if not isinstance(doc, dict):
        return False
    write(file_id, doc, modified_ns=stamp)
    path.unlink()
    return True
