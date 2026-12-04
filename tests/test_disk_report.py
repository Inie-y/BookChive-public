"""The size report that shows derived data piling up: ratios to the source text, not absolute sizes."""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server" / "scripts"))
import disk_report as dr  # noqa: E402


def _w(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def _tree(tmp: Path, *, metadata: int = 50, search: int = 1500, backup: int = 0, building: bool = False, body: int = 300) -> Path:
    data = tmp / "data"
    _w(data / "raw/a.txt", 1000)
    _w(data / "var/book_meta.db", metadata)
    _w(data / "var/book_body.db", body)
    _w(data / "var/library.db", search)
    if building:
        _w(data / "var/library.db.building.123", 10)
    if backup:
        _w(data / "backup/old.txt", backup)
    return data


def test_a_healthy_tree_has_no_warnings(tmp_path):
    report = dr.analyze(_tree(tmp_path))
    assert report.warnings == []
    assert report.folders["raw"] == 1000


def test_book_facts_that_store_the_body_again_are_flagged(tmp_path):
    report = dr.analyze(_tree(tmp_path, metadata=900))                 # almost as large as the text: the 2026-11 mistake
    assert any("book_meta.db" in w for w in report.warnings)


def test_a_processed_text_store_as_large_as_the_text_is_flagged(tmp_path):
    report = dr.analyze(_tree(tmp_path, body=900))                     # compressed, it should be a fraction of the raw text
    assert any("book_body.db" in w for w in report.warnings)


def test_a_search_index_many_times_the_text_is_flagged(tmp_path):
    report = dr.analyze(_tree(tmp_path, search=9000))                  # 9x the text: the 2026-11 stale-postings bug
    assert any("library.db" in w for w in report.warnings)


def test_big_backup_folder_and_dead_build_files_are_flagged(tmp_path):
    report = dr.analyze(_tree(tmp_path, backup=3000, building=True), backup_budget=2000)
    assert any("backup" in w for w in report.warnings) and any("building" in w for w in report.warnings)


def test_the_deep_check_finds_an_fts_index_that_no_longer_matches_its_text(tmp_path):
    data = _tree(tmp_path)
    (data / "var/library.db").unlink()
    db = sqlite3.connect(data / "var/library.db")
    db.execute("create table chapters(id text, body text)")
    db.execute("create virtual table chapters_fts using fts5(body, content='chapters', content_rowid='rowid')")
    db.execute("insert into chapters(rowid, id, body) values (1, 'a', 'old text')")
    db.execute("insert into chapters_fts(rowid, body) values (1, 'old text')")
    db.execute("update chapters set body = 'new words' where rowid = 1")      # the content changed, the index was not told
    db.commit()
    db.close()
    assert any("integrity" in w for w in dr.analyze(data, deep=True).warnings)
