"""The body trigram index keeps no positions (detail=none); search results and updates must not depend on them."""
import sqlite3
from types import SimpleNamespace

import pytest

from core import library_search as ls
from core import settings


def _item(file_id: str, body: str, title: str = "제목") -> dict:
    return {"file_id": file_id, "title": title, "author": "a",
            "_prechapters": [SimpleNamespace(index=0, title="c", body=body)]}


@pytest.fixture
def index(tmp_path, monkeypatch):
    monkeypatch.setattr(ls, "SEARCH_DB_PATH", tmp_path / "library.db")
    monkeypatch.setattr(ls, "SEARCH_DB_LOCK_PATH", tmp_path / "library.db.write.lock")
    monkeypatch.setattr(settings, "RAW_DIR", tmp_path / "no-raw")
    return tmp_path / "library.db"


def _trigram_sql(path) -> str:
    con = sqlite3.connect(path)
    try:
        return con.execute("SELECT sql FROM sqlite_master WHERE name = 'chapters_body_trigram'").fetchone()[0]
    finally:
        con.close()


def _consistent(path) -> None:
    con = sqlite3.connect(path)
    try:
        con.execute("INSERT INTO chapters_body_trigram(chapters_body_trigram, rank) VALUES('integrity-check', 1)")
    finally:
        con.close()


def _ids(query: str, mode: str = "all") -> list[str]:
    return [r["bookId"] for r in ls.search_library(query, mode=mode)]


def test_mid_word_search_with_the_compact_index(index):
    ls._rebuild_search_db_locked(items=[_item("one", "배다른 이복자매 이야기"), _item("two", "전혀 다른 글")])

    assert "detail=none" in _trigram_sql(index)
    assert _ids("복자매", "body") == ["one"]
    assert _ids("매 이야", "body") == ["one"]
    assert _ids('"; AND -', "body") == []


def test_updating_and_deleting_a_book_keeps_the_index_right(index):
    ls._rebuild_search_db_locked(items=[_item("one", "처음 쓴 문장이다"), _item("two", "다른 책의 문장")])

    ls.upsert_search_document(_item("one", "고쳐 쓴 단락이다"))
    assert _ids("처음 쓴", "body") == []
    assert _ids("고쳐 쓴", "body") == ["one"]
    ls.delete_search_document("one")

    assert _ids("고쳐 쓴", "body") == []
    assert _ids("책의 문장", "body") == ["two"]
    _consistent(index)


def test_a_rebuild_replaces_an_index_of_the_old_form(index):
    ls._rebuild_search_db_locked(items=[_item("one", "예전 색인의 글")])
    con = sqlite3.connect(index)
    con.execute("DROP TABLE chapters_body_trigram")
    con.execute("CREATE VIRTUAL TABLE chapters_body_trigram USING fts5(body, content='chapters', tokenize='trigram')")
    con.execute("INSERT INTO chapters_body_trigram(chapters_body_trigram) VALUES('rebuild')")
    con.commit()
    con.close()
    assert _ids("색인의", "body") == ["one"]                 # an old index still answers

    ls._rebuild_search_db_locked(items=[_item("one", "예전 색인의 글")])

    assert "detail=none" in _trigram_sql(index)
    assert _ids("색인의", "body") == ["one"]
    _consistent(index)


@pytest.mark.parametrize("mode", ["body", "title", "title_author"])
def test_two_words_in_a_narrowed_search_are_ranked_by_relevance(index, mode):
    weak = "우리 " + "다른 말 " * 200 + "헤어"
    strong = "우리 헤어 " * 20
    ls._rebuild_search_db_locked(items=[
        _item("a-weak", weak, title="우리 " + "긴 " * 30 + "헤어"),
        _item("b-strong", strong, title="우리 헤어"),
    ])

    con = sqlite3.connect(index)
    ranked = con.execute("SELECT id FROM chapters_fts WHERE chapters_fts MATCH ?", (ls._fts_query("우리 헤어", mode),)).fetchall()
    con.close()
    assert len(ranked) == 2
    if mode != "title_author":
        assert _ids("우리", mode)[0] == "b-strong"
