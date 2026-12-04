"""The one gateway to a book's processed text.

A library entity's text is the path LIBRARY_DIR/<id>/output.txt. That path is only the book's handle now: the text itself is in
var/book_body.db (core.book_body_store) and nothing is written under library/<id>/ for it. Every other path (a raw thread file,
an output.txt inside dirty/ or trash/) is still a plain file. Read, test, stat, write and delete the text only through here, so
the two kinds of path behave the same for the caller.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import NamedTuple

from core import book_body_store, book_doc, settings
from core.book_doc import BookDoc
from core.utils import read_text_safely

OUTPUT_NAME = "output.txt"


class TextStat(NamedTuple):
    """What a caller used os.stat() for: size and modified time."""
    st_size: int
    st_mtime_ns: int

    @property
    def st_mtime(self) -> float:
        return self.st_mtime_ns / 1e9


def library_id(path: str | Path) -> str | None:
    """The book id when `path` is LIBRARY_DIR/<id>/output.txt, else None."""
    p = Path(path)
    if p.name != OUTPUT_NAME:
        return None
    library = settings.LIBRARY_DIR
    if p.parent.parent == library:
        return p.parent.name
    try:
        if os.path.normcase(str(p.parent.parent.resolve())) == os.path.normcase(str(library.resolve())):
            return p.parent.name
    except OSError:
        pass
    return None


def read(path: str | Path, fallback: str = "") -> str:
    book_id = library_id(path)
    if book_id is None:
        return read_text_safely(Path(path), fallback)
    text = book_body_store.read(book_id)
    return fallback if text is None else text


def read_doc(path: str | Path) -> BookDoc:
    """The header and chapters; a book without text has an empty header and no chapters."""
    book_id = library_id(path)
    if book_id is None:
        return book_doc.from_text(read_text_safely(Path(path), ""))
    return book_body_store.read_doc(book_id) or BookDoc("")


def write_doc(path: str | Path, doc: BookDoc) -> None:
    book_id = library_id(path)
    if book_id is None:
        write(path, book_doc.to_text(doc))
    else:
        book_body_store.write_doc(book_id, doc)


def library_ids() -> set[str]:
    """Every book that has text: one query, for a caller that would otherwise ask exists() once per book."""
    return book_body_store.ids()


def exists(path: str | Path, known_ids: set[str] | None = None) -> bool:
    """`known_ids` (from library_ids()) answers a library path from memory."""
    book_id = library_id(path)
    if book_id is None:
        return Path(path).exists()
    return book_id in known_ids if known_ids is not None else book_body_store.exists(book_id)


def stat(path: str | Path) -> TextStat:
    """Like os.stat for the two fields that matter; FileNotFoundError when there is no text."""
    book_id = library_id(path)
    if book_id is None:
        st = Path(path).stat()
        return TextStat(st.st_size, st.st_mtime_ns)
    got = book_body_store.stat(book_id)
    if got is None:
        raise FileNotFoundError(f"no text stored for {book_id}")
    return TextStat(got[0], got[1])


def write(path: str | Path, text: str) -> None:
    book_id = library_id(path)
    if book_id is None:
        from core.library_store import write_text_atomic
        write_text_atomic(Path(path), text)
    else:
        book_body_store.write(book_id, text)


def delete(path: str | Path) -> None:
    book_id = library_id(path)
    if book_id is None:
        Path(path).unlink(missing_ok=True)
    else:
        book_body_store.delete(book_id)


def copy_to(path: str | Path, dest: str | Path) -> None:
    """Copy the text to a plain file (a backup)."""
    if library_id(path) is None:
        shutil.copy2(path, dest)
    else:
        Path(dest).write_text(read(path), encoding="utf-8")
