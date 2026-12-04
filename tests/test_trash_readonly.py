"""Emptying the trash removes read-only folders and files too (Windows refuses to delete them as they are)."""
import os
import stat

from flask import Flask

from api import trash as api_trash
from core import trash_ops


def _read_only(path):
    os.chmod(path, stat.S_IREAD | stat.S_IEXEC)


def _trash_with_read_only_entries(root, day):
    day_dir = root / day
    empty = day_dir / 'manual_empty'
    full = day_dir / 'manual_full'
    empty.mkdir(parents=True)
    full.mkdir()
    page = full / 'output.txt'
    page.write_text('text', encoding='utf-8')
    for path in (page, full, empty):
        _read_only(path)
    return day_dir


def test_empty_trash_removes_read_only_entries(tmp_path, monkeypatch):
    day_dir = _trash_with_read_only_entries(tmp_path, '2026-11-30')
    monkeypatch.setattr(api_trash, 'TRASH_DIR', tmp_path)
    app = Flask(__name__)
    app.register_blueprint(api_trash.bp)
    response = app.test_client().post('/api/trash/purge-all')
    assert response.get_json() == {'ok': True, 'deleted': 1}
    assert not day_dir.exists()


def test_expired_trash_with_read_only_entries_is_removed(tmp_path, monkeypatch):
    day_dir = _trash_with_read_only_entries(tmp_path, '2000-01-01')
    monkeypatch.setattr(api_trash, 'TRASH_DIR', tmp_path)
    assert api_trash._purge_old_trash() == 1
    assert not day_dir.exists()


def test_a_permanent_delete_removes_a_read_only_file(tmp_path):
    page = tmp_path / 'raw.txt'
    page.write_text('text', encoding='utf-8')
    _read_only(page)
    trash_ops._remove_file(page)
    assert not page.exists()
