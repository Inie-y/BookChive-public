"""library/index.json read + parse cache, shared by the series API routes.

Split out of api/series.py 2026-09-09 (that file was 684 lines, over the
500 gate; see devlogs/TODO.md "server/api/series.py is 684 non-blank
lines"). Pure functions + one module-level cache -- no Flask, no routes.
The HTTP *response* caches (_detail_cache, _suggestions_cache) stay in
api/series.py: those are per-route concerns, not index-read concerns.

`library_dir` is passed in rather than imported so a test that does
`monkeypatch.setattr(api.series, "LIBRARY_DIR", tmp)` still steers this
module (the alternative -- importing LIBRARY_DIR here -- would need every
such test to patch two module attributes).
"""
import json
from collections import ChainMap
from collections.abc import MutableMapping
from datetime import datetime
from pathlib import Path

# (path, mtime) -> parsed rows. Path is part of the key (not just mtime) so a
# monkeypatched LIBRARY_DIR in one test can't collide with another test's
# tmp index that happens to share an mtime on a coarse-granularity clock.
_index_items_cache: tuple[tuple[str, int], list[dict]] | None = None


def _index_items(library_dir: Path) -> list[dict]:
    """library/index.json rows, (path, mtime)-cached. The raw parse is ~270ms
    on a ~4.4MB index; series_list / series_detail / series_suggestions each
    call this once per request, so without the cache a single "외 N편"
    popover open costs a full re-parse (2026-09-09 bug). Returns fresh
    shallow copies so a caller mutating a row can't poison the cache."""
    global _index_items_cache
    idx_path = library_dir / 'index.json'
    try:
        key = (str(idx_path), idx_path.stat().st_mtime_ns)
    except OSError:
        return []
    if _index_items_cache is not None and _index_items_cache[0] == key:
        return [dict(b) for b in _index_items_cache[1]]
    try:
        idx = json.loads(idx_path.read_text(encoding='utf-8'))
    except Exception:
        return []
    if isinstance(idx, list):
        items = [b for b in idx if isinstance(b, dict)]
    elif isinstance(idx, dict):
        items = [b for b in (idx.get('items') or idx.get('books') or []) if isinstance(b, dict)]
    else:
        items = []
    _index_items_cache = (key, items)
    return [dict(b) for b in items]


def _book_lookup_from_index(library_dir: Path) -> dict[str, dict]:
    """{file_id: index row} for every entry in library/index.json."""
    books = {}
    for item in _index_items(library_dir):  # (path, mtime)-cached
        fid = str(item.get('id') or item.get('file_id') or item.get('fileId') or '').strip()
        if fid:
            books[fid] = item
    return books


# (the _index_items_cache key, {file_id: row}) for _shared_book_lookup.
_shared_lookup_cache: tuple[tuple[str, int], dict[str, dict]] | None = None


def _shared_book_lookup(library_dir: Path) -> MutableMapping[str, dict]:
    """_book_lookup_from_index without the per-call copy, for callers that only READ the rows: the sync builds every
    series' detail in one pass, and copying ~10,000 rows for each of ~630 series took most of it. Entries the caller
    adds (_book_for_source) stay in this call's own layer; the rows themselves are shared and must not be changed."""
    global _shared_lookup_cache
    idx_path = library_dir / 'index.json'
    try:
        key = (str(idx_path), idx_path.stat().st_mtime_ns)
    except OSError:
        return {}
    if _shared_lookup_cache is None or _shared_lookup_cache[0] != key:
        lookup = _book_lookup_from_index(library_dir)
        if not lookup:
            return {}                      # unreadable just now: try again on the next call
        _shared_lookup_cache = (key, lookup)
    return ChainMap({}, _shared_lookup_cache[1])


def _suggestion_book_meta(book_ids: list[str], book_lookup: dict) -> list[dict]:
    """Per-book metadata for the merge-suggestion detail view."""
    result = []
    for bid in book_ids:
        meta = book_lookup.get(str(bid)) or {}
        modified = meta.get('modified')
        date_str = ''
        if isinstance(modified, (int, float)) and modified:
            try:
                date_str = datetime.fromtimestamp(int(modified)).strftime('%Y-%m-%d')
            except Exception:
                pass
        series_id = str(meta.get('series_id') or '')
        source_url = str(meta.get('source_url') or '')
        platform = ''
        if series_id and ':' in series_id:
            platform = series_id.split(':')[0]
        elif 'postype.com' in source_url:
            platform = 'postype'
        elif 'joara.com' in source_url:
            platform = 'joara'
        elif 'dcinside.com' in source_url or 'dcimg' in source_url:
            platform = 'dcinside'
        result.append({
            'file_id': str(bid),
            'title': str(meta.get('title') or ''),
            'subtitle': str(meta.get('subtitle') or ''),
            'chapterCount': int(meta.get('chapterCount') or 0),
            'charCount': int(meta.get('charCount') or 0),
            'date': date_str,
            'source_url': source_url,
            'series_id': series_id,
            'platform': platform,
        })
    return result
