"""One file, one series (user rule 2026-10-21).

A file may be a member of at most ONE series. This module is the single place that knows how to
read the whole registry as "who is in what" and to refuse / repair a second membership; the Add entry
route, the picker filter and the cleanup all go through it (Anti-Spaghetti rule 3).

A series with fewer than MIN_SERIES_SOURCES members (a "stub") is not shown as a series anywhere, so it
never blocks a file: claiming a file simply takes it out of the stub.
"""
from __future__ import annotations

from collections.abc import Iterable

from core import series_registry as reg
from core.file_state import filter_browsable_sources


class SeriesConflictError(ValueError):
    """Some files already sit in another (real) series. `conflicts` is {file_id: that series' id}."""

    def __init__(self, conflicts: dict[str, str]) -> None:
        super().__init__(f"{len(conflicts)} file(s) already belong to another series")
        self.conflicts = conflicts


def _members_by_series() -> dict[str, list[str]]:
    """{series_id: [file_id, ...]} read from every registry file (NOT the cached last-wins file index,
    which hides a second membership)."""
    result: dict[str, list[str]] = {}
    if not reg.SERIES_DIR.exists():
        return result
    for path in sorted(reg.SERIES_DIR.glob("*.json")):
        data = reg._parsed_series_file(path)
        sid = str(data.get("id") or "")
        if sid:
            result[sid] = [str(s["file_id"]) for s in reg._get_sources(data)]
    return result


def other_series_conflicts(series_id: str, file_ids: Iterable[str]) -> dict[str, str]:
    """{file_id: other series id} for the files that sit in ANOTHER real series (a stub does not count)."""
    wanted = {str(f) for f in file_ids if f}
    conflicts: dict[str, str] = {}
    for sid, files in _members_by_series().items():
        # Only members the series screen shows count (same filter as list/detail); a hidden one never blocks.
        shown = {s["file_id"] for s in filter_browsable_sources([{"file_id": f} for f in files])}
        if sid == series_id or len(shown) < reg.MIN_SERIES_SOURCES:
            continue
        for fid in wanted.intersection(shown):
            conflicts.setdefault(fid, sid)
    return conflicts


def claim_free_files(series_id: str, file_ids: Iterable[str]) -> list[str]:
    """Make `file_ids` addable to `series_id`: raise SeriesConflictError (nothing written) when any is in
    another real series, otherwise take them out of stubs (an emptied stub is deleted).

    Returns the file ids of the stubs that were touched, so the caller can refresh their index rows."""
    wanted = [str(f) for f in file_ids if f]
    conflicts = other_series_conflicts(series_id, wanted)
    if conflicts:
        raise SeriesConflictError(conflicts)
    touched: list[str] = []
    wanted_set = set(wanted)
    for sid, files in _members_by_series().items():
        if sid == series_id or not wanted_set.intersection(files):
            continue
        for fid in wanted_set.intersection(files):
            reg.remove_entry(series_id=sid, file_id=fid)
        remaining = [f for f in files if f not in wanted_set]
        touched.extend(remaining)
        if not remaining:
            reg.delete_series(sid)
    return touched
