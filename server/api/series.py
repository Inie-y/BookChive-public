"""Series CRUD + merge policy."""
import re
import threading

from flask import Blueprint, request, jsonify

from api.shared import LIBRARY_DIR
from api.auth import _require_admin_for_remote_mutation
# _book_lookup_from_index / _suggestion_book_meta + the index-parse cache moved
# to api/series_index_cache.py 2026-09-09 (this file was over the 500-line
# gate). Imported by name so a test monkeypatching api.series._book_lookup_
# from_index still steers the route calls; LIBRARY_DIR is passed on each call
# (not imported over there) so patching api.series.LIBRARY_DIR keeps working.
from api.series_index_cache import _book_lookup_from_index, _shared_book_lookup, _suggestion_book_meta
from core.merge_policy import apply_merge_policy
from core.series_titles import is_internal_series_title
from db import query_merge_policy

bp = Blueprint('series', __name__)

# Registry entries hidden from every series API surface (list, detail, counts).
# postype:1000013 ("2023 Summer") is a broken 1-source entry with a mojibake
# author -- excluded at the source so list/detail/UI all agree (user request
# 2026-09-06; single-point filter per Anti-Spaghetti Rule 3).
_HIDDEN_SERIES_IDS = {'postype:1000013'}

_suggestions_cache: tuple[tuple, float, list] | None = None
# Backstop only: the key below changes on any registry/index write, and Merge / Ignore patch the cached list
# in place. 30 s used to force a full recompute (5-13 s) every half minute of idleness.
_SUGGESTIONS_TTL = 900.0
# How long a request waits for a background refresh that is ALREADY computing the list: longer than a cold compute
# (13.7 s for the grouping alone, ~25 s with the index load; measured 2026-11-03 on 9,010 books).
_SUGGESTIONS_WAIT_SECONDS = 90.0

# Per-series /api/series/detail response cache. Keyed by the series' own
# registry-file mtime + the library index mtime, so ANY registry mutation
# (_save_series rewrites data/series/<id>.json) or an index rebuild
# invalidates the entry for free -- no manual .clear() call to keep in sync
# with every mutation route. Fixes "불러오는데 시간이 너무 많이 걸림"
# (2026-09-09): the route re-parsed the ~4.4MB library/index.json (~270ms)
# on every "외 N편" popover open.
_detail_cache: dict[str, tuple[tuple, dict]] = {}


def _invalidate_suggestions_cache() -> None:
    global _suggestions_cache
    _suggestions_cache = None


def _valid_cached_suggestions() -> list | None:
    """The cached suggestion list if it is still valid right now, else None."""
    import time
    cached = _suggestions_cache
    if cached is None:
        return None
    key, cached_at, data = cached
    if key == _suggestions_cache_key() and (time.monotonic() - cached_at) < _SUGGESTIONS_TTL:
        return data
    return None


def _republish_after_merge(before: list | None, applied_ids: set[str]) -> None:
    """A merge was just registered: keep the cache valid by DROPPING the accepted suggestion instead of
    recomputing all of them. `before` is the list that was valid before the write (None = nothing cached).
    Falls back to a full recompute (cache cleared) whenever the result is not certain: a suggestion that only
    partly overlaps the applied ids (an unticked member leaves a new group) or shares ids with another one."""
    import time
    global _suggestions_cache
    if before is None:
        _suggestions_cache = None
        return
    kept = []
    for sg in before:
        ids = set(sg.get('book_ids') or [])
        if not (ids & applied_ids):
            kept.append(sg)
        elif ids <= applied_ids:
            continue
        else:
            _suggestions_cache = None
            return
    overlap = [sg for sg in kept if set(sg.get('book_ids') or []) & applied_ids]
    if overlap:
        _suggestions_cache = None
        return
    _suggestions_cache = (_suggestions_cache_key(), time.monotonic(), kept)


_index_refresh_thread = None
_suggestions_refresh_thread = None
_suggestions_refresh_lock = None


