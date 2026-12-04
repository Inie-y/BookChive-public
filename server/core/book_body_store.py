"""The processed text of a book in var/book_body.db: its header in book_head, and one compressed row per chapter in
book_chapter (core.book_doc has the parts).

This replaced library/<id>/output.txt (9,850 files, 477 MB), and then one text per book that readers cut into chapters at
rule lines (2026-12-01; a database from before is converted when first opened). It is derived: raw/ -> pipeline (+ the
user's patches) -> these rows, so it can be rebuilt (`manage.py rebuild-all`). Nothing outside core/book_text.py should
call it directly. `modified_ns` and `size` play the part of the old file's mtime and size.
"""
from __future__ import annotations

import time
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
import sqlite3

from core import book_doc
from core.book_doc import BookDoc, Chapter
from core.db_paths import thread_connection
from core.settings import VAR_DIR

_HEAD_SCHEMA = ("CREATE TABLE IF NOT EXISTS book_head (file_id TEXT PRIMARY KEY, header BLOB NOT NULL,"
                " size INTEGER NOT NULL, modified_ns INTEGER NOT NULL)")
_CHAPTER_SCHEMA = ("CREATE TABLE IF NOT EXISTS book_chapter (file_id TEXT NOT NULL, seq INTEGER NOT NULL,"
                   " heading TEXT NOT NULL, body BLOB NOT NULL, PRIMARY KEY (file_id, seq))")
_FILE_NAME = "output.txt"


def _db_path() -> Path:
    return VAR_DIR / "book_body.db"


def _pack(text: str) -> bytes:
    return zlib.compress(text.encode("utf-8"), 6)


def _unpack(blob: bytes) -> str:
    return zlib.decompress(blob).decode("utf-8")


@contextmanager
def _transaction(con: sqlite3.Connection) -> Iterator[None]:
    con.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        con.execute("ROLLBACK")
        raise
    con.execute("COMMIT")


def _put(con: sqlite3.Connection, file_id: str, doc: BookDoc, size: int, modified_ns: int) -> None:
    """Inside a transaction: the book's rows become `doc`."""
    con.execute(
        "INSERT INTO book_head (file_id, header, size, modified_ns) VALUES (?, ?, ?, ?)"
        " ON CONFLICT(file_id) DO UPDATE SET header = excluded.header, size = excluded.size, modified_ns = excluded.modified_ns",
        (file_id, _pack(doc.header), size, modified_ns),
    )
    con.execute("DELETE FROM book_chapter WHERE file_id = ?", (file_id,))
    con.executemany(
        "INSERT INTO book_chapter (file_id, seq, heading, body) VALUES (?, ?, ?, ?)",
        [(file_id, seq, chapter.heading, _pack(chapter.body)) for seq, chapter in enumerate(doc.chapters, 1)],
    )


def _has_text_table(con: sqlite3.Connection) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'book_body'").fetchone() is not None


def _convert_texts(con: sqlite3.Connection) -> None:
    """A database that keeps one text per book (before 2026-12-01) becomes rows of chapters. All or nothing: a book that
    would not read back as the same parts stops the whole conversion."""
    if not _has_text_table(con):
        return
    with _transaction(con):
        if not _has_text_table(con):           # another process converted it while this one waited
            return
        for file_id, blob, size, modified_ns in con.execute("SELECT file_id, body, size, modified_ns FROM book_body"):
            doc = book_doc.from_text(_unpack(blob))
            if book_doc.from_text(book_doc.to_text(doc)) != doc:
                raise RuntimeError(f"book_body.db not converted: {file_id} would not read back as the same chapters")
            _put(con, file_id, doc, size, modified_ns)
        con.execute("DROP TABLE book_body")
    try:
        con.execute("VACUUM")                  # give the old table's space back
    except sqlite3.OperationalError as exc:    # another connection is reading: the space is reused later
        print(f"[book_body_store] converted; not compacted: {exc}")


_ready: set[int] = set()                       # connections whose tables are in place


@contextmanager
def raw_connection() -> Iterator[sqlite3.Connection]:
    con = thread_connection(_db_path(), _HEAD_SCHEMA)
    if id(con) not in _ready:
        con.execute(_CHAPTER_SCHEMA)
        _convert_texts(con)
        _ready.add(id(con))
    yield con


def read_doc(file_id: str) -> BookDoc | None:
    with raw_connection() as con:
        # one statement, so a write in between cannot pair one version's header with another's chapters
        rows = con.execute(
            "SELECT 0, '', header FROM book_head WHERE file_id = ?1"
            " UNION ALL SELECT seq, heading, body FROM book_chapter WHERE file_id = ?1 ORDER BY 1",
            (file_id,),
        ).fetchall()
    if not rows or rows[0][0] != 0:
        return None
    return BookDoc(_unpack(rows[0][2]), [Chapter(heading, _unpack(body)) for _, heading, body in rows[1:]])


def read(file_id: str) -> str | None:
    doc = read_doc(file_id)
    return None if doc is None else book_doc.to_text(doc)


def exists(file_id: str) -> bool:
    with raw_connection() as con:
        return con.execute("SELECT 1 FROM book_head WHERE file_id = ?", (file_id,)).fetchone() is not None


def ids() -> set[str]:
    with raw_connection() as con:
        return {row[0] for row in con.execute("SELECT file_id FROM book_head")}


def stat(file_id: str) -> tuple[int, int] | None:
    """(size in bytes of the text, modified_ns), or None when the book has no text."""
    with raw_connection() as con:
        row = con.execute("SELECT size, modified_ns FROM book_head WHERE file_id = ?", (file_id,)).fetchone()
    return None if row is None else (int(row[0]), int(row[1]))


def write_doc(file_id: str, doc: BookDoc, *, modified_ns: int | None = None, size: int | None = None) -> None:
    stamp = time.time_ns() if modified_ns is None else int(modified_ns)
    length = len(book_doc.to_text(doc).encode("utf-8")) if size is None else int(size)
    with raw_connection() as con, _transaction(con):
        _put(con, file_id, doc, length, stamp)


def write(file_id: str, text: str, *, modified_ns: int | None = None, size: int | None = None) -> None:
    """Take a book written as one text (the renderer's output, a restored output.txt)."""
    write_doc(file_id, book_doc.from_text(text), modified_ns=modified_ns,
              size=len(text.encode("utf-8")) if size is None else size)


def delete(file_id: str) -> None:
    with raw_connection() as con, _transaction(con):
        con.execute("DELETE FROM book_chapter WHERE file_id = ?", (file_id,))
        con.execute("DELETE FROM book_head WHERE file_id = ?", (file_id,))


def stash_into(file_id: str, folder: Path) -> bool:
    """A book folder leaves library/ (trash, dirty/): the text goes with it as folder/output.txt. False when there is none."""
    text = read(file_id)
    if text is None:
        return False
    (Path(folder) / _FILE_NAME).write_text(text, encoding="utf-8")
    delete(file_id)
    return True


def take_from(file_id: str, folder: Path) -> bool:
    """The inverse: folder/output.txt becomes the rows again (its mtime and size are kept) and the file is removed."""
    path = Path(folder) / _FILE_NAME
    try:
        st = path.stat()
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    write(file_id, text, modified_ns=st.st_mtime_ns, size=st.st_size)
    path.unlink()
    return True
