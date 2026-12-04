"""Library index cache, file-signature helpers, and records query response.

Extracted from api/shared.py. Import these from api.shared for backward compatibility.
"""
import hashlib
import os
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, cast

from flask import request, jsonify, Response
from flask.typing import ResponseReturnValue

from core.settings import RAW_DIR, OVERRIDES_DIR, SERIES_DIR
from core.file_inventory import text_files
from core.library_index import (
    INDEX_PATH as LIBRARY_INDEX_PATH, load_library_index, query_library_index, matches_search_query,
    matches_search_query_fuzzy, fuzzy_can_match,
)
from core.comments import comments_of
from core.cover_fallback import add_body_image
from core.custom_image_overlay import apply_custom_images
from core.custom_images import custom_images_signature
from core import thread_edit
from core.overrides import load_overrides_bulk
from core.series_rating import series_ratings
from core.series_registry import file_series_index, pinned_series_snapshot, series_summary_for_file
from api.state_helpers import _book_progress


# ── Cache data structures ─────────────────────────────────────────────────────

_library_cache_lock = threading.Lock()
_library_cache: dict[object, dict[str, Any]] = {}
_LIBRARY_CACHE_MAX_ENTRIES = 8
_signature_cache: dict[str, dict[str, Any]] = {}

_API_CACHE_STRIP = frozenset({
    'name',
    'path',
    'libraryPath',
    'library_path',
    'libraryName',
    'authorPath',
    'modifiedNs',
    'extra',
    'updated_at',
})

# Keyed by (raw_sig, index_sig) → list[dict]. Evicted when either signature changes.
_thread_meta_cache: dict = {}


# ── Invalidation ──────────────────────────────────────────────────────────────

def _invalidate_library_cache() -> None:
    with _library_cache_lock:
        _library_cache.clear()
        _signature_cache.clear()


# ── Signature helpers ─────────────────────────────────────────────────────────

