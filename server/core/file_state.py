"""Unified per-file lifecycle state -- single source of truth for whether a
library file_id is canonical, merged into another, needs manual
reconciliation, or deleted.

Replaces the old two-system split that was silently drifting apart:
  - core.identity's `absorbed_books` SQL table + a bare
    library/<id>/consolidated.flag boolean (no membership data of its own --
    reconstructing "who got absorbed into this canonical" required a
    separate SQL join, and that table was confirmed incomplete on real data,
    2026-08-25: a canonical showed 14 merged chapters but the identity DB
    only recorded 2 absorbed members).
  - core.series_registry's sources[] lists, which never got pruned when a
    member was absorbed elsewhere by consolidate_series.py -- confirmed
    2026-08-27: 108 of 119 multi-member series_registry entries (91%) had at
    least one stale phantom source, band-aided by 3 independently-hand-rolled
    filters at read time (series_registry.series_summary_for_file(),
    mobile_reader._series_membership_payload(), api/series.py's
    series_detail()) instead of fixed once.

See devlogs/TODO.md "Unified file-state model" and the 2026-08-28 planning
session for the full design rationale (why this is a standalone store and
not an extension of series_registry.sources[]).

NOT the same axis as core/merge_policy.py's no_merge.flag: that answers a
PRE-merge question ("should this file ever be auto-suggested for merging"),
this module answers a POST-merge question ("what actually happened to this
file"). A file can be status=canonical and no_merge-protected simultaneously
forever with no merge history at all -- the two never collapse into one enum.

Absence of a record for a file_id means status="canonical" -- most library
files never touch a merge decision, so nothing is backfilled for them; only
files that have actually been through a merge/reconciliation decision ever
get an entry in the store.
"""
from __future__ import annotations

import json
import threading
from typing import Any, Callable

from core import book_doc, book_text
from core.settings import FILE_STATE_PATH, LIBRARY_DIR, RAW_DIR


# `needs_reconciliation` flags an unverified merge RECORD ("identity DB has no
# resolvable absorption", "chapter-count mismatch", "title-root mismatch"), not
# unreadable content: the entry is a real library book. Hiding it made 263 books
# vanish from 55 series views (2026-09-27: 1-5 of 환불불가 여행). Only statuses
# whose content lives elsewhere (merged, redirect) or is gone (deleted) are hidden.
_BROWSABLE_STATUSES = {"canonical", "needs_reconciliation"}

_lock = threading.Lock()

# Generation-counter cache, matching core.series_registry.all_series()'s own
# pattern (module-level cache, bumped only by this module's own writes) --
# same caching architecture across the two per-file/per-series state stores
# rather than two different invalidation philosophies.
_cache: dict[str, Any] = {"data": None}
_generation = 0
_cached_generation = -1


def _load() -> dict[str, dict]:
    global _cached_generation
    if _cache["data"] is not None and _cached_generation == _generation:
        return _cache["data"]
    try:
        data = json.loads(FILE_STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    _cache["data"] = data
    _cached_generation = _generation
    return data


def get_status(file_id: str) -> dict:
    """Never None -- {"status": "canonical"} when no record exists, so
    callers never null-check."""
    record = _load().get(file_id)
    if not record:
        return {"status": "canonical"}
    return dict(record)


def is_absorbing_canonical(file_id: str) -> bool:
    """Direct replacement for every (dir / "consolidated.flag").exists()
    check -- true iff this file_id's own absorbed list is non-empty."""
    return bool(get_status(file_id).get("absorbed"))


def holds_merged_content(file_id: str) -> bool:
    """True when library/<file_id>/output.txt holds chapters its own raw
    file does not, so regenerating it from raw would destroy them.

    The single write-point check for db.process_library_file() (2026-10-01).
    Besides consolidated.flag and file_state.absorbed, it also trusts the
    identity DB: a member recorded as absorbed that is not a live library
    entry (or whose books row is gone) means its chapters may live only inside
    this output.txt. That third test caught postype_1000004_dddddddd, whose
    flag vanished with no file_state record. A split group whose members
    are all live books again is not protected, and neither is a book whose own
    raw file has as many chapters as it does: a rebuild loses none. Records left
    behind by a split kept 69 such books from ever taking a re-crawl (2026-12-01).

    With no output.txt there is nothing to destroy: the merged chapters are gone already and a rebuild only writes this post's
    own text. Without this line a stale identity row (a member of the retired physical merge) kept saved posts out of
    library/ for good, and the extension reported the save as "failed" (2026-11-18: postype_10000008, postype_10000009).
    """
    if not book_text.exists(LIBRARY_DIR / file_id / "output.txt"):
        return False
    if (LIBRARY_DIR / file_id / "consolidated.flag").exists() or is_absorbing_canonical(file_id):
        return True
    from core.identity import absorbed_members
    members, dangling = absorbed_members(file_id)
    if not (dangling or any(not (LIBRARY_DIR / m).is_dir() for m in members)):
        return False
    return not _raw_has_every_chapter(file_id)


def _chapter_count(doc: book_doc.BookDoc) -> int:
    """A text that is not cut into chapters counts as one."""
    return max(len(doc.chapters), 1)


def _raw_has_every_chapter(file_id: str) -> bool:
    raw = RAW_DIR / f"{file_id}.txt"
    if not raw.is_file():
        return False
    book = book_text.read_doc(LIBRARY_DIR / file_id / "output.txt")
    return _chapter_count(book_doc.from_text(raw.read_text(encoding="utf-8", errors="replace"))) >= _chapter_count(book)


def filter_browsable_sources(
    sources: list[dict], is_live: Callable[[str], bool] | None = None,
) -> list[dict]:
    """The one shared replacement for the 3 independently-hand-rolled
    staleness filters this project had before (series_registry's own
    views_by_id-keys check, mobile_reader's safe_book_path() check, and
    api/series.py's _book_for_source() check). A source is browsable when
    file_state says canonical or needs_reconciliation (or has no record at
    all -- the implicit default) AND, if is_live is given, the caller's own
    already-in-memory liveness check also passes. is_live stays meaningful even after this
    change: a file removed via core.trash_ops has no file_state record at
    all (this module doesn't know about trashing) and would otherwise
    wrongly still count as browsable without that second check."""
    result = []
    for source in sources:
        file_id = source.get("file_id")
        if not file_id:
            continue
        if get_status(file_id).get("status") not in _BROWSABLE_STATUSES:
            continue
        if is_live is not None and not is_live(file_id):
            continue
        result.append(source)
    return result
