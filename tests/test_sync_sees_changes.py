"""sync-watch runs for days: it must see another process's series edits, and push threads when no book changed."""
from __future__ import annotations

import json

import cloudflare_sync as cf
from core import library_index, series_registry as reg
from core.sync_watch import watch_signature


def _write_series(folder, name: str, title: str) -> None:
    # What another process's _save_series does: no call into this process's cache invalidation.
    tmp = folder / f"{name}.json.tmp"
    tmp.write_text(json.dumps({"id": name, "title": title}), encoding="utf-8")
    tmp.replace(folder / f"{name}.json")


def test_series_written_by_another_process_is_seen(monkeypatch, tmp_path):
    folder = tmp_path / "series"
    folder.mkdir()
    monkeypatch.setattr(reg, "SERIES_DIR", folder)
    monkeypatch.setattr(reg, "_all_series_cache", None)
    _write_series(folder, "a", "one")
    assert set(reg.all_series()) == {"a"}
    before = watch_signature(tmp_path / "index.json")
    old = folder.stat().st_mtime_ns

    while folder.stat().st_mtime_ns == old:      # a coarse filesystem clock may need a moment
        _write_series(folder, "b", "two")

    assert set(reg.all_series()) == {"a", "b"}
    assert watch_signature(tmp_path / "index.json") != before


def test_threads_and_raw_images_are_checked_when_no_book_changed(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(cf, "_SYNC_TOKEN", "t")
    monkeypatch.setattr(cf, "_get", lambda path: {"ids": []})
    monkeypatch.setattr(library_index, "load_library_index", lambda: [])
    monkeypatch.setattr(cf, "_push_thread_books_to_r2",
                        lambda *a: calls.append("threads") or {"pushed": 0, "skipped": 0, "errors": 0})
    monkeypatch.setattr(cf, "_push_raw_images_to_r2", lambda **k: calls.append("raw") or (0, 0))

    result = cf._push_all_books_to_r2_impl()

    assert calls == ["threads", "raw"]
    assert result["reason"] == "skipped_all"
