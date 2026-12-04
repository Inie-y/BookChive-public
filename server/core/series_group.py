"""Group library books into one series in a single operation.

The backend of the Library "Group as series" action (select books, or drag one onto
another). One request instead of create + N x add so that a queued web write cannot
half-apply. A book that already belongs to another series is MOVED (one series per
book); a series left without members is deleted.
"""
from __future__ import annotations

import time
from typing import Iterable

from core import series_registry as reg


def _new_series_id() -> str:
    n = int(time.time() * 1000)
    while reg.get_series(f"custom:{n}"):
        n += 1
    return f"custom:{n}"


def _unique(ids: Iterable[str]) -> list[str]:
    seen: dict[str, None] = {}
    for raw in ids:
        fid = str(raw or "").strip()
        if fid:
            seen.setdefault(fid, None)
    return list(seen)


def group_into_series(
    file_ids: Iterable[str],
    *,
    title: str = "",
    author: str = "",
    series_id: str = "",
    known_ids: set[str] | None = None,
) -> dict:
    """Put `file_ids` into `series_id` (must exist) or into a new series titled `title`.

    known_ids: when given, ids outside it are skipped (reported, not fatal).
    Raises ValueError for bad input (no ids / no title for a new series / nothing valid)
    and LookupError for an unknown series_id; nothing is written in those cases.
    """
    ids = _unique(file_ids)
    if not ids:
        raise ValueError("file_ids is required")
    series_id = (series_id or "").strip()
    title = (title or "").strip()
    if series_id:
        target = reg.get_series(series_id)
        if not target:
            raise LookupError(f"series not found: {series_id}")
        title, author = target.get("title", ""), target.get("author", "")
    elif not title:
        raise ValueError("title is required for a new series")

    skipped = [i for i in ids if known_ids is not None and i not in known_ids]
    valid = [i for i in ids if i not in skipped]
    if not valid:
        raise ValueError("none of the files exist")

    if not series_id:
        series_id = _new_series_id()
    index = reg.file_series_index()
    moved: list[dict] = []
    touched_old: set[str] = set()
    for fid in valid:
        if index.get(fid) == series_id:
            continue
        for old in reg.remove_entry_from_all(fid):
            if old != series_id:
                moved.append({"file_id": fid, "from": old})
                touched_old.add(old)
    for fid in valid:
        reg.register_entry(series_id=series_id, title=title, author=author, platform="custom", file_id=fid)

    deleted: list[str] = []
    refresh = set(valid)
    for old in sorted(touched_old):
        entry = reg.get_series(old)
        sources = reg._get_sources(entry) if entry else []
        if entry and not sources:
            reg.delete_series(old)
            deleted.append(old)
        else:
            refresh.update(s["file_id"] for s in sources)
    refresh.update(s["file_id"] for s in reg._get_sources(reg.get_series(series_id) or {}))
    return {
        "series_id": series_id,
        "added": valid,
        "moved": moved,
        "skipped": skipped,
        "deleted_series": deleted,
        "refresh_ids": sorted(refresh),
    }


def claim_files(series_id: str, file_ids: Iterable[str], touched: list[str] | None = None) -> list[str]:
    """Make `series_id` the ONLY series of `file_ids`: remove them from every other series and delete
    the series that end up empty. Returns the deleted series ids.

    touched: optional out-list that receives the file ids still left in the series the files were taken from;
    their persisted series fields (seriesId / seriesCount) are stale and the caller refreshes them.

    A merge confirmed in the Series Suggestions inbox registers its files into one series; a file that was
    also a member of another series (e.g. a Postype copy in its own platform series) stayed in both, so the
    group's members mapped to two series and the suggestion never counted as registered (2026-10-14)."""
    wanted = set(_unique(file_ids))
    if not series_id or not wanted or not reg.SERIES_DIR.exists():
        return []
    others: dict[str, list[str]] = {}
    for path in reg.SERIES_DIR.glob("*.json"):
        data = reg._parsed_series_file(path)
        sid = str(data.get("id") or "")
        if not sid or sid == series_id:
            continue
        hit = [str(src.get("file_id") or "") for src in reg._get_sources(data) if str(src.get("file_id") or "") in wanted]
        if hit:
            others[sid] = hit
    deleted: list[str] = []
    for sid, hit in others.items():
        for fid in hit:
            reg.remove_entry(series_id=sid, file_id=fid)
        remaining = [str(src.get("file_id") or "") for src in reg._get_sources(reg.get_series(sid) or {})]
        if not remaining:
            reg.delete_series(sid)
            deleted.append(sid)
        elif touched is not None:
            touched.extend(fid for fid in remaining if fid)
    return deleted
