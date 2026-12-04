"""Editing a chapter, deleting one, applying a user's patch and backing the text up all work on the stored text (no file in library/)."""
import pytest

from core import book_body_store as body_store
from core import book_text, chapter_delete, output, patches, settings

LINE = "─" * 40
TEXT = (
    '---\ntitle: "T"\nauthor: "A"\n---\n\n[목차]\n1. One\n2. Two\n\n'
    f"{LINE}\n\n1. One\n\nbody one\n\n{LINE}\n\n2. Two\n\nbody two\n\n{LINE}\n"
)


@pytest.fixture()
def book(tmp_path, monkeypatch):
    lib = tmp_path / "library"
    (lib / "b1").mkdir(parents=True)
    monkeypatch.setattr(settings, "LIBRARY_DIR", lib)
    monkeypatch.setattr(body_store, "_db_path", lambda: tmp_path / "book_body.db")
    monkeypatch.setattr(patches, "OVERRIDES_DIR", tmp_path / "overrides")
    monkeypatch.setattr(output, "BACKUP_DIR", tmp_path / "backup")
    monkeypatch.setattr(output, "backups_enabled", lambda: True)
    (tmp_path / "backup").mkdir()
    path = lib / "b1" / "output.txt"
    book_text.write(path, TEXT)
    return path


def test_deleting_a_chapter_splices_the_stored_text(book):
    title, remaining, new_book = chapter_delete.splice_chapter(book, 0)
    assert (title, remaining) == ("One", 1)
    assert [chapter.heading for chapter in new_book.chapters] == ["1. Two"]                      # renumbered
    assert "2. Two" not in new_book.header and "1. Two" in new_book.header
    book_text.write_doc(book, new_book)
    assert "body one" not in book_text.read(book) and not book.exists()


def test_a_users_patch_is_applied_to_the_stored_text(book):
    patches.upsert_patch("b1", 1, "Two", body="edited two")
    assert patches.apply_patches("b1", book) == 1
    stored = book_text.read(book)
    assert "edited two" in stored and "body two" not in stored and "body one" in stored
    assert not book.exists()


def test_a_backup_of_a_library_text_is_a_real_file_with_the_text(book, tmp_path):
    output.backup_existing_file(book)
    saved = list((tmp_path / "backup").iterdir())
    assert len(saved) == 1 and saved[0].read_text(encoding="utf-8") == TEXT
