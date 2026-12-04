"""A rebuild is refused only when it would lose chapters: a stale merge record alone does not hold a book."""
import pytest

from core import file_state, identity

DIVIDER = "\n" + "─" * 40 + "\n"


def _text(chapters: int) -> str:
    return DIVIDER.join(["title: x", *(f"{n}. part\n\nbody {n}" for n in range(1, chapters + 1))])


@pytest.mark.parametrize("raw_chapters, book_chapters, held", [
    (1, 1, False),       # split into per-post books: the old record is all that is left
    (3, 3, False),       # the raw file itself holds every chapter
    (1, 3, True),        # chapters that exist only in the built book
])
def test_held_only_when_a_rebuild_would_lose_chapters(tmp_path, monkeypatch, raw_chapters, book_chapters, held):
    library, raw = tmp_path / "library", tmp_path / "raw"
    (library / "book").mkdir(parents=True)
    raw.mkdir()
    (library / "book" / "output.txt").write_text(_text(book_chapters), encoding="utf-8")
    (raw / "book.txt").write_text(_text(raw_chapters), encoding="utf-8")
    monkeypatch.setattr(file_state, "LIBRARY_DIR", library)
    monkeypatch.setattr(file_state, "RAW_DIR", raw)
    monkeypatch.setattr(file_state.book_text, "library_id", lambda path: None)      # plain files, not the body store
    monkeypatch.setattr(file_state, "is_absorbing_canonical", lambda file_id: False)
    monkeypatch.setattr(identity, "absorbed_members", lambda file_id: (["gone"], []))
    assert file_state.holds_merged_content("book") is held