def _dir_signature(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def _library_index_signature() -> tuple[int, int] | None:
    try:
        stat = LIBRARY_INDEX_PATH.stat()
        return (stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None


def _raw_text_signature() -> tuple[int, int] | None:
    return _dir_signature(RAW_DIR)


def _series_registry_signature() -> tuple[tuple[str, int, int], ...] | None:
    """Per-file (name, mtime, size) signature, computed fresh every call --
    deliberately NOT routed through _cached_path_signature()'s dir-mtime
    fast path. That fast path skips the full per-file stat pass whenever the
    containing directory's own mtime hasn't moved -- safe only when every
    write to that directory is an atomic tmp-write + replace (which DOES
    bump the directory's mtime, confirmed empirically), unsafe for a plain
    in-place write_text() to an existing file (confirmed empirically NOT to
    bump it). core.overrides._atomic_write_json() already does the former,
    which is why _override_signature() below can safely reuse that fast
    path. core.series_registry._save_series() used to do the latter --
    fixed at the source (see its own docstring) to match overrides' atomic
    pattern instead of working around it here. This function stays on the
    full per-file pass anyway rather than switching to the now-safe fast
    path too: it stays correct regardless of how series_registry writes in
    the future, instead of being re-coupled to that one fix holding. At
    ~150 files in data/series/ today, the full glob+stat pass every request
    is cheap enough not to need the fast path at all."""
    if not SERIES_DIR.exists():
        return None
    return _scandir_signature(SERIES_DIR, '.json')


def _scandir_signature(directory: Path, suffix: str) -> tuple[tuple[str, int, int], ...]:
    """Same value as _paths_signature over the sorted *suffix files, but from one directory listing: on Windows a DirEntry
    already carries its size and mtime, so there is no stat() call per file (682 of them cost 0.3 s on every request)."""
    rows: list[tuple[str, int, int]] = []
    with os.scandir(directory) as entries:
        for entry in entries:
            if not entry.name.lower().endswith(suffix):
                continue
            try:
                stat = entry.stat()
            except OSError:
                continue
            rows.append((entry.name, stat.st_mtime_ns, stat.st_size))
    rows.sort(key=lambda row: row[0].casefold())
    return tuple(rows)


def _paths_signature(paths: Iterable[Path]) -> tuple[tuple[str, int, int], ...]:
    result: list[tuple[str, int, int]] = []
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            continue
        result.append((path.name, stat.st_mtime_ns, stat.st_size))
    return tuple(result)


def _cached_path_signature(
    name: str,
    root: Path,
    paths_fn: Callable[[], Iterable[Path]],
) -> tuple[tuple[str, int, int], ...]:
    dir_sig = _dir_signature(root)
    cached = _signature_cache.get(name)
    if cached and cached.get('dir_sig') == dir_sig:
        return cast(tuple[tuple[str, int, int], ...], cached.get('signature'))
    signature = _paths_signature(paths_fn())
    _signature_cache[name] = {'dir_sig': dir_sig, 'signature': signature}
    return signature


def _override_signature() -> tuple[tuple[str, int, int], ...] | None:
    if not OVERRIDES_DIR.exists():
        return None
    return _cached_path_signature(
        'overrides',
        OVERRIDES_DIR,
        lambda: sorted(OVERRIDES_DIR.glob('*.json'), key=lambda p: p.name.casefold()),
    )


# ── Cache store + HTTP helpers ────────────────────────────────────────────────

def _library_cache_store(cache_key: object, items: Iterable[dict[str, Any]]) -> None:
    with _library_cache_lock:
        if len(_library_cache) >= _LIBRARY_CACHE_MAX_ENTRIES:
            _library_cache.pop(next(iter(_library_cache)), None)
        stripped = [
            {k: v for k, v in item.items() if k not in _API_CACHE_STRIP}
            for item in items
        ]
        _library_cache[cache_key] = {'items': stripped}


def _library_response_etag(cache_key: object, offset: int, limit: int, total: int) -> str:
    payload = repr((cache_key, int(offset), int(limit), int(total))).encode('utf-8', errors='replace')
    return hashlib.sha1(payload).hexdigest()


def _etagged_json(payload: dict[str, Any]) -> ResponseReturnValue:
    etag = str(payload.pop('_etag', '') or '')
    if etag and request.if_none_match.contains(etag):
        response = Response(status=304)
        response.set_etag(etag)
        response.headers['Cache-Control'] = 'no-cache'
        return response
    response = jsonify(payload)
    if etag:
        response.set_etag(etag)
        response.headers['Cache-Control'] = 'no-cache'
    return response


# ── Thread meta cache ─────────────────────────────────────────────────────────

_thread_item_cache: dict[tuple, dict[str, Any]] = {}


def _thread_item_key(group: Any) -> tuple | None:
    """(handle, root_id, [(path, mtime_ns, size), ...]) -- None when a file cannot be stat'ed."""
    stamps = []
    for path in group.paths:
        try:
            st = path.stat()
        except OSError:
            return None
        stamps.append((str(path), st.st_mtime_ns, st.st_size))
    return (group.handle, group.root_id, tuple(stamps))


def _get_thread_meta(library_ids: set[str]) -> list[dict[str, Any]]:
    """Return one library entry PER THREAD, cached by (raw_sig, index_sig).

    Each distinct thread cluster (see mobile_reader.list_thread_groups()) is
    its own book — not aggregated per Twitter author. Progress is NOT
    included here — applied per-request.
    """
    raw_sig = _raw_text_signature()
    idx_sig = _library_index_signature()
    cache_key = (raw_sig, idx_sig)
    cached = _thread_meta_cache.get(cache_key)
    if cached is not None:
        return _with_user_facts([item for item in cached if item['id'] not in library_ids])

    from mobile_reader import list_thread_groups, thread_book_id, _file_tweet_ids, parse_front_matter_metadata
    from core.thread_tweet_stats import root_stats_from_text
    from core.thread_dates import thread_first_added_ms
    from core.thread_format import (
        clean_thread_display_name,
        thread_collection_title,
        thread_first_card_excerpt,
        thread_first_card_media,
        thread_root_published_at,
    )

    raw_paths = [p for p in text_files(RAW_DIR) if p.name.endswith('.thread.txt')]

    items: list[dict[str, Any]] = []
    seen_item_keys: dict[tuple, dict[str, Any]] = {}
    for group in list_thread_groups(raw_paths):
        # Per-thread memo on the files' own stat: a capture changes the raw dir and index.json
        # (so the whole-list key above misses), but 260+ untouched threads must not be re-parsed
        # (each parse reads and block-parses the full thread twice, ~50 ms each).
        item_key = _thread_item_key(group)
        memo = _thread_item_cache.get(item_key) if item_key else None
        if memo is not None:
            seen_item_keys[item_key] = memo
            items.append(dict(memo))
            continue
        try:
            # group.paths is ascending root_tweet_id (list_thread_groups()
            # already sorts) — a re-crawl overlap group, not different
            # threads, so "earliest"/"newest" here means "first crawl" vs
            # "freshest re-crawl" of the SAME thread.
            matched = group.paths
            newest = matched[-1]
            earliest = matched[0]
            # Read the full text, not a fixed character slice — a [:600] cap
            # here used to cut off before the closing "---" on any thread with
            # a long tweet_ids array, silently emptying every front-matter
            # field (see DEVLOG / tests/test_thread_header_truncation.py). The
            # regex fallbacks that used to compensate for that per-field are
            # gone too — the primary parse is reliable now, so they were only
            # ever masking the real bug.
            head = newest.read_text(encoding='utf-8', errors='replace')
            front = parse_front_matter_metadata(head)
            display_name = clean_thread_display_name(front.get('display_name') or group.handle)
            author_avatar = (front.get('author_avatar') or '').strip('"\'')
            # Title is this thread's own crawled title now — each book is
            # one real story, not a generic "{author} 썰타래" collection
            # label (that label is still the fallback for a missing title).
            title = front.get('title') or thread_collection_title(display_name)
            # Excerpt uses the EARLIEST file's first tweet ("첫 카드") —
            # a different file than the one used for display_name/avatar
            # above, which intentionally prefers the latest (freshest
            # re-crawl) instead.
            excerpt_source = head if earliest is newest else earliest.read_text(encoding='utf-8', errors='replace')
            excerpt = thread_first_card_excerpt(excerpt_source)
            preview_images = thread_first_card_media(excerpt_source)
            modified = max(int(p.stat().st_mtime) for p in matched)
            root_stats = root_stats_from_text(head, group.root_id)
            # tweet_ids union across the group's files (cheap front-matter
            # read, already used for overlap detection) — not a full tweet
            # body parse, which _get_thread_meta has always avoided doing
            # for every thread on every cache rebuild.
            tweet_count = len(set().union(*(_file_tweet_ids(p) for p in matched))) or len(matched)
            book_id = thread_book_id(group.handle, group.root_id)
            item = {
                'id': book_id,
                'file_id': book_id,
                'fileName': book_id,
                'title': title,
                # the post the thread starts with (a capture may have been made from any later one)
                'sourceUrl': f'https://x.com/{group.handle}/status/{group.root_id}',
                'author': display_name,
                'displayName': display_name,
                'authorHandle': group.handle,
                'authorAvatar': author_avatar,
                'excerpt': excerpt,
                'previewImages': preview_images,
                'tags': [],
                'adult': False,
                # One book = one merged reading unit, same invariant every
                # other book type has (chapterCount == len(chapters) the
                # reader actually gets back). Tweet count for display is a
                # separate field — see design/components/LibraryCommon.tsx
                # threadCountLabel().
                'chapterCount': 1,
                'tweetCount': tweet_count,
                'source_type': 'twitter_thread',
                'content_type': 'thread',
                'contentKind': 'thread',
                'fandom': '',
                'pairing': [],
                'modified': modified,
                'publishedAt': thread_root_published_at(book_id),     # when it was posted on X
                'firstAddedAt': thread_first_added_ms(matched),       # when it was saved here
                'views': root_stats.get('view', 0),        # the root tweet's own counts (extension capture)
                'likeCount': root_stats.get('like', 0),
                'has_raw': True,
            }
            items.append(item)
            if item_key:
                seen_item_keys[item_key] = item
        except Exception as exc:
            # One broken thread must not hide the others, but must not vanish silently either.
            print(f'[library_cache] thread {group.handle}:{group.root_id} skipped: {exc}')

    _thread_item_cache.clear()          # only threads seen this pass survive: old stat versions drop out
    _thread_item_cache.update(seen_item_keys)
    if len(_thread_meta_cache) >= 2:
        _thread_meta_cache.clear()
    _thread_meta_cache[cache_key] = items
    return _with_user_facts([item for item in items if item['id'] not in library_ids])


def _with_user_facts(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Copies of the thread rows with what the user changed laid over them (not cached: an edit shows at once). Every
    list of threads comes through here: the library, an author's works, series and their suggestions."""
    overrides = load_overrides_bulk([str(item.get('id') or '') for item in items])
    return [{**item, **thread_edit.meta_overrides(str(item.get('id') or ''), overrides.get(str(item.get('id') or '')) or {})}
            for item in items]


# ── Library records response ──────────────────────────────────────────────────

def _resolve_web_image_url(row: dict[str, Any], value: str) -> str:
    value = str(value or '').strip()
    if not value:
        return ''
    if value.startswith(('http://', 'https://')):
        from urllib.parse import quote as _quote
        return f'/api/proxy/image?url={_quote(value, safe="")}'
    if value.startswith('/api/'):
        return value
    if value.startswith('images/'):
        from urllib.parse import quote as _quote
        book_id = str(row.get('id') or row.get('file_id') or '').strip()
        rel = value[len('images/'):].lstrip('/\\')
        if book_id and rel:
            return f'/api/library/{_quote(book_id, safe="")}/images/{_quote(rel, safe="/")}'
    return value


def _fetch_source_status_map() -> dict[str, Any]:
    try:
        from db import get_source_status_map
        return get_source_status_map()
    except Exception:
        return {}


def _load_reader_state_normalized() -> dict[str, Any]:
    from mobile_reader import load_state as reader_load_state
    state = reader_load_state()
    if not isinstance(state.get('readChapters'), dict):
        state['readChapters'] = {}
    if not isinstance(state.get('current'), dict):
        state['current'] = None
    return state


def _add_thread_series(rows: list[dict[str, Any]], views_by_id: dict[str, int]) -> None:
    """Series fields of thread rows, from the registry (threads are not index rows, so nothing persists them)."""
    from core.series_registry import get_series, series_positions

    with pinned_series_snapshot():
        summary_of = _series_summary_once_per_series(views_by_id)
        positions: dict[str, dict[str, int]] = {}
        titles: dict[str, str] = {}
        for row in rows:
            summary = summary_of(row['id'])
            if not summary:
                continue
            sid = str(summary['id'])
            if sid not in positions:
                positions[sid] = series_positions(sid, views_by_id)
                titles[sid] = str((get_series(sid) or {}).get('title') or '')
            row.update(
                seriesId=sid, seriesCount=summary['count'], seriesViewCount=summary.get('totalViews', 0),
                seriesOrder=positions[sid].get(row['id'], -1), seriesTitle=titles[sid],
            )


def _build_thread_row(item: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    row = dict(item)
    row.update(seriesId='', seriesCount=0, seriesViewCount=0, seriesOrder=-1)
    row['progress'] = _book_progress(row['id'], row.get('chapterCount', 0), state)
    row['authorAvatar'] = _resolve_web_image_url(row, row.get('authorAvatar') or row.get('author_avatar') or '')
    return row


def _views_by_id_map(extra_live_ids: Iterable[str] = ()) -> dict[str, int]:
    """{file_id: views} for every book in the library, built once per
    response (not once per row) so series_summary_for_file()'s aggregate
    view-count sum stays an in-memory lookup, not per-member file I/O.
    load_library_index() is mtime-cached, so this is cheap even though
    _build_library_rows() already has its own (possibly filtered/searched)
    `records` -- a series card's total must include every member regardless
    of whether the current search/filter matched them, so this always reads
    the FULL index, not the request's own filtered result set."""
    views = {
        str(item.get('id') or item.get('file_id') or ''): int(item.get('views') or 0)
        for item in load_library_index()
    }
    for book_id in extra_live_ids:      # thread books are virtual: not in the index, but live series members
        views.setdefault(book_id, 0)
    return views


def _apply_series_rating(row: dict[str, Any], series_rating_by_id: dict[str, float] | None) -> None:
    if row.get('seriesId') and series_rating_by_id and row['seriesId'] in series_rating_by_id:
        row['rating'] = series_rating_by_id[row['seriesId']]


def book_rows_for_push(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Index rows for the D1 push, with what the PC list adds on top that the phone cannot compute: the series rating and a
    source status (only when there is one, so unchanged rows keep their hash). Progress / has_raw stay PC-side."""
    ratings = series_ratings()
    status = _fetch_source_status_map()
    rows = []
    for record in records:
        row = dict(record)
        _apply_series_rating(row, ratings)
        found = status.get(str(row.get('id') or ''))
        if found:
            row.update(sourceStatus=found.get('status', ''), sourceStatusMsg=found.get('msg', ''))
        rows.append(row)
    for row in rows:
        add_body_image(row)
    apply_custom_images(rows)           # the phone shows the pictures the user set by hand (files go up via core.custom_image_push)
    return rows


def _views_with_threads(thread_meta: list[dict[str, Any]]) -> dict[str, int]:
    views = _views_by_id_map(item['id'] for item in thread_meta)
    views.update({item['id']: int(item.get('views') or 0) for item in thread_meta})   # a thread series' total counts them
    return views


def thread_rows_for_push() -> list[dict[str, Any]]:
    """Thread rows for the D1 push: same series fields as the PC list, or the phone never shows a thread series."""
    thread_meta = _get_thread_meta(set())
    rows = [
        {**row, 'seriesId': '', 'seriesCount': 0, 'seriesViewCount': 0, 'seriesOrder': -1}
        for row in with_thread_comments(thread_meta)
    ]
    _add_thread_series(rows, _views_with_threads(thread_meta))
    return rows


def _build_library_row(
    item: dict[str, Any],
    state: dict[str, Any],
    raw_ids: set[str],
    source_status_map: dict[str, Any],
    views_by_id: dict[str, int] | None = None,
    series_rating_by_id: dict[str, float] | None = None,
    summary_of_file: Any = None,
) -> dict[str, Any]:
    row = dict(item)
    row['progress'] = _book_progress(row['id'], row.get('chapterCount', 0), state)
    row['has_raw'] = row['id'] in raw_ids
    _ss = source_status_map.get(row['id'], {})
    row['sourceStatus'] = _ss.get('status', '') if _ss else ''
    row['sourceStatusMsg'] = _ss.get('msg', '') if _ss else ''
    row['cover'] = _resolve_web_image_url(row, row.get('cover', ''))
    add_body_image(row)
    row['authorAvatar'] = _resolve_web_image_url(row, row.get('authorAvatar') or row.get('author_avatar') or '')
    summary = (summary_of_file or (lambda fid: series_summary_for_file(fid, views_by_id=views_by_id)))(row['id'])
    row['seriesCount'] = summary['count'] if summary else 0
    row['seriesViewCount'] = summary.get('totalViews', 0) if summary else 0
    # The series_registry id itself (e.g. "postype:1"), not just its count --
    # the Library Series-card expandable panel (2026-08-27) needs this to
    # fetch /api/series/detail?id=... on demand when a card is expanded.
    row['seriesId'] = summary.get('id', '') if summary else ''
    # A rating belongs to the series (core.series_rating): every member shows the series' rating, a file added later
    # included. A file with no (multi-file) series keeps its own.
    _apply_series_rating(row, series_rating_by_id)
    # Story order (core.series_order) is computed with every member's title when
    # the index is built; keep that persisted value rather than recomputing from
    # registry order here, which would override it with insertion order.
    row['seriesOrder'] = int(item.get('seriesOrder', -1)) if summary else -1
    return row


def with_thread_comments(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Thread books are virtual (not in the library index, so no override is merged into them): attach each one's own
    comments and rating from its override file, one directory pass for all of them. Also used for the push to D1."""
    from core.series_rating import clamp_rating
    overrides = load_overrides_bulk([str(item.get('id') or '') for item in items])
    out = []
    for item in items:
        own = overrides.get(str(item.get('id') or '')) or {}
        out.append({**item, 'comments': comments_of(own), 'rating': clamp_rating(own.get('rating'))})   # a thread's own, not its series'
    return out


def _build_thread_rows(
    thread_meta: list[dict[str, Any]], q_key: str, mode: str, state: dict[str, Any],
    match_fn=matches_search_query,
) -> list[dict[str, Any]]:
    matched = [item for item in thread_meta if not q_key or match_fn(item, q_key, mode)]
    return [_build_thread_row(item, state) for item in with_thread_comments(matched)]


def _build_library_rows(
    records: list[dict[str, Any]],
    state: dict[str, Any],
    raw_ids: set[str],
    source_status_map: dict[str, Any],
    views_by_id: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    views_by_id = views_by_id if views_by_id is not None else _views_by_id_map()
    with pinned_series_snapshot():      # one series-dir stat for the whole build, not one per row
        series_rating_by_id = series_ratings()
        summary_of_file = _series_summary_once_per_series(views_by_id)
        return [
            _build_library_row(item, state, raw_ids, source_status_map, views_by_id, series_rating_by_id, summary_of_file)
            for item in records
        ]


def _series_summary_once_per_series(views_by_id: dict[str, int]) -> Any:
    """file_id -> series summary, computed ONCE per series: the summary (id / live count / total views) is the same for
    every member, and each computation filters all of the series' sources. Per book it cost 8 s of a 10 s cold list build
    (a 300-member series = 90,000 status lookups); same approach as core/library_index.py's refresh of the series fields.
    A file the registry does not index is still answered by series_summary_for_file() (it returns None at once)."""
    series_of_file = file_series_index()
    memo: dict[str, Any] = {}

    def summary_of(file_id: str) -> Any:
        series_key = series_of_file.get(file_id)
        if not series_key:
            return series_summary_for_file(file_id, views_by_id=views_by_id)
        if series_key not in memo:
            memo[series_key] = series_summary_for_file(file_id, views_by_id=views_by_id)
        return memo[series_key]

    return summary_of


_raw_ids_memo: tuple[tuple[int, int] | None, set[str]] | None = None


def _raw_ids() -> set[str]:
    """Stems of every raw .txt, rebuilt only when RAW_DIR changes (taking 14,000 pathlib stems cost 0.3 s per new query)."""
    global _raw_ids_memo
    sig = _raw_text_signature()
    memo = _raw_ids_memo
    if memo is not None and memo[0] == sig:
        return memo[1]
    ids = {p.stem for p in text_files(RAW_DIR)}
    _raw_ids_memo = (sig, ids)
    return ids


def _compute_library_records_pass(
    q: str, tag: str, fandom: str, pairing: str, mode: str, fuzzy: bool,
) -> list[dict[str, Any]]:
    records = query_library_index(q=q, tag=tag, fandom=fandom, pairing=pairing, mode=mode, fuzzy=fuzzy)
    state = _load_reader_state_normalized()
    raw_ids = _raw_ids()
    library_ids = {item['id'] for item in records}
    source_status_map = _fetch_source_status_map()
    thread_meta = _get_thread_meta(library_ids)

    q_key = q.casefold()
    match_fn = matches_search_query_fuzzy if fuzzy else matches_search_query
    views_by_id = _views_with_threads(thread_meta)
    # A thread carries no tags, fandom or pairing, so a tag / fandom / pairing filter can match none of them.
    has_facet_filter = bool(tag.strip() and tag.strip().casefold() != 'all' or fandom.strip() or pairing.strip())
    all_items = [] if has_facet_filter else _build_thread_rows(thread_meta, q_key, mode, state, match_fn=match_fn)
    _add_thread_series(all_items, views_by_id)
    all_items.extend(_build_library_rows(records, state, raw_ids, source_status_map, views_by_id))
    apply_custom_images(all_items)
    all_items.sort(key=lambda x: x.get('modified', 0), reverse=True)
    return all_items


def _compute_library_records(q: str, tag: str, fandom: str, pairing: str, mode: str) -> list[dict[str, Any]]:
    """Exact match first (regular books + threads together); if a real query
    finds NOTHING at all, retry both collections with the jamo-level fuzzy
    matcher instead. Always exact-or-fuzzy together for both collections --
    never a mix, or a title-scoped search could show fuzzy-matched threads
    next to exact-only books with no visible reason for the difference (see
    matches_search_query()'s own [Search P0] precedent for why book/thread
    result consistency matters here)."""
    items = _compute_library_records_pass(q, tag, fandom, pairing, mode, fuzzy=False)
    if not items and q.strip() and fuzzy_can_match(q.casefold()):
        items = _compute_library_records_pass(q, tag, fandom, pairing, mode, fuzzy=True)
    return items


def _library_records_response(
    q: str = '',
    tag: str = '',
    fandom: str = '',
    pairing: str = '',
    offset: int = 0,
    limit: int = 100,
    mode: str = 'all',
    series: str = '',
    author: str = '',
) -> dict[str, Any]:
    """series='none': only rows that are in no real series (the series pickers' "hide" filter), applied to
    the cached full list so total / hasMore count the filtered set. author='unknown': only rows without a known
    author (core.schema.is_unknown_author, the Edit tab's "No author" list), filtered before paging."""
    q = (q or '').strip()
    tag = (tag or '').strip()
    fandom = (fandom or '').strip()
    pairing = (pairing or '').strip()
    mode = (mode or 'all').strip()
    cache_key = (
        q.casefold(),
        tag.casefold(),
        fandom.casefold(),
        pairing.casefold(),
        mode,
        _library_index_signature(),
        _override_signature(),
        _raw_text_signature(),
        _series_registry_signature(),
        custom_images_signature(),
    )

    with _library_cache_lock:
        cached = _library_cache.get(cache_key)
    all_items = cached['items'] if cached else None

    if all_items is None:
        all_items = _compute_library_records(q, tag, fandom, pairing, mode)
        _library_cache_store(cache_key, all_items)

    etag_key: tuple[Any, ...] = cache_key
    if (series or '').strip().lower() == 'none':
        all_items = [item for item in all_items if not item.get('seriesId')]
        etag_key = (*cache_key, 'series-none')
    if (author or '').strip().lower() == 'unknown':
        from core.schema import is_unknown_author
        all_items = [item for item in all_items if is_unknown_author(item.get('author'))]
        etag_key = (*etag_key, 'author-unknown')
    total = len(all_items)
    page = all_items[offset:offset + limit]
    return {
        'items': page,
        'total': total,
        'hasMore': (offset + limit) < total,
        'offset': offset,
        'limit': limit,
        '_etag': _library_response_etag(etag_key, offset, limit, total),
    }
