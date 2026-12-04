"""A rating belongs to a SERIES (user 2026-10-20: "rate the series, not every file"); a one-shot is a series of one.

Storage is unchanged -- a per-file `rating` in overrides/<file_id>.json -- so the phone/site sync, the Worker and every
consumer keep working. What changes is who decides it:
  write  a rating given to ANY file of a series is written to EVERY member (core.series_scope.propagate_series_fields; a
         new rating replaces the whole series' value; 0 clears it). A file with no series is just itself.
  read   series_ratings(): the series' rating = the rating of its most recently rated member (user 2026-10-20: "keep only
         the latest"). When all members hold the same value (every write since this change) that is the value itself.
         Unrated members (a file added to the series later) are ignored. Reading never rewrites a file.
"""
from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from core.overrides import OVERRIDES_DIR
from core.series_registry import file_series_index

STEP = 0.5
MAX_RATING = 5.0


def clamp_rating(value: Any) -> float:
    """0..5 in half-star steps; anything unusable is 0 (unrated)."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(MAX_RATING, round(number / STEP) * STEP))


# {path: (mtime_ns, size, rating, stamp)}: an override file is re-read only when it changed, so building the list after a
# rating edit re-reads one file, not all of them. `stamp` = when the rating was last written (rating_at, else the file's
# updated_at, else its mtime): the LATEST rated member decides a series whose files disagree (user 2026-10-20).
_rating_cache: dict[str, tuple[int, int, float, int]] = {}


# (directory mtime_ns, size, result) of the last full pass. Override writes are atomic (tmp + replace), which moves the
# directory's mtime (the same assumption api/library_cache._override_signature relies on), so an unchanged directory means
# no file changed and the ~3,600-file stat pass (about 1 s on Windows, on every new search query) is skipped.
_scan_memo: tuple[int, int, dict[str, tuple[float, int]]] | None = None


def _override_ratings() -> dict[str, tuple[float, int]]:
    """{file_id: (rating, stamp)} for every override file that holds a rating > 0 (one directory pass, unchanged files from cache)."""
    global _scan_memo
    found: dict[str, tuple[float, int]] = {}
    if not OVERRIDES_DIR.exists():
        return found
    try:
        dir_stat = OVERRIDES_DIR.stat()
    except OSError:
        return found
    if _scan_memo and _scan_memo[0] == dir_stat.st_mtime_ns and _scan_memo[1] == dir_stat.st_size:
        return dict(_scan_memo[2])
    seen: set[str] = set()
    for path in OVERRIDES_DIR.glob("*.json"):
        key = str(path)
        seen.add(key)
        try:
            stat = path.stat()
        except OSError:
            continue
        cached = _rating_cache.get(key)
        if cached and cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size:
            value, stamp = cached[2], cached[3]
        else:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                value = clamp_rating(data.get("rating"))
                stamp = int(data.get("rating_at") or data.get("updated_at") or stat.st_mtime_ns // 1_000_000)
            else:
                value, stamp = 0.0, 0
            _rating_cache[key] = (stat.st_mtime_ns, stat.st_size, value, stamp)
        if value > 0:
            found[path.stem] = (value, stamp)
    for stale in set(_rating_cache) - seen:
        _rating_cache.pop(stale, None)
    _scan_memo = (dir_stat.st_mtime_ns, dir_stat.st_size, dict(found))
    return found


def latest(rated: list[tuple[float, int]]) -> float:
    """The rating of the most recently written one of `rated` [(rating, stamp)]; none -> 0. A tie takes the higher rating."""
    if not rated:
        return 0.0
    return max(rated, key=lambda item: (item[1], item[0]))[0]


def series_ratings() -> dict[str, float]:
    """{series_id: rating} for every series that has at least one rated member: the LATEST rated member's rating."""
    by_series: dict[str, list[tuple[float, int]]] = defaultdict(list)
    series_of = file_series_index()
    for file_id, entry in _override_ratings().items():
        series_id = series_of.get(file_id)
        if series_id:
            by_series[series_id].append(entry)
    return {series_id: latest(entries) for series_id, entries in by_series.items()}
