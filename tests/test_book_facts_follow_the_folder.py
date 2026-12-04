"""A book's stored rows (the facts in var/book_meta.db, the text in var/book_body.db) travel with its folder: into the trash and back, and are gone with a permanent delete."""
import json

import pytest

from core import book_body_store as body_store
from core import book_meta_store as store
from core import settings, trash_ops

DOC = {"format": "bookchive.v1", "book": {"title": "T", "author": "A"}, "chapters": [{"id": "output:1"}], "file_id": "b1"}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    lib, raw, trash = tmp_path / "library", tmp_path / "raw", tmp_path / "trash"
    for folder in (lib, raw, trash):
        folder.mkdir()
    for name, value in (("LIBRARY_DIR", lib), ("RAW_DIR", raw), ("TRASH_DIR", trash)):
        monkeypatch.setattr(trash_ops, name, value)
    monkeypatch.setattr(store, "_db_path", lambda: tmp_path / "book_meta.db")
    monkeypatch.setattr(body_store, "_db_path", lambda: tmp_path / "book_body.db")
    monkeypatch.setattr(settings, "LIBRARY_DIR", lib)
    monkeypatch.setattr(trash_ops, "_add_excluded", lambda book_id: None)
    monkeypatch.setattr(trash_ops, "_remove_excluded", lambda book_id: None)
    monkeypatch.setattr(trash_ops, "annotations_step", lambda *a, **k: 0)
    import core.chapter_delete as chapter_delete
    import core.series_registry as series_registry
    import core.library_index as library_index
    monkeypatch.setattr(chapter_delete, "purge_book_from_indexes", lambda book_id: None)
    monkeypatch.setattr(series_registry, "release_file", lambda book_id: None)
    monkeypatch.setattr(library_index, "upsert_index_item", lambda book_id: None)
    (lib / "b1").mkdir()
    body_store.write("b1", "text")
    (raw / "b1.txt").write_text("raw", encoding="utf-8")
    store.write("b1", DOC)
    return tmp_path


def test_trash_takes_the_facts_along_and_restore_gives_them_back(env):
    result = trash_ops.trash_book("b1")
    assert result.ok
    assert store.exists("b1") is False                                    # not "saved" while it sits in the trash
    assert body_store.exists("b1") is False
    assert json.loads((result.trashed_path / "metadata.json").read_text(encoding="utf-8")) == DOC
    assert (result.trashed_path / "output.txt").read_text(encoding="utf-8") == "text"

    back = trash_ops.restore_book("b1")
    assert back.ok
    assert store.read("b1") == DOC and body_store.read("b1") == "text"
    assert not (env / "library" / "b1" / "metadata.json").exists()        # the rows are the home again, no stray files
    assert not (env / "library" / "b1" / "output.txt").exists()


def test_permanent_delete_leaves_no_row_behind(env):
    assert trash_ops.permanently_delete_book("b1").ok
    assert store.exists("b1") is False and body_store.exists("b1") is False