def _refresh_suggestions_in_background() -> bool:
    """Recompute the suggestion list in ONE background thread (single flight); False if one is already running.

    Used for stale-while-revalidate: when only index.json changed (a capture, a trash, a delete) the tab is
    answered at once with the previous list and this brings the cache up to date a few seconds later."""
    import threading
    import time
    global _suggestions_refresh_thread, _suggestions_refresh_lock
    if _suggestions_refresh_lock is None:
        _suggestions_refresh_lock = threading.Lock()
    if not _suggestions_refresh_lock.acquire(blocking=False):
        return False

    def work() -> None:
        global _suggestions_cache
        try:
            import api.series_merge as series_merge
            key = _suggestions_cache_key()                 # taken BEFORE computing: a later change re-triggers
            data = series_merge.compute_suggestions()
            _suggestions_cache = (key, time.monotonic(), data)
        except Exception as exc:
            print(f'[series] background suggestion refresh failed: {exc}')
        finally:
            _suggestions_refresh_lock.release()

    thread = threading.Thread(target=work, name='suggestions-refresh', daemon=True)
    thread.start()
    _suggestions_refresh_thread = thread
    return True


def _wait_for_suggestions_refresh() -> list | None:
    """The cached list once a background refresh that is ALREADY computing it has finished; None when nothing was
    running, it failed, it outlasted the wait, or the cache key moved on (a registry change) while it ran.

    The Merge tab is usually opened right after the server starts, while the startup warm-up is still computing. A
    request that computed its own second copy made BOTH finish after 21.1 s instead of 13.7 s for one (they share one
    CPU / the GIL; measured 2026-11-03, cold caches, 9,010 books)."""
    thread = _suggestions_refresh_thread
    if thread is not None and thread.is_alive():
        thread.join(_SUGGESTIONS_WAIT_SECONDS)
    return _valid_cached_suggestions()


def _refresh_series_index_async(file_ids, keep_suggestions: list | None = None):
    """Refresh the members' persisted series fields in index.json WITHOUT making the request wait for the
    index write (it put seconds back into the Merge click). Returns the worker thread.

    That index write bumps index.json's mtime, which is part of the suggestion cache key and would throw away
    the list `_republish_after_merge` just patched. `keep_suggestions` is that patched list: if it is still the
    cached one and nobody else touched the index since it was patched, it is re-stamped with the new key. (The
    refresh only rewrites series fields; the suggestions do not depend on them.)"""
    import threading
    global _index_refresh_thread
    index_before = _suggestions_cache_key()[1]
    ids = list(file_ids)

    def work() -> None:
        global _suggestions_cache
        untouched = keep_suggestions is not None and _suggestions_cache_key()[1] == index_before
        _refresh_series_index(ids)
        cached = _suggestions_cache
        if untouched and cached is not None and cached[2] is keep_suggestions:
            _suggestions_cache = (_suggestions_cache_key(), cached[1], keep_suggestions)

    thread = threading.Thread(target=work, name='series-index-refresh', daemon=True)
    thread.start()
    _index_refresh_thread = thread
    return thread


def _drop_cached_suggestion(before: list | None, group_key: str) -> None:
    """Ignore: remove one suggestion from the cached list (the ignored set is not part of the cache key)."""
    import time
    global _suggestions_cache
    if before is None:
        _suggestions_cache = None
        return
    _suggestions_cache = (_suggestions_cache_key(), time.monotonic(), [sg for sg in before if sg.get('group_key') != group_key])


def _suggestions_cache_key() -> tuple:
    """(registry generation, index.json mtime). Any series write bumps the
    generation (core.series_registry.series_generation); any index rebuild
    bumps the mtime -- so a stale merge-suggestions list can't outlive
    either change. The 30s TTL is now just a backstop. Closes the gap where
    the seven series-CRUD routes (create/update/delete/books_add/remove/
    reorder/registry-merge) never called _invalidate_suggestions_cache()."""
    from core.series_registry import series_generation
    try:
        idx_mtime = (LIBRARY_DIR / 'index.json').stat().st_mtime_ns
    except OSError:
        idx_mtime = 0
    return (series_generation(), idx_mtime)


def _detail_cache_key(series_id: str) -> tuple | None:
    """Version tuple for a series' detail payload, or None if it can't be
    stat'd (treated as 'do not cache')."""
    from core.series_registry import _series_path
    try:
        series_mtime = _series_path(series_id).stat().st_mtime_ns
    except (OSError, ValueError):
        return None
    try:
        index_mtime = (LIBRARY_DIR / 'index.json').stat().st_mtime_ns
    except OSError:
        index_mtime = 0
    return (series_mtime, index_mtime)


def _book_meta_from_file(file_id: str) -> dict:
    from core import book_meta_store
    data = book_meta_store.read(file_id)
    if data is None:
        return {}
    book = data.get('book')
    if isinstance(book, dict):
        merged = dict(data)
        merged.update({f'book_{k}': v for k, v in book.items()})
        return merged
    return data


