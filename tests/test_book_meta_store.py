"""The facts about a book (what library/<id>/metadata.json used to hold) live in var/book_meta.db."""
import json

import pytest

from core import book_meta_store as store

DOC = {"format": "bookchive.v1", "book": {"title": "제목", "author": "작가"}, "chapters": [{"id": "output:1", "title": "1화"}], "file_id": "b1"}


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "_db_path", lambda: tmp_path / "book_meta.db")
    return tmp_path


def test_unknown_book_has_nothing(db):
    assert store.read("nope") is None
    assert store.exists("nope") is False
    assert store.modified_ns("nope") == 0
    assert store.ids() == set()


def test_what_is_written_is_read_back_equal_and_in_order(db):
    store.write("b1", DOC)
    assert store.read("b1") == DOC
    assert list(store.read("b1")) == list(DOC)                    # key order is part of the old file's shape
    assert store.exists("b1") and store.ids() == {"b1"}


def test_write_replaces_and_stamps_the_time(db):
    store.write("b1", DOC, modified_ns=5)
    assert store.modified_ns("b1") == 5
    store.write("b1", {**DOC, "file_id": "b1x"})
    assert store.read("b1")["file_id"] == "b1x"
    assert store.modified_ns("b1") > 5                            # a rewrite moves "modified", as a file write did


def test_update_is_read_modify_write_and_skips_a_missing_book(db):
    assert store.update("nope", lambda d: d.update(x=1)) is False
    assert store.exists("nope") is False
    store.write("b1", DOC)
    assert store.update("b1", lambda d: d["book"].update(title="새 제목")) is True
    assert store.read("b1")["book"]["title"] == "새 제목"
    assert store.read("b1")["chapters"] == DOC["chapters"]


def test_update_that_raises_changes_nothing(db):
    store.write("b1", DOC)

    def boom(doc):
        doc["book"]["title"] = "half done"
        raise RuntimeError("stop")

    with pytest.raises(RuntimeError):
        store.update("b1", boom)
    assert store.read("b1") == DOC


def test_delete(db):
    store.write("b1", DOC)
    store.delete("b1")
    assert store.read("b1") is None
    store.delete("b1")                                            # deleting twice is fine


def test_export_is_the_pretty_json_the_old_file_had(db):
    store.write("b1", DOC)
    text = store.export_json("b1")
    assert json.loads(text) == DOC
    assert text.startswith("{\n  ")
    assert store.export_json("nope") is None


def test_stash_moves_the_row_into_the_folder_and_take_brings_it_back(db):
    store.write("b1", DOC, modified_ns=7)
    folder = db / "trash" / "b1"
    folder.mkdir(parents=True)
    assert store.stash_into("b1", folder) is True
    assert store.exists("b1") is False                              # the book left library/, so its row left too
    assert json.loads((folder / "metadata.json").read_text(encoding="utf-8")) == DOC
    assert store.take_from("b1", folder) is True
    assert store.read("b1") == DOC
    assert not (folder / "metadata.json").exists()                  # the file is gone once the row is back


def test_stash_and_take_with_nothing_to_move(db):
    folder = db / "x"
    folder.mkdir()
    assert store.stash_into("nope", folder) is False
    assert store.take_from("nope", folder) is False
    assert list(folder.iterdir()) == []


def test_take_keeps_the_files_own_mtime_as_modified(db):
    folder = db / "x"
    folder.mkdir()
    (folder / "metadata.json").write_text(json.dumps(DOC), encoding="utf-8")
    import os
    os.utime(folder / "metadata.json", ns=(3_000_000_000, 3_000_000_000))
    store.take_from("b1", folder)
    assert store.modified_ns("b1") == 3_000_000_000


def test_update_that_returns_false_leaves_the_row_and_its_time_alone(db):
    store.write("b1", DOC, modified_ns=5)
    assert store.update("b1", lambda d: False) is False             # "nothing to change"
    assert store.modified_ns("b1") == 5
