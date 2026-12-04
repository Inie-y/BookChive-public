"""The processed text of a book (what library/<id>/output.txt used to hold) lives, compressed, in var/book_body.db;
core.book_text is the one gateway that every reader and writer of that text goes through."""

import pytest

from core import book_body_store as store
from core import book_text, settings

TEXT = "---\ntitle: \"제목\"\n---\n\n" + "본문 문장이 반복됩니다. " * 400 + "\n"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    lib = tmp_path / "library"
    lib.mkdir()
    monkeypatch.setattr(store, "_db_path", lambda: tmp_path / "book_body.db")
    monkeypatch.setattr(settings, "LIBRARY_DIR", lib)
    return tmp_path


def test_unknown_book_has_no_text(env):
    assert store.read("nope") is None
    assert store.exists("nope") is False
    assert store.stat("nope") is None
    assert store.ids() == set()


def test_text_round_trips_exactly_and_is_stored_compressed(env):
    store.write("b1", TEXT)
    assert store.read("b1") == TEXT
    assert store.stat("b1")[0] == len(TEXT.encode("utf-8"))
    with store.raw_connection() as con:
        stored = con.execute("SELECT length(header) FROM book_head WHERE file_id = 'b1'").fetchone()[0]
    assert stored < 0.2 * len(TEXT.encode("utf-8"))                      # repeated Korean text: far smaller than the text


def test_write_replaces_and_a_given_time_and_size_are_kept(env):
    store.write("b1", "one", modified_ns=5, size=99)
    assert store.stat("b1") == (99, 5)
    store.write("b1", "two")
    assert store.read("b1") == "two"
    size, modified = store.stat("b1")
    assert size == 3 and modified > 5


def test_delete_and_ids(env):
    store.write("a", "x")
    store.write("b", "y")
    store.delete("a")
    store.delete("a")
    assert store.ids() == {"b"}


def test_stash_into_a_folder_and_take_back(env):
    store.write("b1", TEXT, modified_ns=7)
    folder = env / "trash" / "b1"
    folder.mkdir(parents=True)
    assert store.stash_into("b1", folder) is True
    assert store.exists("b1") is False
    assert (folder / "output.txt").read_text(encoding="utf-8") == TEXT
    assert store.take_from("b1", folder) is True
    assert store.read("b1") == TEXT
    assert not (folder / "output.txt").exists()
    assert store.stash_into("nope", folder) is False and store.take_from("nope", folder) is False


# --- the gateway ---------------------------------------------------------------------------------------------------

def test_a_library_output_path_is_served_from_the_store(env):
    path = settings.LIBRARY_DIR / "b1" / "output.txt"
    assert book_text.library_id(path) == "b1"
    assert book_text.exists(path) is False and book_text.read(path) == ""
    book_text.write(path, TEXT)
    assert book_text.exists(path) and book_text.read(path) == TEXT
    assert not path.exists()                                             # nothing is written to library/
    st = book_text.stat(path)
    assert st.st_size == len(TEXT.encode("utf-8")) and st.st_mtime_ns > 0 and st.st_mtime == st.st_mtime_ns / 1e9
    book_text.delete(path)
    assert book_text.exists(path) is False
    with pytest.raises(FileNotFoundError):
        book_text.stat(path)


def test_any_other_path_is_a_plain_file(env):
    raw = env / "raw" / "t.thread.txt"
    raw.parent.mkdir()
    assert book_text.library_id(raw) is None
    book_text.write(raw, "thread text\n")
    assert raw.read_text(encoding="utf-8") == "thread text\n" and book_text.read(raw) == "thread text\n"
    assert book_text.exists(raw) and book_text.stat(raw).st_size == raw.stat().st_size
    dirty = env / "dirty" / "b1" / "output.txt"                          # an output.txt outside library/ is a file too
    dirty.parent.mkdir(parents=True)
    dirty.write_text("old", encoding="utf-8")
    assert book_text.library_id(dirty) is None and book_text.read(dirty) == "old"
    book_text.delete(raw)
    assert not raw.exists()


def test_a_missing_plain_file_reads_as_the_fallback(env):
    assert book_text.read(env / "nope.txt", "fb") == "fb"
    assert book_text.exists(env / "nope.txt") is False


def test_library_ids_and_a_known_id_set_save_one_query_per_book(env):
    book_text.write(settings.LIBRARY_DIR / "b1" / "output.txt", "x")
    ids = book_text.library_ids()
    assert ids == {"b1"}
    assert book_text.exists(settings.LIBRARY_DIR / "b1" / "output.txt", known_ids=ids) is True
    assert book_text.exists(settings.LIBRARY_DIR / "b2" / "output.txt", known_ids=ids) is False
    plain = env / "plain.txt"
    plain.write_text("p", encoding="utf-8")
    assert book_text.exists(plain, known_ids=ids) is True                  # the set only speaks for library paths


def test_copy_to_copies_the_text_of_either_kind_of_path(env):
    book_text.write(settings.LIBRARY_DIR / "b1" / "output.txt", TEXT)
    dest = env / "backup" / "b1.txt"
    dest.parent.mkdir()
    book_text.copy_to(settings.LIBRARY_DIR / "b1" / "output.txt", dest)
    assert dest.read_text(encoding="utf-8") == TEXT
    plain = env / "plain.txt"
    plain.write_text("p", encoding="utf-8")
    book_text.copy_to(plain, env / "backup" / "p.txt")
    assert (env / "backup" / "p.txt").read_text(encoding="utf-8") == "p"