def _thread_meta_for(file_id: str) -> dict:
    """A thread book is not in the library index: describe it from the thread list instead."""
    from api.library_cache import _get_thread_meta
    from core.thread_format import thread_root_published_at

    for item in _get_thread_meta(set()):
        if item['id'] == file_id:
            return {
                'title': item.get('title'), 'author': item.get('author'), 'chapterCount': item.get('tweetCount') or 1,
                'publishedAt': thread_root_published_at(file_id),   # the series order sorts by it
            }
    return {}


def _book_for_source(file_id: str, lookup: dict[str, dict]) -> dict:
    cached = lookup.get(file_id)
    if cached:
        return cached
    meta = _thread_meta_for(file_id) if file_id.startswith('threads:') else _book_meta_from_file(file_id)
    if meta:
        lookup[file_id] = meta
    return meta


def _clean_text(value) -> str:
    return str(value or '').strip()


def _is_internal_series_title(value: str, series_id: str) -> bool:
    return is_internal_series_title(value, series_id)


def _short_series_id(series_id: str) -> str:
    parts = [p for p in str(series_id or '').split(':') if p]
    return parts[-1] if parts else str(series_id or '')


_CONSOLIDATE_PLATFORM_LABELS = {
    'postype': 'Postype',
    'joara': 'Joara',
    'dcinside': 'DCInside',
}


def _consolidate_reason(sid: str, match_kind: str) -> str:
    """Short reason shown in the Admin merge panel for why a group
    was suggested.

    match_kind distinguishes *how* the group was formed (see
    core.merge_suggestions.build_consolidate_suggestions()) — every group
    reaching this function always carries a real platform series_id
    ('series_id' or 'anthology' match_kind; build_consolidate_suggestions()
    filters out entries with no series_id before grouping at all), so the
    generic 'Same {platform} series' text is accurate here.
    """
    if match_kind == 'anthology':
        return 'Anthology title match'
    platform = sid.split(':')[0] if ':' in sid else ''
    label = _CONSOLIDATE_PLATFORM_LABELS.get(platform, platform or 'platform')
    return f'Same {label} series'


def _source_number(file_id: str) -> str:
    match = re.match(r'^[A-Za-z]+_(\d+)(?:_|$)', str(file_id or '').strip())
    return match.group(1) if match else ''


def _source_label(file_id: str, platform: str = '') -> str:
    number = _source_number(file_id)
    label = _clean_text(platform).capitalize() or 'Source'
    return f'{label} {number}' if number else _clean_text(file_id)


def _is_internal_book_title(value: str, file_id: str) -> bool:
    text = _clean_text(value)
    if not text:
        return True
    if text == file_id:
        return True
    if re.fullmatch(r'[A-Za-z]+_\d+_[0-9a-f]{6,}', text):
        return True
    return False


def _first_text(*values) -> str:
    for value in values:
        text = _clean_text(value)
        if text:
            return text
    return ''


def _display_info_for_series(series_id: str, entry: dict, sources: list[dict], book_lookup: dict[str, dict]) -> dict:
    source_books = []
    for source in sources[:5]:
        file_id = _clean_text(source.get('file_id'))
        if file_id:
            source_books.append(_book_for_source(file_id, book_lookup))

    raw_title = _clean_text(entry.get('title'))
    raw_author = _clean_text(entry.get('author'))

    title_candidates = [raw_title]
    author_candidates = [raw_author]
    for book in source_books:
        title_candidates.extend([
            book.get('series_title'),
            book.get('series_name'),
            book.get('book_series_title'),
            book.get('book_series_name'),
            book.get('title'),
            book.get('book_title'),
        ])
        author_candidates.extend([
            book.get('author'),
            book.get('book_author'),
        ])

    display_title = ''
    for candidate in title_candidates:
        text = _clean_text(candidate)
        if text and not _is_internal_series_title(text, series_id):
            display_title = text
            break
    if not display_title:
        display_title = raw_title or series_id

    return {
        'display_title': display_title,
        'display_author': _first_text(*author_candidates),
        'short_id': _short_series_id(series_id),
    }


@bp.route('/api/merge-policy', methods=['GET'])
def get_merge_policy():
    policy = request.args.get('policy', 'no_merge')
    items = query_merge_policy(policy)
    return jsonify({'items': items, 'total': len(items)})


