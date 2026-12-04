"""Index/search rebuild operations shared by CLI and admin jobs."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class IndexSyncResult:
    items: int
    documents: int


def sync_library_index(ids: list[str] | None = None) -> IndexSyncResult:
    """Refresh library/index.json and the search DB in one observable operation.

    ids=None (default): full rebuild -- rescans every library entry. Use for
    --force/--rebuild-all sweeps where the whole library may have changed.

    ids=[...]: incremental -- upserts only these entries into index.json
    (one read-modify-write, not a full rescan) and indexes only these
    documents into the search DB. Use for "rebuild just these N books" callers
    (split operations, targeted rebuild) so a handful of changed books doesn't
    pay the cost of re-scanning the whole library. An empty list is a no-op
    (no files touched) -- see DEVLOG [Cleaning P16]: a rebuild that changed
    nothing used to still pay the full-rescan cost.
    """
    if ids is not None:
        if not ids:
            return IndexSyncResult(items=0, documents=0)
        from core.library_index import batch_update_index_items
        from core.library_search import upsert_search_document

        upserted = batch_update_index_items(upsert_ids=ids)["upserted"]
        items = [item for item in upserted.values() if item is not None]
        indexed = sum(1 for item in items if upsert_search_document(item))
        return IndexSyncResult(items=len(items), documents=indexed)

    from core.library_index import write_library_index
    from core.library_search import rebuild_search_db

    items = write_library_index()
    indexed = rebuild_search_db(items)
    return IndexSyncResult(items=len(items), documents=indexed)


def refresh_series_rows(ids: list[str]) -> int:
    """After a series edit: recompute only the series fields of these index rows (no row rebuild, no search
    re-index -- see core.library_index.patch_series_fields). Returns how many rows were recomputed."""
    from core.library_index import patch_series_fields

    return patch_series_fields(ids)
