"""The search DB (data/var/library.db): a failed build leaves no temp file, and a rebuild never keeps the old text in the FTS indexes."""
import pytest


def test_a_failed_index_build_leaves_no_temp_file(tmp_path, monkeypatch):
    from core import library_search as ls
    from core import settings

    monkeypatch.setattr(ls, "SEARCH_DB_PATH", tmp_path / "library.db")
    monkeypatch.setattr(settings, "RAW_DIR", tmp_path / "no-raw")             # skips the thread injection (reads real data otherwise)
    monkeypatch.setattr(ls, "_build_db", lambda conn, items: (_ for _ in ()).throw(RuntimeError("build died")))

    with pytest.raises(RuntimeError, match="build died"):
        ls._rebuild_search_db_locked(items=[])
    assert list(tmp_path.glob("library.db.building.*")) == []


def _fts_consistent(db_path) -> dict[str, bool]:
    """FTS5 integrity-check against the content table: False = the index holds postings for text that is no longer there."""
    import sqlite3
    conn = sqlite3.connect(str(db_path))
    out = {}
    for table in ("chapters_fts", "chapters_body_trigram"):
        try:
            conn.execute(f"INSERT INTO {table}({table}, rank) VALUES('integrity-check', 1)")
            out[table] = True
        except sqlite3.DatabaseError:
            out[table] = False
    conn.close()
    return out


def test_a_second_rebuild_does_not_leave_the_old_text_in_the_fts_indexes(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from core import library_search as ls
    from core import settings

    monkeypatch.setattr(ls, "SEARCH_DB_PATH", tmp_path / "library.db")
    monkeypatch.setattr(settings, "RAW_DIR", tmp_path / "no-raw")

    def items(word):
        return [{"file_id": f"b{i}", "title": f"title {i}", "author": "a",
                 "_prechapters": [SimpleNamespace(index=0, title="c", body=f"{word} 이야기 {i} " * 50)]} for i in range(5)]

    ls._rebuild_search_db_locked(items=items("alpha"))
    ls._rebuild_search_db_locked(items=items("beta"))               # the swap empties `chapters` and refills it

    assert _fts_consistent(tmp_path / "library.db") == {"chapters_fts": True, "chapters_body_trigram": True}