@bp.route('/api/merge-policy/<path:book_id>', methods=['POST', 'DELETE'])
def set_merge_policy_route(book_id):
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    if request.method == 'DELETE':
        apply_merge_policy(book_id, policy='', reason='', set_by='user')
        return jsonify({'ok': True, 'book_id': book_id, 'policy': ''})
    data = request.get_json(silent=True) or {}
    policy = data.get('policy', 'no_merge')
    reason = data.get('reason', '')
    apply_merge_policy(book_id, policy=policy, reason=reason, set_by='user')
    return jsonify({'ok': True, 'book_id': book_id, 'policy': policy})


def series_list_payload() -> list[dict]:
    """Every real series as the Series list shows it. Shared by the route and by core.series_snapshot (the phone's copy)."""
    from core.series_registry import all_series, _get_sources, MIN_SERIES_SOURCES
    from core.file_state import filter_browsable_sources
    data = all_series()
    book_lookup = _shared_book_lookup(LIBRARY_DIR)
    result: list[dict] = []
    for sid, entry in data.items():
        if sid in _HIDDEN_SERIES_IDS:
            continue
        # Same browsable-source filter series_detail() uses, so list and
        # detail agree on the count -- an entry with 2 registered sources
        # but 1 already absorbed elsewhere is really a 1-source entry.
        sources = filter_browsable_sources(_get_sources(entry))
        # A group with fewer than MIN_SERIES_SOURCES browsable members is
        # not a series (single-user app -- no separate "management view"
        # that wants to see stubs; the reader-side badge / mobile reader
        # already hide these via the same constant). 2026-09-06 user ask.
        if len(sources) < MIN_SERIES_SOURCES:
            continue
        display = _display_info_for_series(sid, entry, sources, book_lookup)
        result.append({
            'id':         sid,
            'title':      entry.get('title', ''),
            'author':     entry.get('author', ''),
            'platform':   entry.get('platform', ''),
            'count':      len(sources),
            'updated_at': entry.get('updated_at', ''),
            **display,
        })
    result.sort(key=lambda item: (item.get('display_title') or item.get('title') or item.get('id') or '').lower())
    return result


@bp.route('/api/series/list', methods=['GET'])
def series_list():
    try:
        return jsonify(series_list_payload())
    except Exception as e:
        return jsonify({'error': str(e)}), 500


def series_detail_payload(series_id: str) -> dict | None:
    """One series as the Series screen shows it, or None when it is unknown / hidden. Shared by the route and by
    core.series_snapshot; a real failure raises.

    The user's own pictures (cover, author profile picture) are laid over the cached body here, outside the cache, so
    setting or removing one needs no cache invalidation."""
    from api.custom_images import with_custom_images
    base = _series_detail_base(series_id)
    return None if base is None else with_custom_images(series_id, base)


def _series_detail_base(series_id: str) -> dict | None:
    if series_id in _HIDDEN_SERIES_IDS:
        return None
    cache_key = _detail_cache_key(series_id)
    if cache_key is not None:
        hit = _detail_cache.get(series_id)
        if hit and hit[0] == cache_key:
            return hit[1]
    from api.custom_images import first_member_image_fields
    from core.series_registry import get_series, _get_sources
    from core.file_state import filter_browsable_sources
    entry = get_series(series_id)
    if not entry:
        return None
    book_meta = _shared_book_lookup(LIBRARY_DIR)
    books = []
    # Filtered through core.file_state first (2026-08-28) -- the shared
    # check, in addition to the per-source `meta` lookup below (kept
    # as-is: a file removed via core.trash_ops has no file_state record
    # at all and still needs that check to be excluded).
    sources = filter_browsable_sources(_get_sources(entry))
    display = _display_info_for_series(series_id, entry, sources, book_meta)
    series_display_title = display.get('display_title') or entry.get('title') or series_id
    first_live: tuple[str, dict] | None = None      # its author / cover stand in for the series' own
    for idx, src in enumerate(sources):
        fid  = src['file_id']
        meta = _book_for_source(fid, book_meta)
        if meta and first_live is None:
            first_live = (fid, meta)
        if not meta:
            # Stale source: registered in this series but no longer a
            # real library entry (e.g. absorbed into another member's
            # own consolidated.flag physical merge -- moved to dirty/,
            # never removed from this registry entry's sources list).
            # Real case (2026-08-27): a 12-source entry where 11 of 12
            # were already merged into the 12th's own canonical --
            # without this skip, each surfaced as a phantom "N화"
            # placeholder row with 0 views/chapters in the Library
            # Series-card expandable panel.
            continue
        book_title = _first_text(
            meta.get('title'),
            meta.get('book_title'),
            meta.get('subtitle'),
            meta.get('book_subtitle'),
        )
        if _is_internal_book_title(book_title, fid):
            book_title = f'{series_display_title} {idx + 1}'
        source_platform = src.get('platform', '') or entry.get('platform', '')
        books.append({
            'file_id':      fid,
            'title':        book_title,
            'source_label': _source_label(fid, source_platform),
            'source_number': _source_number(fid),
            'author':       _first_text(meta.get('author'), meta.get('book_author')),
            'published_at': src.get('published_at') or meta.get('publishedAt') or '',
            'platform':     source_platform,
            # Per-episode display fields for the Library Series-card
            # expandable panel (2026-08-27 ask) -- both already sit on
            # `meta` (the raw library/index.json row via
            # _book_lookup_from_index), no extra lookup needed.
            'views':        int(meta.get('views') or 0),
            'chapterCount': int(meta.get('chapterCount') or 0),
            # Series editor rows: the subtitle tells same-titled episodes apart.
            'subtitle':     str(meta.get('subtitle') or ''),
            'charCount':    int(meta.get('charCount') or 0),
        })
    # The series' own order mode (core.series_order), not registry insertion order.
    from core.series_order import ORDER_MODES, normalize_order_mode, order_series_members
    order_mode = normalize_order_mode(entry.get('order_mode'))
    # Both automatic orders, as file_id lists: the phone's copy of this series can re-sort while the PC is off (see
    # core.series_snapshot) and gets exactly what the server's own "Sort" would produce.
    orders = {mode: [b['file_id'] for b in order_series_members(books, mode)] for mode in ORDER_MODES}
    if not entry.get('manual_order'):
        books = order_series_members(books, order_mode)
    payload = {
        'id': series_id, 'title': entry.get('title', ''),
        'author': entry.get('author', ''), 'platform': entry.get('platform', ''),
        **display,
        'manual_order': bool(entry.get('manual_order')),
        'order_mode': order_mode,
        'orders': orders,
        'books': books,
        **first_member_image_fields(first_live),
    }
    if cache_key is not None:
        _detail_cache[series_id] = (cache_key, payload)
    return payload


