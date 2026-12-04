"""A thread has two dates: posted on X, and saved here. Neither is the file's mtime."""
from __future__ import annotations

import time

from core import thread_dates


def _noon_ms(day: str) -> int:
    return int(time.mktime(time.strptime(f"{day} 12", "%Y-%m-%d %H"))) * 1000


def _raw(tmp_path, name: str, day: str):
    path = tmp_path / f"{name}.thread.txt"
    path.write_text(f'---\nfile_id: "{name}"\n---\n\nTitle: t\nDate: {day}\n', encoding="utf-8")
    return path


def test_capture_day_wins_over_a_later_registration(monkeypatch, tmp_path):
    moved = _noon_ms("2026-11-27") // 1000
    monkeypatch.setattr(thread_dates, "first_registered_at", lambda ids: moved)
    paths = [_raw(tmp_path, "tw_1", "2026-11-20"), _raw(tmp_path, "tw_2", "2026-11-14")]

    assert thread_dates.thread_first_added_ms(paths) == _noon_ms("2026-11-14")


def test_registration_time_is_used_when_not_later_than_the_capture_day(monkeypatch, tmp_path):
    registered = _noon_ms("2026-06-18") // 1000 + 60
    asked: list[list[str]] = []
    monkeypatch.setattr(thread_dates, "first_registered_at", lambda ids: asked.append(ids) or registered)

    assert thread_dates.thread_first_added_ms([_raw(tmp_path, "tw_1", "2026-07-24")]) == registered * 1000
    assert asked == [["tw_1"]]


def test_no_record_means_no_date(monkeypatch, tmp_path):
    monkeypatch.setattr(thread_dates, "first_registered_at", lambda ids: None)
    path = tmp_path / "tw_1.thread.txt"
    path.write_text("no header", encoding="utf-8")

    assert thread_dates.thread_first_added_ms([path]) == 0
