"""Cloudflare sync wrappers for BookChive API.

Extracted from api/shared.py. All symbols are re-exported from api/shared.py
for backward compatibility.
"""
from typing import Any

from mobile_reader import save_state as reader_save_state

try:
    from cloudflare_sync import (
        push_state as _cf_push_state,
        push_books as _cf_push_books,
        push_annotation as _cf_push_annotation,
        startup_pull as _cf_startup_pull,
    )
    _CF_SYNC_ENABLED = True
except ImportError:
    _CF_SYNC_ENABLED = False
    def _cf_startup_pull() -> dict[str, Any]:
        return {}


def _save_and_push_state(state: dict[str, Any]) -> dict[str, Any]:
    state_to_save = dict(state or {})
    state_to_save.pop('annotations', None)
    saved = reader_save_state(state_to_save)
    if _CF_SYNC_ENABLED:
        _cf_push_state(saved)
    return saved


def _push_books_if_enabled(wait: bool = False, only_changed: bool = True) -> None:
    if not _CF_SYNC_ENABLED:
        return
    try:
        from core.library_index import load_library_index
        from api.library_cache import book_rows_for_push
        records = book_rows_for_push(load_library_index())
        # Threads are virtual books (not in the index): without their rows the site never lists them.
        try:
            from api.library_cache import thread_rows_for_push
            records = [*records, *thread_rows_for_push()]
        except Exception as e:
            print(f'[cf_sync] thread rows skipped: {e}')
        _cf_push_books(records, wait=wait, only_changed=only_changed)
    except Exception as e:
        print(f'[cf_sync] push_books failed: {e}')


def _push_annotation_if_enabled(book_id: str, kind: str, entry: dict[str, Any], deleted: bool = False) -> None:
    if not _CF_SYNC_ENABLED:
        return
    _cf_push_annotation(book_id, kind, entry, deleted=deleted)