@bp.route('/api/series/detail', methods=['GET'])
def series_detail():
    series_id = request.args.get('id', '').strip()
    if not series_id:
        return jsonify({'error': 'id required'}), 400
    try:
        payload = series_detail_payload(series_id)
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    if payload is None:
        return jsonify({'error': 'not found'}), 404
    return jsonify(payload)


def _member_ids(series_id: str) -> list[str]:
    """Every file_id registered under a series (live or stale), or [] if unknown."""
    from core.series_registry import get_series, _get_sources
    entry = get_series(series_id)
    return [s['file_id'] for s in _get_sources(entry)] if entry else []


# Seconds before retry 1, 2, 3 of a refresh that timed out on index.json.lock. The lock is held for ~2 s per index write
# by app.py, the extension's native host and sync-watch's own sync, so a busy minute can outlast one 10 s wait.
_REFRESH_RETRY_DELAYS = (3.0, 15.0, 60.0)


def _refresh_series_index(file_ids, _attempt: int = 0) -> None:
    """Recompute the persisted seriesId/seriesCount/seriesOrder of these index rows.

    They are only rewritten on an index write that touches the entry, so a series
    edit (reorder, add, remove, merge, delete, rename) left the reader and the
    phone on the old order/count until an unrelated rebuild. Callers pass the
    members as they were BEFORE a destructive edit (an entry that just left the
    series must lose its fields too). A failure is printed, never raised: the
    edit itself already succeeded. A lock timeout is retried on a daemon timer (the caller does not wait);
    if every retry fails, or the process ends first, core.library_index.heal_stale_series_rows() repairs the rows
    on the next app start / sync-watch pass (2026-10-21: a dropped refresh left 225 of 317 chapters without a series)."""
    ids = sorted({str(i) for i in file_ids if i})
    if not ids:
        return
    try:
        from core.index_ops import refresh_series_rows
        refresh_series_rows(ids)
    except TimeoutError as exc:
        if _attempt >= len(_REFRESH_RETRY_DELAYS):
            print(f'[series] index refresh gave up for {len(ids)} entries after {_attempt} retries: {exc}')
            return
        delay = _REFRESH_RETRY_DELAYS[_attempt]
        print(f'[series] index refresh for {len(ids)} entries hit the index lock ({exc}); retry {_attempt + 1}/{len(_REFRESH_RETRY_DELAYS)} in {delay:.0f}s')
        timer = threading.Timer(delay, _refresh_series_index, args=(ids, _attempt + 1))
        timer.daemon = True
        timer.start()
    except Exception as exc:
        print(f'[series] index refresh failed for {len(ids)} entries: {exc}')


