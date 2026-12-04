"""The "first added" time of a book lives in bookchive.db, not in a file inside the book's folder."""
import pytest

from core import first_added, library_index, library_store


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(first_added, "_db_path", lambda: tmp_path / "bookchive.db")
    monkeypatch.setattr(library_store, "LIBRARY_DIR", tmp_path / "library")
    first_added._cache.clear()
    yield tmp_path
    first_added._cache.clear()


def test_unknown_book_has_no_time(store):
    assert first_added.get("nope") is None


def test_set_once_never_overwrites(store):
    first_added.set_if_absent("b1", 1000)
    first_added.set_if_absent("b1", 2000)
    assert first_added.get("b1") == 1000


def test_value_survives_a_new_process(store):
    first_added.set_if_absent("b1", 1000)
    first_added._cache.clear()                    # another process starts with an empty cache
    assert first_added.get("b1") == 1000


def test_forget_lets_a_recrawl_start_fresh(store):
    first_added.set_if_absent("b1", 1000)
    first_added.forget("b1")
    assert first_added.get("b1") is None
    first_added.set_if_absent("b1", 3000)
    assert first_added.get("b1") == 3000


def test_new_entity_is_stamped_in_the_db_and_no_file_is_written(store):
    entity = library_store.ensure_entity_dir("b1")
    stamped = first_added.get("b1")
    assert stamped and stamped > 10**12                         # ms epoch
    assert [p.name for p in entity.root.iterdir()] == []


def test_recreating_the_folder_keeps_the_first_time(store):
    entity = library_store.ensure_entity_dir("b1")
    first = first_added.get("b1")
    entity.root.rmdir()                                         # e.g. the folder was moved to dirty/ and rebuilt
    library_store.ensure_entity_dir("b1")
    assert first_added.get("b1") == first


def test_index_uses_the_stored_time_and_stores_a_missing_one_from_mtime(store):
    entity = library_store.entity_for_id("old")
    assert library_index._first_added_at_ms(entity, 5_000_000_000) == 5000      # no row yet: mtime in ns -> ms
    first_added.set_if_absent("kept", 777)
    assert library_index._first_added_at_ms(library_store.entity_for_id("kept"), 9_000_000_000) == 777
    first_added._cache.clear()
    assert first_added.get("old") == 5000                                       # stored, so it no longer moves


def test_unbuilt_folder_is_removed_when_empty(store):
    library_store.ensure_entity_dir("b1")
    assert library_store.discard_unbuilt_entity_dir("b1") is True
    assert not library_store.entity_for_id("b1").root.exists()
