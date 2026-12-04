"""Keep library/ and index.json in step: books complete on disk but missing from the index.

index.json is what BookChive's list reads; check-exists (the extension popup's "already saved?") reads library/. A capture
writes the library entry first and the index entry afterwards, in a detached process (scripts/native_host.py); when that
process lost the race for index.json.lock the error was only logged, and the book stayed saved but invisible (2026-11-05,
"Twinkling Twisted Tale 3": 122 books stranded, 42 lock timeouts in data/logs/mobile_push.log).

finish_index_for()       the index + search update for some books, retrying a lock timeout
index_lists()            cheap "does index.json list this book?" (no JSON parse; check-exists asks it on every popup open)
find_unindexed_ids()     books complete on disk that the index does not list
heal_unindexed_entries() put those into the index (called at app start by library_index.heal_index_if_stale)
"""
from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Iterable
from typing import Any

from core import book_meta_store, book_text
from core.library_constants import load_excluded_ids
from core.settings import LIBRARY_DIR


# A burst of captures starts one detached process each, and every one waits on the same lock (10 s each, ~2 s per index
# rewrite): the tail of a burst timed out. Waiting again is what they should have done.
_RETRY_ATTEMPTS = 3
_RETRY_WAIT_SECONDS = 2.0
_HEAL_CHUNK = 50          # books per index round trip: one lock hold, one rewrite


def finish_index_for(file_ids: Iterable[str], attempts: int = _RETRY_ATTEMPTS) -> dict[str, Any]:
    """index.json + library.db for books whose library entry exists. One index round trip for the whole batch.

    A lock TIMEOUT is retried (`attempts` tries in all); any other error is not (it will not fix itself, and a retry
    could not make a refusal to overwrite a populated index any safer). Never raises; ids it could not finish are listed."""
    result: dict[str, Any] = {"indexed": 0, "search_indexed": 0, "failed": []}
    ids = [str(i) for i in file_ids]
    if not ids:
        return result
    try:
        from core.library_index import batch_update_index_items
        from core.library_search import upsert_search_document
        upserted = None
        for attempt in range(1, max(1, attempts) + 1):
            try:
                upserted = batch_update_index_items(upsert_ids=ids)["upserted"]
                break
            except TimeoutError as exc:
                print(f"[index_reconcile] index lock busy (try {attempt}/{attempts}): {exc}", file=sys.stderr)
                if attempt >= attempts:
                    raise
                time.sleep(_RETRY_WAIT_SECONDS)
    except Exception as exc:
        print(f"[index_reconcile] index update failed: {exc}", file=sys.stderr)
        result["failed"] = ids
        return result
    for file_id, item in (upserted or {}).items():
        if not item:
            result["failed"].append(file_id)
            continue
        result["indexed"] += 1
        try:
            result["search_indexed"] += int(bool(upsert_search_document(item)))
        except Exception as exc:
            print(f"[index_reconcile] search index failed for {file_id}: {exc}", file=sys.stderr)
            result["failed"].append(file_id)
    if result["failed"]:
        print(f"[index_reconcile] `manage.py sync-index` heals: {result['failed']}", file=sys.stderr)
    return result


def index_lists(file_id: str) -> bool:
    """True when index.json lists this book. A text search for its `"id": "<id>"`: the index is ~10 MB and this runs on
    every popup open, so it is not parsed. The closing quote keeps `a` from matching `a_extra`."""
    try:
        text = (LIBRARY_DIR / "index.json").read_text(encoding="utf-8")
    except OSError:
        return False
    return f'"id": {json.dumps(file_id)}' in text


def _indexed_ids() -> set[str] | None:
    """Ids the index lists, or None when index.json cannot be read (then nothing may be concluded from it)."""
    try:
        data = json.loads((LIBRARY_DIR / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return None
    return {str(it.get("file_id") or it.get("id") or "") for it in items if isinstance(it, dict)}


def find_unindexed_ids(limit: int = 0) -> list[str]:
    """Books with output.txt + metadata.json (what the index builds a row from) that index.json does not list, minus the
    excluded ones. Sorted; `limit` caps the list (0 = all). Empty when the index is unreadable."""
    indexed = _indexed_ids()
    if indexed is None:
        return []
    excluded = load_excluded_ids()
    try:
        names = os.listdir(LIBRARY_DIR)
    except OSError:
        return []
    has_meta = book_meta_store.ids()
    has_text = book_text.library_ids()
    found = sorted(name for name in names if name not in indexed and name not in excluded and name in has_meta and name in has_text)
    return found[:limit] if limit else found


def heal_unindexed_entries(limit: int = 0, chunk: int = _HEAL_CHUNK) -> dict[str, Any]:
    """Put every stranded book into index.json (+ library.db), `chunk` at a time. Returns {found, indexed, failed}."""
    ids = find_unindexed_ids(limit)
    out: dict[str, Any] = {"found": len(ids), "indexed": 0, "failed": []}
    for start in range(0, len(ids), max(1, chunk)):
        part = finish_index_for(ids[start:start + chunk])
        out["indexed"] += part["indexed"]
        out["failed"] += part["failed"]
    if ids:
        print(f"[index_reconcile] {out['indexed']}/{out['found']} stranded book(s) added to the index", file=sys.stderr)
    return out