# add / remove / reorder / rename answer as soon as the registry file is written; the index rows follow in the background.
# One worker drains a pending set, so a burst (the UI removes or adds N files with N requests) costs at most two
# index writes instead of N x ~2 s. The series screen itself reads the registry, so it is current at once; the
# Library list catches up a moment later. Delete stays synchronous (the Library must not show a deleted series on return);
# rename moved to the background on 2026-10-21 (user: editing was too slow -- a 223-member series took 2-4 s to answer).
# The drain logic is core.coalesced_worker.CoalescedWorker (shared with the book-meta save in api/books.py). The step is
# looked up by name at run time so a test (or a hot patch) that replaces _refresh_series_index is honoured.
from core.coalesced_worker import CoalescedWorker

_series_refresh_worker = CoalescedWorker(lambda ids: _refresh_series_index(ids), 'series-refresh')


def _queue_series_refresh(file_ids) -> None:
    _series_refresh_worker.add(file_ids)


@bp.route('/api/series/create', methods=['POST'])
def series_create():
    guard = _require_admin_for_remote_mutation()
    if guard: return guard
    data      = request.get_json(silent=True) or {}
    series_id = (data.get('id') or '').strip()
    title     = (data.get('title') or '').strip()
    author    = (data.get('author') or '').strip()
    platform  = (data.get('platform') or (series_id.split(':')[0] if ':' in series_id else '')).strip()
    if not series_id or not title:
        return jsonify({'error': 'id and title are required'}), 400
    try:
        from core.series_registry import _load_series, _save_series
        if _load_series(series_id):
            return jsonify({'error': 'That series ID already exists'}), 409
        _save_series(series_id, {'id': series_id, 'title': title, 'author': author, 'platform': platform, 'sources': []})
        return jsonify({'ok': True, 'id': series_id})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


def _known_library_ids(wanted=()) -> set[str]:
    from core.library_index import load_library_index
    known = {str(i.get('file_id') or i.get('id') or '') for i in load_library_index()} - {''}
    if any(str(i).startswith('threads:') for i in wanted):       # thread books live outside the library index
        from core.thread_book import list_thread_book_ids
        known |= {book_id for book_id, _ in list_thread_book_ids()}
    return known


@bp.route('/api/series/group', methods=['POST'])
def series_group():
    """Put several library books into one series in a single call (new series by
    `title`, or an existing one by `series_id`). The Library "Group as series" /
    drag-into-folder action; one request so a queued web write cannot half-apply."""
    guard = _require_admin_for_remote_mutation()
    if guard: return guard
    data = request.get_json(silent=True) or {}
    file_ids = data.get('file_ids')
    if not isinstance(file_ids, list):
        return jsonify({'error': 'file_ids must be a list'}), 400
    try:
        from core.series_group import group_into_series
        result = group_into_series(
            file_ids, title=data.get('title') or '', author=data.get('author') or '',
            series_id=data.get('series_id') or '', known_ids=_known_library_ids(file_ids),
        )
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except LookupError as e:
        return jsonify({'error': str(e)}), 404
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    _refresh_series_index(result.pop('refresh_ids'))
    return jsonify({'ok': True, **result})


