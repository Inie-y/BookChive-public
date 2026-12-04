"""library/index.json schema version -- the "is this file built by the
current row builder?" signal.

Bump INDEX_SCHEMA_VERSION whenever core.library_index's row builder
(_metadata_for_entity and its _*_fields helpers) adds, removes, or changes
the meaning of a field. On next app start, heal_index_if_stale() sees the
older version and does a full rebuild, so every row gets the new field --
not just the rows an incremental upsert happens to touch.

Partial writers (patch_index_book, batch_update_index_items) must carry the
file's EXISTING version forward: they refresh only some rows, so stamping
the current version would certify the untouched stale rows as current.

History:
  1 -- original schema (no explicit tracking).
  2 -- 2026-10-01: rows carry `consolidated` (added to the builder
       2026-09-04, but never backfilled -- only 364 of 1833 rows had it).
  3 -- 2026-10-12: rows carry `chapterUnit` (per-work 화/권/부/장/편 detected
       from chapter titles, '' = show a bare number).
  4 -- 2026-10-12: rows carry `seriesId` (seriesCount/seriesViewCount were
       persisted since 2026-08-27 but the id the list dedupes by was not, so
       mobile showed every volume of a series as its own row).
  5 -- 2026-10-12: rows carry `seriesOrder` (0-based position in the series,
       -1 = none) so the reader can step prev/next across volumes using only
       the library list.
  6 -- 2026-10-12: `seriesOrder` is now STORY order (core.series_order: bare
       title = episode 1, numbers ascending, side stories last) instead of
       registry insertion order; rows built before must be recomputed.
"""
from __future__ import annotations

from typing import Any

INDEX_SCHEMA_VERSION = 6


def payload_version(payload: Any) -> int:
    """The version stamped in a parsed index.json payload; 1 when absent
    or malformed (pre-versioning files are treated as legacy schema 1)."""
    if isinstance(payload, dict):
        version = payload.get("version")
        if isinstance(version, int) and not isinstance(version, bool):
            return version
    return 1


def schema_is_outdated(payload: Any) -> bool:
    return payload_version(payload) < INDEX_SCHEMA_VERSION
