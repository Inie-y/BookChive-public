"""Moving the library to another computer: export a consistent set of the data, verify it, restore it, nothing else."""
import hashlib
import os
import sqlite3
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server" / "scripts"))
import transfer_data as td  # noqa: E402


def _w(path: Path, data: bytes | str = "x", mtime: int | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    if mtime:
        os.utime(path, (mtime, mtime))
    return path


@pytest.fixture()
def repo(tmp_path):
    root = tmp_path / "repo"
    _w(root / "data/raw/a.txt", "본문 하나", mtime=1_700_000_000)
    _w(root / "data/raw/images/x.jpg", b"\xff\xd8jpegbytes")
    _w(root / "data/dirty/a.duplicate.1.txt", "old copy")
    _w(root / "data/overrides/a.json", '{"rating": 5}')
    _w(root / "data/series/s.json", "{}")
    _w(root / "data/translations/t.json", "{}")
    _w(root / "data/collections.json", "[]")
    _w(root / "data/var/settings.json", '{"backup_enabled": true}')
    _w(root / "data/var/library.db-wal", "wal")
    _w(root / "data/var/scratch.tmp", "temp")
    _w(root / "data/library/a/output.txt", "derived text")
    _w(root / "data/library/a/images/output/illust_001.webp", b"webpbytes")
    _w(root / "data/chrome_profile/Default/Cookies", "cookie")
    _w(root / "data/backup/old.txt", "backup")
    _w(root / ".env", "CF_SYNC_TOKEN=secret")
    search = sqlite3.connect(root / "data/var/library.db")
    search.execute("create table chapters(id text)")
    search.commit()
    search.close()
    db = sqlite3.connect(root / "data/var/bookchive.db")
    db.execute("create table books(uuid text primary key, title text)")
    db.execute("insert into books values ('u1', 'A book')")
    db.commit()
    db.close()
    facts = sqlite3.connect(root / "data/var/book_meta.db")
    facts.execute("create table book_meta(file_id text primary key, data text, modified_ns integer)")
    facts.commit()
    facts.close()
    body = sqlite3.connect(root / "data/var/book_body.db")
    body.execute("create table book_body(file_id text primary key, body blob, size integer, modified_ns integer)")
    body.commit()
    body.close()
    return root


def _names(archive: Path) -> set[str]:
    with zipfile.ZipFile(archive) as zf:
        return set(zf.namelist())


def test_export_without_apply_only_reports(repo, tmp_path, capsys):
    out = tmp_path / "out"
    assert td.main(["export", "--root", str(repo), "--out", str(out)]) == 0
    assert not out.exists()
    report = capsys.readouterr().out
    assert "raw" in report and "DRY RUN" in report


def test_export_takes_the_essentials_and_leaves_derived_and_secret_data_out(repo, tmp_path):
    out = tmp_path / "out"
    assert td.main(["export", "--root", str(repo), "--out", str(out), "--apply"]) == 0
    names = _names(next(out.glob("*.zip")))
    assert {"data/raw/a.txt", "data/raw/images/x.jpg", "data/dirty/a.duplicate.1.txt", "data/overrides/a.json", "data/series/s.json",
            "data/translations/t.json", "data/collections.json", "data/var/settings.json", "data/var/bookchive.db", "MANIFEST.json"} <= names
    assert [n for n in names if n.startswith("data/library/")] == ["data/library/a/images/output/illust_001.webp"]   # only the pictures
    assert not any(n.startswith(("data/chrome_profile/", "data/backup/")) for n in names)
    assert not names & {"data/var/book_meta.db", "data/var/book_body.db"}        # rebuilt together with library/
    assert not names & {"data/var/library.db", "data/var/library.db-wal", "data/var/scratch.tmp", ".env"}
    assert not (out / "env.copy").exists()


def test_optional_parts_and_the_env_file_only_on_request(repo, tmp_path):
    out = tmp_path / "out"
    assert td.main(["export", "--root", str(repo), "--out", str(out), "--apply", "--with-library", "--with-search-db", "--include-env"]) == 0
    with zipfile.ZipFile(next(out.glob("*.zip"))) as zf:
        assert zf.namelist().count("data/library/a/images/output/illust_001.webp") == 1
    names = _names(next(out.glob("*.zip")))
    assert "data/library/a/output.txt" in names and "data/var/library.db" in names
    assert {"data/var/book_meta.db", "data/var/book_body.db"} <= names            # the facts and the text of the books travel with library/
    assert ".env" not in names                                                   # never inside the archive
    assert (out / "env.copy").read_text(encoding="utf-8") == "CF_SYNC_TOKEN=secret"


def test_round_trip_restores_identical_files_dates_and_a_readable_database(repo, tmp_path):
    out = tmp_path / "out"
    assert td.main(["export", "--root", str(repo), "--out", str(out), "--apply"]) == 0
    archive = next(out.glob("*.zip"))
    assert td.main(["verify", str(archive)]) == 0

    new_root = tmp_path / "new-laptop"
    assert td.main(["restore", str(archive), "--root", str(new_root), "--apply"]) == 0
    for rel in ("data/raw/a.txt", "data/raw/images/x.jpg", "data/overrides/a.json", "data/var/settings.json"):
        assert hashlib.sha1((new_root / rel).read_bytes()).hexdigest() == hashlib.sha1((repo / rel).read_bytes()).hexdigest()
    assert int((new_root / "data/raw/a.txt").stat().st_mtime) == 1_700_000_000        # the file's date survives the move
    books = sqlite3.connect(new_root / "data/var/bookchive.db").execute("select title from books").fetchall()
    assert books == [("A book",)]


def test_restore_without_apply_writes_nothing_and_never_overwrites_without_force(repo, tmp_path):
    out = tmp_path / "out"
    td.main(["export", "--root", str(repo), "--out", str(out), "--apply"])
    archive = next(out.glob("*.zip"))
    new_root = tmp_path / "new"
    assert td.main(["restore", str(archive), "--root", str(new_root)]) == 0
    assert not (new_root / "data").exists()

    _w(new_root / "data/raw/a.txt", "a different file that is already here")
    td.main(["restore", str(archive), "--root", str(new_root), "--apply"])
    assert (new_root / "data/raw/a.txt").read_text(encoding="utf-8") == "a different file that is already here"
    td.main(["restore", str(archive), "--root", str(new_root), "--apply", "--force"])
    assert (new_root / "data/raw/a.txt").read_text(encoding="utf-8") == "본문 하나"


def test_verify_finds_a_damaged_member(repo, tmp_path, capsys):
    out = tmp_path / "out"
    td.main(["export", "--root", str(repo), "--out", str(out), "--apply"])
    good = next(out.glob("*.zip"))
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(good) as src, zipfile.ZipFile(bad, "w") as dst:
        for name in src.namelist():
            dst.writestr(name, b"tampered" if name == "data/overrides/a.json" else src.read(name))
    assert td.main(["verify", str(bad)]) == 1
    assert "data/overrides/a.json" in capsys.readouterr().out


def test_restore_refuses_paths_that_leave_the_target(tmp_path):
    evil = tmp_path / "evil.zip"
    import json
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("data/../../outside.txt", "gotcha")
        zf.writestr("MANIFEST.json", json.dumps({"files": {"data/../../outside.txt": {"size": 6, "sha1": hashlib.sha1(b"gotcha").hexdigest(), "mtime_ns": 0}}, "groups": {}}))
    root = tmp_path / "root"
    assert td.main(["restore", str(evil), "--root", str(root), "--apply"]) == 1
    assert not (tmp_path / "outside.txt").exists()


def test_limit_caps_the_files_per_group(repo, tmp_path):
    for i in range(5):
        _w(repo / f"data/raw/more{i}.txt", f"text {i}")
    out = tmp_path / "out"
    assert td.main(["export", "--root", str(repo), "--out", str(out), "--apply", "--limit", "2"]) == 0
    raw = [n for n in _names(next(out.glob("*.zip"))) if n.startswith("data/raw/")]
    assert len(raw) == 2