@bp.route('/api/series/update', methods=['POST'])
def series_update():
    guard = _require_admin_for_remote_mutation()
    if guard: return guard
    data      = request.get_json(silent=True) or {}
    series_id = (data.get('id') or '').strip()
    if not series_id:
        return jsonify({'error': 'id required'}), 400
    try:
        from core.series_registry import _load_series, _save_series, _get_lock
        with _get_lock(series_id):
            entry = _load_series(series_id)
            if not entry:
                return jsonify({'error': 'not found'}), 404
            if data.get('title'):
                entry['title'] = data['title'].strip()
            if 'author' in data:
                entry['author'] = str(data['author']).strip()
            _save_series(series_id, entry)
        _queue_series_refresh(_member_ids(series_id))      # the Library rows catch up in the background (2-4 s on a big series)
        return jsonify({'ok': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bp.route('/api/series/delete', methods=['POST'])
def series_delete_route():
    guard = _require_admin_for_remote_mutation()
    if guard: return guard
    data      = request.get_json(silent=True) or {}
    series_id = (data.get('id') or '').strip()
    if not series_id:
        return jsonify({'error': 'id required'}), 400
    try:
        from core.series_registry import delete_series
        members = _member_ids(series_id)          # before the series is gone
        delete_series(series_id)  # unlinks + bumps the registry generation
        _refresh_series_index(members)
        return jsonify({'ok': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bp.route('/api/series/books/add', methods=['POST'])
def series_books_add():
    """Add one entry (`file_id`) or several at once (`file_ids`) to a series; one index refresh for the batch."""
    guard = _require_admin_for_remote_mutation()
    if guard: return guard
    data         = request.get_json(silent=True) or {}
    series_id    = (data.get('series_id') or '').strip()
    published_at = (data.get('published_at') or '').strip()
    raw_ids = data.get('file_ids')
    if not isinstance(raw_ids, list):
        raw_ids = [data.get('file_id')]
    file_ids = list(dict.fromkeys(str(f).strip() for f in raw_ids if f and str(f).strip()))
    if not series_id or not file_ids:
        return jsonify({'error': 'series_id and file_id (or file_ids) are required'}), 400
    try:
        from core.series_registry import register_entries, register_entry, get_series, platform_from_file_id
        entry = get_series(series_id)
        if not entry:
            return jsonify({'error': 'series not found'}), 404
        series_platform = series_id.split(':')[0] if ':' in series_id else 'unknown'
        # One file, one series: a file in ANOTHER real series is refused (nothing written); stubs let go.
        from core.series_membership import SeriesConflictError, claim_free_files
        try:
            freed = claim_free_files(series_id, file_ids)
        except SeriesConflictError as conflict:
            return jsonify({
                'error': 'Some files already belong to another series',
                'conflicts': [
                    {'file_id': fid, 'series_id': sid, 'series_title': str((get_series(sid) or {}).get('title') or '')}
                    for fid, sid in conflict.conflicts.items()
                ],
            }), 409
        if freed:
            _queue_series_refresh(freed)          # the stubs' remaining rows lose / keep their series fields
        if len(file_ids) == 1:
            register_entry(
                series_id=series_id, title=entry.get('title', ''), author=entry.get('author', ''),
                platform=series_platform, file_id=file_ids[0], published_at=published_at,
                source_platform=data.get('platform') or platform_from_file_id(file_ids[0]),
            )
        else:
            # one read + one write of the series file for the whole batch
            register_entries(
                series_id=series_id, title=entry.get('title', ''), author=entry.get('author', ''),
                platform=series_platform, file_ids=file_ids,
                published_at={fid: published_at for fid in file_ids} if published_at else None,
                source_platform=data.get('platform') or '',
            )
        _queue_series_refresh(_member_ids(series_id))
        return jsonify({'ok': True, 'added': len(file_ids)})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bp.route('/api/series/books/remove', methods=['POST'])
def series_books_remove():
    guard = _require_admin_for_remote_mutation()
    if guard: return guard
    data      = request.get_json(silent=True) or {}
    series_id = (data.get('series_id') or '').strip()
    file_id   = (data.get('file_id') or '').strip()
    if not series_id or not file_id:
        return jsonify({'error': 'series_id and file_id are required'}), 400
    try:
        from core.series_registry import prune_if_empty, remove_entry
        members = _member_ids(series_id)          # the removed entry must lose its series fields too
        remove_entry(series_id=series_id, file_id=file_id)
        prune_if_empty(series_id)
        _queue_series_refresh(members)
        return jsonify({'ok': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bp.route('/api/series/books/reorder', methods=['POST'])
def series_books_reorder():
    guard = _require_admin_for_remote_mutation()
    if guard: return guard
    data             = request.get_json(silent=True) or {}
    series_id        = (data.get('series_id') or '').strip()
    ordered_file_ids = data.get('ordered_file_ids') or []
    auto             = bool(data.get('auto'))
    mode             = data.get('mode')
    if not series_id:
        return jsonify({'error': 'series_id required'}), 400
    from core.series_order import ORDER_MODES, normalize_order_mode
    if auto and mode is not None and mode not in ORDER_MODES:
        return jsonify({'error': f'mode must be one of {list(ORDER_MODES)}'}), 400
    try:
        from core.series_registry import _load_series, _save_series, _get_lock, _get_sources
        with _get_lock(series_id):
            entry = _load_series(series_id)
            if not entry:
                return jsonify({'error': 'not found'}), 404
            sources = _get_sources(entry)
            if auto:
                # Sort in the chosen mode (default: the series' stored one): the same rule the detail view and the
                # reader use (core.series_order); the manual flag is cleared so it stays automatic.
                mode = normalize_order_mode(mode or entry.get('order_mode'))
                from core.series_order import order_series_members
                book_meta = _book_lookup_from_index(LIBRARY_DIR)
                metas = {src['file_id']: _book_for_source(src['file_id'], book_meta) for src in sources}   # threads are not in the index
                members = [
                    {'file_id': src['file_id'],
                     'published_at': src.get('published_at') or metas[src['file_id']].get('publishedAt') or '',
                     'title': str(metas[src['file_id']].get('title') or ''),
                     'subtitle': str(metas[src['file_id']].get('subtitle') or '')}
                    for src in sources
                ]
                ordered_file_ids = [m['file_id'] for m in order_series_members(members, mode)]
                entry['order_mode'] = mode
            src_map = {s['file_id']: s for s in sources}
            new_sources = [src_map[fid] for fid in ordered_file_ids if fid in src_map]
            for fid, src in src_map.items():
                if fid not in ordered_file_ids:
                    new_sources.append(src)
            entry['sources'] = new_sources
            # A human chose this order: it now outranks the automatic story order
            # (core.series_order) everywhere the order is read. "auto" hands it back.
            entry['manual_order'] = not auto
            _save_series(series_id, entry)
        _queue_series_refresh(_member_ids(series_id))
        return jsonify({'ok': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bp.route('/api/series/merge', methods=['POST'])
def series_registry_merge():
    """Merge two series-registry entries (core/series_registry.py — small,
    user-managed JSON: fandom/pairing/book list). Like every Merge-tab action this only
    edits registry records; library/raw files are never joined or moved."""
    guard = _require_admin_for_remote_mutation()
    if guard: return guard
    data    = request.get_json(silent=True) or {}
    from_id = (data.get('from_id') or '').strip()
    into_id = (data.get('into_id') or '').strip()
    if not from_id or not into_id or from_id == into_id:
        return jsonify({'error': 'from_id and into_id are required and must differ'}), 400
    try:
        from core.series_registry import _load_series, _save_series, _get_lock, _get_sources, _sort_sources, _series_path
        members = _member_ids(from_id) + _member_ids(into_id)
        for lock_id in sorted([from_id, into_id]):
            _get_lock(lock_id).acquire()
        try:
            src  = _load_series(from_id)
            dest = _load_series(into_id)
            if not src:
                return jsonify({'error': f'{from_id} not found'}), 404
            if not dest:
                return jsonify({'error': f'{into_id} not found'}), 404
            dest_ids = {s['file_id'] for s in _get_sources(dest)}
            for item in _get_sources(src):
                if item['file_id'] not in dest_ids:
                    dest.setdefault('sources', []).append(item)
            dest['sources'] = _sort_sources(dest['sources'])
            _save_series(into_id, dest)
            _series_path(from_id).unlink(missing_ok=True)
        finally:
            for lock_id in sorted([from_id, into_id]):
                _get_lock(lock_id).release()
        _refresh_series_index(members)
        return jsonify({'ok': True, 'merged_into': into_id})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ── 병합 제안 ────────────────────────────────────────────────────────────────
# The four merge-suggestion routes (GET suggestions, POST consolidate-group,
# POST registry-reset, POST suggestions/ignore) moved to api/series_merge.py
# 2026-09-12 (size gate, step 2 of 2). They register onto THIS module's `bp`
# (imported there, not a second Blueprint), so app.py and every test that
# does `app.register_blueprint(series_api.bp)` need no changes. See that
# file's own docstring for how it reaches the cache/helpers kept here
# (_suggestions_cache*, _consolidate_reason, _reset_registry_and_invalidate,
# _require_admin_for_remote_mutation) without breaking existing monkeypatches.


def _reset_registry_and_invalidate() -> dict:
    """Delete all series registry files and invalidate the caches that
    depend on them. Shared by api/series_merge.py's registry-reset route
    and api/run.py's split-all-rebuild job — do not reimplement this inline
    elsewhere (see DEVLOG bloat/dead-code audit: this used to be duplicated)."""
    from api.shared import _invalidate_library_cache
    from core.library_index import invalidate_index_cache
    from core.series_registry import reset_registry
    deleted, errors = reset_registry()
    invalidate_index_cache()
    _invalidate_library_cache()
    _invalidate_suggestions_cache()
    result: dict = {'ok': True, 'deleted': deleted}
    if errors:
        result['errors'] = errors
    return result


# Import at the bottom, after bp + every helper series_merge.py reaches via
# `series_mod.<name>` are defined -- registers its 4 routes onto `bp` above.
from api import series_merge  # noqa: E402,F401
