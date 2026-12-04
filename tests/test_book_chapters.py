"""A book is stored as a header and one row per chapter; a database that kept one text per book is converted."""
import sqlite3
import zlib

import pytest

from core import book_body_store as store
from core import book_doc
from core.book_doc import BookDoc, Chapter

LINE = "─" * 40
TEXT = (f'---\ntitle: "T"\n---\n\n[contents]\n1. One\n2. Two\n\n{LINE}\n\n1. One\n\nbody one\n\n\n{LINE}\n\n'
        f'2. Two\n\nbody two\n\n{LINE}\n')


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "book_body.db"
    monkeypatch.setattr(store, "_db_path", lambda: path)
    return path


def test_a_text_is_cut_into_header_and_chapters():
    doc = book_doc.from_text(TEXT)
    assert doc.header.endswith("2. Two") and [c.heading for c in doc.chapters] == ["1. One", "2. Two"]
    assert doc.chapters[0].body.strip() == "body one"
    assert book_doc.from_text(book_doc.to_text(doc)) == doc
    plain = "no rule here\n"
    assert book_doc.from_text(plain) == BookDoc(plain) and book_doc.to_text(BookDoc(plain)) == plain


def test_a_rule_inside_a_chapter_stays_one_chapter(db):
    body = f"above\n{LINE}\nbelow"
    doc = BookDoc("header", [Chapter.titled("1. One", f"\n{body}")])
    store.write_doc("b1", doc)
    assert store.read_doc("b1") == doc                                        # kept exactly in its row
    assert len(book_doc.from_text(store.read("b1")).chapters) == 1            # and still one chapter as a text


def test_each_chapter_is_a_row_and_a_rewrite_leaves_none_behind(db):
    store.write("b1", TEXT)
    with store.raw_connection() as con:
        assert con.execute("SELECT seq, heading FROM book_chapter ORDER BY seq").fetchall() == [(1, "1. One"), (2, "2. Two")]
    store.write_doc("b1", BookDoc("header", [Chapter("1. Only")]))
    with store.raw_connection() as con:
        assert con.execute("SELECT count(*) FROM book_chapter").fetchone()[0] == 1
    store.delete("b1")
    with store.raw_connection() as con:
        assert con.execute("SELECT count(*) FROM book_chapter").fetchone()[0] == 0


def _old_database(path, rows):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE book_body (file_id TEXT PRIMARY KEY, body BLOB NOT NULL, size INTEGER NOT NULL, modified_ns INTEGER NOT NULL)")
    con.executemany("INSERT INTO book_body VALUES (?, ?, ?, ?)",
                    [(fid, zlib.compress(text.encode("utf-8")), size, stamp) for fid, text, size, stamp in rows])
    con.commit()
    con.close()


def test_an_old_database_is_converted_once_with_its_sizes_and_times(db):
    _old_database(db, [("b1", TEXT, 111, 5), ("b2", "plain text\n", 11, 6)])
    assert store.ids() == {"b1", "b2"}
    assert store.stat("b1") == (111, 5) and store.read("b2") == "plain text\n"
    assert store.read_doc("b1") == book_doc.from_text(TEXT)
    with store.raw_connection() as con:
        assert con.execute("SELECT count(*) FROM sqlite_master WHERE name = 'book_body'").fetchone()[0] == 0


def test_a_conversion_that_fails_changes_nothing(db, monkeypatch):
    _old_database(db, [("b1", TEXT, 111, 5)])
    monkeypatch.setattr(book_doc, "to_text", lambda doc: "something else")
    with pytest.raises(RuntimeError):
        store.ids()
    con = sqlite3.connect(db)
    assert con.execute("SELECT count(*) FROM book_body").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM book_head").fetchone()[0] == 0
    con.close()
