"""Backups past the retention period are deleted in every subfolder; the age is the time in the name, not mtime."""
import os
import time

from core.backup_prune import prune_backups
from core.sync_watch import backup_prune_due

NOW = time.mktime(time.strptime("20261127120000", "%Y%m%d%H%M%S"))


def _make(root, name, mtime=NOW):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x", encoding="utf-8")
    os.utime(path, (mtime, mtime))
    return path


def test_old_backups_go_new_ones_stay(tmp_path):
    long_ago = NOW - 400 * 86400
    old = [_make(tmp_path, n) for n in (
        "output_20261001_090000.txt", "raw/postype_1_aaaaaaaa.20261001-090000.txt",
        "library/postype_1_aaaaaaaa/20261001-090000.edit.output.txt",
        "series_prune_20261001_090000/series.json")]
    old.append(_make(tmp_path, "unstamped.txt", long_ago))
    new = [_make(tmp_path, "raw/postype_2_bbbbbbbb.20261120-090000.txt", long_ago),   # copy2 keeps the old mtime
           _make(tmp_path, "annotation_relink_20261120_090000/book.json", long_ago),
           _make(tmp_path, "fresh.txt")]
    assert prune_backups(tmp_path, 30, now=NOW) == len(old)
    assert not any(p.exists() for p in old)
    assert all(p.exists() for p in new)
    assert not (tmp_path / "library").exists() and not (tmp_path / "series_prune_20261001_090000").exists()
    assert tmp_path.exists()


def test_watcher_runs_it_once_a_day():
    clock = iter([0.0, 100.0, 90000.0])
    runs = [backup_prune_due(print, clock=lambda: next(clock), prune=lambda: 0) for _ in range(3)]
    assert runs == [True, False, True]
