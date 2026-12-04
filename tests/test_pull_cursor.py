"""The periodic pull asks D1 for rows at or after its cursor; a row already applied must not be applied again."""
from __future__ import annotations

import cloudflare_sync as cf


def _row(row_id: str, stamp: int, entry: str = "{}") -> dict:
    return {"id": row_id, "book_id": "b1", "kind": "notes", "entry": entry, "deleted": 0, "updated_at": stamp}


def test_row_at_the_cursor_is_applied_once(monkeypatch):
    applied: list[list[str]] = []
    monkeypatch.setattr(cf, "_merge_annotations", lambda rows: applied.append([r["id"] for r in rows]))
    state: dict = {}

    cf._apply_pending({"annotations": [_row("a", 100)]}, state, full=False)
    cf._apply_pending({"annotations": [_row("a", 100)]}, state, full=False)
    # A second row saved within the same second, and a changed copy of the first, still arrive.
    cf._apply_pending({"annotations": [_row("a", 100), _row("b", 100)]}, state, full=False)
    cf._apply_pending({"annotations": [_row("a", 100, '{"x": 1}'), _row("b", 100)]}, state, full=False)

    assert applied == [["a"], [], ["b"], ["a"]]


def test_full_pull_applies_every_row(monkeypatch):
    applied: list[list[str]] = []
    monkeypatch.setattr(cf, "_merge_annotations", lambda rows: applied.append([r["id"] for r in rows]))
    state: dict = {}

    cf._apply_pending({"annotations": [_row("a", 100)]}, state, full=False)
    cf._apply_pending({"annotations": [_row("a", 100)]}, state, full=True)

    assert applied == [["a"], ["a"]]
