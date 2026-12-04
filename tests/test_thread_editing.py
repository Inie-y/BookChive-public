"""Editing a saved thread: its facts and single posts are kept over the built book, through a re-crawl."""
import pytest
from flask import Flask

import api.books as books
import mobile_reader
from api import library_cache
from api.library_cache import _get_thread_meta
from core import overrides, thread_edit, thread_format
from core.thread_book import build_thread_book_payload, list_thread_book_ids, thread_fingerprint

IDS = ["10", "20"]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    raw.mkdir()
    monkeypatch.setattr(mobile_reader, "RAW_DIR", raw)
    monkeypatch.setattr(library_cache, "RAW_DIR", raw)
    monkeypatch.setattr(library_cache, "_raw_text_signature", lambda: str(raw))
    library_cache._thread_meta_cache.clear()
    monkeypatch.setattr(overrides, "OVERRIDES_DIR", tmp_path / "overrides")
    monkeypatch.setattr(books, "_require_admin_for_remote_mutation", lambda: None)
    monkeypatch.setattr(books, "_invalidate_library_cache", lambda: None)
    monkeypatch.setattr(books._index_upsert_worker, "add", lambda ids: pytest.fail("a thread has no index row"))
    _save(raw, ["first post", "second post"])
    app = Flask(__name__)
    app.register_blueprint(books.bp)
    (book_id, _), = list_thread_book_ids()
    return app.test_client(), book_id, raw


def _save(raw, texts):
    tweets = [{"num": n, "tweet_id": str(n * 10), "text": text, "date": f"2026-01-0{n}T00:00:00.000Z"}
              for n, text in enumerate(texts, 1)]
    thread_format.write_thread_file(raw, "writer", "old title", "https://x.com/writer/status/10", tweets)


def test_title_and_one_post_are_saved_and_survive_a_recrawl(env):
    client, book_id, raw = env
    before = thread_fingerprint(list_thread_book_ids()[0][1], book_id)
    assert client.patch("/api/book/meta", json={"id": book_id, "title": "새 제목"}).status_code == 200
    body = build_thread_book_payload(book_id)["chapters"][0]["body"]
    reply = client.patch("/api/book/chapter", json={
        "id": book_id, "chapterIndex": 0, "title": "새 제목", "body": body.replace("second post", "고친 글")})
    assert reply.status_code == 200, reply.get_json()
    assert "고친 글" in reply.get_json()["chapter"]["body"] and list(thread_edit.edits_of(book_id)) == ["20"]

    _save(raw, ["first post", "second post", "third post"])                       # a re-crawl
    book = build_thread_book_payload(book_id)
    text = book["chapters"][0]["body"]
    assert "고친 글" in text and "third post" in text and "second post" not in text and "[tweet_id: 30]" in text
    assert book["book"]["title"] == book["chapters"][0]["title"] == "새 제목"
    assert _get_thread_meta(set())[0]["title"] == "새 제목"
    client.patch("/api/book/meta", json={"id": book_id, "author": "NO.33"})
    row = _get_thread_meta(set())[0]                          # every thread list reads these rows
    assert (row["author"], row["displayName"], row["authorHandle"], row["authorAvatar"]) == ("NO.33", "NO.33", "", "")
    assert thread_fingerprint(list_thread_book_ids()[0][1], book_id) != before


def test_an_unchanged_save_keeps_nothing_and_markers_must_stay(env):
    client, book_id, _ = env
    shown = build_thread_book_payload(book_id)["chapters"][0]
    same = {"id": book_id, "chapterIndex": 0, "title": shown["title"], "body": shown["body"].replace("\n\n", "\n\n\n")}
    assert client.patch("/api/book/chapter", json=same).status_code == 200
    assert thread_edit.edits_of(book_id) == {}
    broken = {**same, "body": shown["body"].replace("[tweet_id: 20]", "")}
    reply = client.patch("/api/book/chapter", json=broken)
    assert reply.status_code == 400 and "tweet_id" in reply.get_json()["error"]


def test_a_thread_that_does_not_exist_is_still_not_found(env):
    client = env[0]
    assert client.patch("/api/book/meta", json={"id": "threads:nobody:1", "title": "x"}).status_code == 404
    assert client.patch("/api/book/chapter", json={"id": "threads:nobody:1", "chapterIndex": 0, "title": "x"}).status_code == 404
