"""Trash and permanent delete operations for books and chapters.

Routing only — file-level chapter manipulation lives in core/chapter_delete.py.
"""
import time
from pathlib import Path
from datetime import datetime, timedelta

from flask import Blueprint, jsonify

from api.shared import RAW_DIR, LIBRARY_DIR, TRASH_DIR
from api.auth import _require_admin_for_remote_mutation
from core import book_text, entity_data
from core.fs_remove import remove_file, remove_tree
from core.chapter_delete import (
    splice_chapter, patch_metadata_chapter_count,
    remove_chapter_from_raw, purge_book_from_indexes,
)
from core.thread_tweet_delete import delete_tweet as _delete_tweet
from core.blocked_urls import add_blocked_urls, remove_blocked_urls, remove_blocked_from_link_files

bp = Blueprint('trash', __name__)

TRASH_RETENTION_DAYS = 30


def _source_urls_from_library(lib_path: Path) -> list[str]:
    from core import book_meta_store
    urls: list[str] = []
    meta = book_meta_store.read(lib_path.name)
    if meta is None:
        return urls
    source = meta.get('source')
    if isinstance(source, dict):
        urls.append(str(source.get('url') or '').strip())
    elif isinstance(source, str):
        urls.append(source.strip())
    for key in ('source_url', 'sourceUrl', 'url'):
        urls.append(str(meta.get(key) or '').strip())
    chapters = meta.get('chapters')
    if isinstance(chapters, list):
        for ch in chapters:
            if isinstance(ch, dict):
                urls.append(str(ch.get('source_url') or ch.get('url') or '').strip())
    return [u for u in dict.fromkeys(urls) if u.startswith(('http://', 'https://'))]


def _source_urls_from_raw(raw_path: Path) -> list[str]:
    """Extract only the raw file's own `source:` field -- NOT every URL
    mentioned anywhere in the frontmatter. This used to regex-scan every
    line of the first 4KB for any https?://\\S+ match, which also caught
    author_avatar/cover-image CDN links, profile pages, and other posts
    referenced in metadata -- all of which then got permanently blocked
    from ever being crawled by _block_source_urls() below, not just the
    book actually being trashed/deleted. See devlogs/DEVLOG-2026-08.md."""
    urls: list[str] = []
    try:
        head = raw_path.read_text(encoding='utf-8', errors='ignore')[:4096]
    except Exception:
        return urls
    for line in head.splitlines():
        stripped = line.strip().strip('"')
        if stripped.startswith('source:'):
            value = stripped.split(':', 1)[1].strip().strip('"')
            if value.startswith(('http://', 'https://')):
                urls.append(value)
    return [u for u in dict.fromkeys(urls) if u.startswith(('http://', 'https://'))]


def _unlist_source_urls(urls: list[str]) -> dict:
    """Remove pending links.txt-style URLs so a same-run batch job doesn't
    immediately re-queue a URL just trashed -- does NOT add to the
    persistent blocklist. Use for soft-trash (recoverable, 30-day
    retention); see _block_source_urls() below for the irreversible case."""
    removed = remove_blocked_from_link_files(urls)
    return {'links_removed': removed}


def _block_source_urls(urls: list[str]) -> dict:
    """Permanently prevent a URL from being recrawled, even deliberately --
    reserved for irreversible delete. Soft-trash must use
    _unlist_source_urls() instead: a book sent to the 30-day recoverable
    trash is not "gone forever", so silently blocking a deliberate re-crawl
    of the same URL (with no UI to ever undo it) broke the "delete a bad
    crawl, then re-crawl it" workflow. See devlogs/DEVLOG-2026-08.md
    [Bug, 사용자 제보]."""
    added = add_blocked_urls(urls)
    removed = remove_blocked_from_link_files(urls)
    return {'blocked_urls': len(urls), 'blocked_added': added, 'links_removed': removed}


def _trash_ops_module():
    import core.trash_ops as trash_ops
    import core.library_index as library_index
    import core.library_store as library_store
    trash_ops.RAW_DIR = RAW_DIR
    trash_ops.LIBRARY_DIR = LIBRARY_DIR
    trash_ops.TRASH_DIR = TRASH_DIR
    library_index.LIBRARY_DIR = LIBRARY_DIR
    library_index.INDEX_PATH = LIBRARY_DIR / "index.json"
    library_store.LIBRARY_DIR = LIBRARY_DIR
    return trash_ops


def _remove_tree(path: Path) -> None:
    """Remove a directory tree and surface filesystem failures to the caller."""
    remove_tree(path)


def _remove_file(path: Path) -> None:
    """Remove a file and surface filesystem failures to the caller."""
    remove_file(path)



def _purge_old_trash() -> int:
    """30일 이상 된 trash 항목을 완전 삭제. 삭제된 항목 수 반환."""
    cutoff = datetime.now() - timedelta(days=TRASH_RETENTION_DAYS)
    removed = 0
    if not TRASH_DIR.exists():
        return 0
    for day_dir in TRASH_DIR.iterdir():
        if not day_dir.is_dir():
            continue
        try:
            day_dt = datetime.strptime(day_dir.name, "%Y-%m-%d")
        except ValueError:
            continue
        if day_dt < cutoff:
            _remove_tree(day_dir)
            removed += 1
    return removed



# The primary file operation already succeeded on disk when this is called —
# a follow-up index/registry/cache sync failing here must not fail the
# request, but swallowing it silently means a deleted/trashed/edited book
# can keep showing stale data with zero trace of why. See DEVLOG workflow
# audit finding #6. Single source lives in core.logs (also used by
# core/chapter_delete.py and api/books.py) — kept under this name here
# since existing call sites/tests already reference it.
from core.logs import log_sync_failure as _log_index_sync_failure


def _trash_thread(book_id: str):
    """threads: id branch of trash_book() -- see core.trash_ops.trash_thread_group().
    Threads have no library/<id>/ directory (virtual book), so the regular
    LIBRARY_DIR-based validation above doesn't apply."""
    from mobile_reader import parse_thread_book_id, find_thread_group

    parsed = parse_thread_book_id(book_id)
    group = find_thread_group(*parsed) if parsed else None
    if group is None:
        return jsonify({'error': 'book not found'}), 404

    source_urls: list[str] = []
    for tp in group.paths:
        source_urls.extend(_source_urls_from_raw(tp))

    try:
        result = _trash_ops_module().trash_thread_group(book_id)
    except Exception as exc:
        return jsonify({'error': f'move failed: {exc}'}), 500

    if not result.ok:
        status = 400 if result.message == 'invalid book_id' else 404
        return jsonify({'error': result.message}), status

    try:
        from api.shared import _invalidate_library_cache
        _invalidate_library_cache()
    except Exception as exc:
        _log_index_sync_failure(book_id, 'library cache invalidate', exc)

    payload = {'ok': True, 'trashed': book_id, 'annotations': result.annotations}
    if result.warnings:
        payload['warnings'] = result.warnings
    payload.update(_unlist_source_urls(source_urls))
    return jsonify(payload)


def _purge_ghost_book(book_id: str):
    """The library folder is already gone. If index.json still lists the book (an earlier trash/delete failed to
    remove its row, e.g. WinError 32 on index.json.tmp), remove that ghost row plus its db/search rows now and
    answer ok: with a plain 404 the row stayed forever and the book kept reappearing (Dupes pairs that came back
    after every "Keep this one", 2026-10-14). 404 only when nothing at all was listed."""
    try:
        from core.library_index import remove_index_item
        listed = remove_index_item(book_id)
    except Exception as exc:
        _log_index_sync_failure(book_id, 'index.json remove_index_item (ghost row)', exc)
        return jsonify({'error': f'index cleanup failed: {exc}'}), 500
    if not listed:
        return jsonify({'error': 'book not found'}), 404
    from core.chapter_delete import purge_book_from_indexes
    purge_book_from_indexes(book_id)
    gone = _trash_ops_module().annotations_step('drop', book_id, [])
    try:
        from api.shared import _invalidate_library_cache
        _invalidate_library_cache()
    except Exception as exc:
        _log_index_sync_failure(book_id, 'library cache invalidate', exc)
    return jsonify({'ok': True, 'trashed': book_id, 'already_gone': True, 'annotations': gone})


def _trash_failed(exc: Exception, lib_path: Path, label: str, **extra: str):
    """The answer when moving a whole book to the trash raised. A failed raw/ move says how far it got."""
    message = str(exc)
    if isinstance(exc, RuntimeError) and message.startswith('raw move failed'):
        payload: dict = {'error': message, 'stage': 'raw_move', 'partial': not lib_path.exists()}
        if 'rollback failed:' in message:
            payload['rollback_error'] = message.split('rollback failed:', 1)[1].strip()
        return jsonify(payload), 500
    return jsonify({'error': f'{label}: {exc}', **extra}), 500


def _splice_requested_chapter(book_id: str, chapter_idx: int):
    """(error response, None) or (None, (lib_path, out_path, removed_title, remaining, new_book)) for removing one chapter."""
    lib_path = (LIBRARY_DIR / book_id).resolve()
    if not lib_path.is_relative_to(LIBRARY_DIR.resolve()) or not lib_path.is_dir():
        return (jsonify({'error': 'book not found'}), 404), None
    out_path = lib_path / 'output.txt'
    if not book_text.exists(out_path):
        return (jsonify({'error': 'output.txt not found'}), 404), None
    removed_title, remaining, new_book = splice_chapter(out_path, chapter_idx)
    if new_book is None:
        if remaining == 0:
            return (jsonify({'error': 'output.txt has no parseable chapters'}), 400), None
        return (jsonify({'error': f'chapter index out of range (0–{remaining - 1})'}), 400), None
    return None, (lib_path, out_path, removed_title, remaining, new_book)


@bp.route('/api/books/<path:book_id>/trash', methods=['POST'])
def trash_book(book_id):
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    book_id = book_id.strip().rstrip('/')
    if not book_id or '..' in book_id:
        return jsonify({'error': 'invalid book_id'}), 400

    if book_id.startswith('threads:'):
        return _trash_thread(book_id)

    lib_path = (LIBRARY_DIR / book_id).resolve()
    if not lib_path.is_relative_to(LIBRARY_DIR.resolve()):
        return jsonify({'error': 'invalid book_id'}), 400
    if not lib_path.exists():
        return _purge_ghost_book(book_id)

    source_urls = _source_urls_from_library(lib_path)
    for ext in ('.txt', '.thread.txt'):
        candidate = RAW_DIR / f"{book_id}{ext}"
        if candidate.exists():
            source_urls.extend(_source_urls_from_raw(candidate))
            break

    try:
        result = _trash_ops_module().trash_book(book_id)
    except Exception as exc:
        return _trash_failed(exc, lib_path, 'move failed')

    if not result.ok:
        status = 400 if result.message == 'invalid book_id' else 404
        error = 'book not found' if result.message.startswith('not found:') else result.message
        return jsonify({'error': error}), status

    try:
        from core.library_index import remove_index_item
        remove_index_item(book_id)
    except Exception as exc:
        _log_index_sync_failure(book_id, 'index.json remove_index_item', exc)
    try:
        from api.shared import _invalidate_library_cache
        _invalidate_library_cache()
    except Exception as exc:
        _log_index_sync_failure(book_id, 'library cache invalidate', exc)

    payload = {'ok': True, 'trashed': book_id, 'annotations': result.annotations}
    if result.warnings:
        payload['warnings'] = result.warnings
    payload.update(_unlist_source_urls(source_urls))
    return jsonify(payload)


@bp.route('/api/books/<path:book_id>/delete', methods=['DELETE', 'POST'])
def delete_book(book_id):
    """Permanently delete a book — see core.trash_ops.permanently_delete_book()
    for the actual file removal (irreversible; unlike /trash above, which
    moves to trash/ and can be restored)."""
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    book_id = book_id.strip().rstrip('/')
    if not book_id or '..' in book_id:
        return jsonify({'error': 'invalid book_id'}), 400

    # Gather source URLs (for blocklist bookkeeping) before the files are gone.
    source_urls: list[str] = []
    lib_path = (LIBRARY_DIR / book_id).resolve()
    if lib_path.is_relative_to(LIBRARY_DIR.resolve()) and lib_path.exists():
        source_urls.extend(_source_urls_from_library(lib_path))
    raw_file = RAW_DIR / f"{book_id}.txt"
    if raw_file.exists():
        source_urls.extend(_source_urls_from_raw(raw_file))

    result = _trash_ops_module().permanently_delete_book(book_id)

    if not result.ok:
        if result.message == 'invalid book_id':
            return jsonify({'error': result.message}), 400
        if result.message == 'book not found':
            return _purge_ghost_book(book_id)
        payload = {'error': result.message, 'stage': result.stage, 'partial': result.partial}
        return jsonify(payload), 500

    payload = {'ok': True, 'deleted': book_id, 'annotations': result.annotations}
    payload.update(_block_source_urls(source_urls))
    return jsonify(payload)


@bp.route('/api/books/<path:book_id>/chapters/<int:chapter_idx>/delete', methods=['DELETE', 'POST'])
def delete_chapter(book_id, chapter_idx):
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard

    book_id = book_id.strip().rstrip('/')
    if not book_id or '..' in book_id:
        return jsonify({'error': 'invalid book_id'}), 400
    if book_id.startswith('threads:'):
        # A thread book is always exactly one chapter (see DEVLOG per-thread
        # migration) -- ThreadReader no longer shows any per-chapter delete
        # UI, so this should never be reachable from the frontend, but
        # reject explicitly rather than 404ing through the LIBRARY_DIR path
        # below (which would misreport "book not found").
        return jsonify({'error': 'threads have no chapters to delete -- delete the whole thread instead'}), 400

    problem, found = _splice_requested_chapter(book_id, chapter_idx)
    if problem:
        return problem
    lib_path, out_path, removed_title, remaining, new_book = found

    raw_file = RAW_DIR / f"{book_id}.txt"
    raw_removed = False
    if raw_file.exists() and removed_title:
        raw_removed = remove_chapter_from_raw(raw_file, removed_title)

    if remaining == 0:
        try:
            _remove_tree(lib_path)
            entity_data.delete(book_id)
            if raw_file.exists():
                _remove_file(raw_file)
        except Exception as exc:
            return jsonify({'error': f'book delete failed: {exc}', 'stage': 'last_chapter_delete'}), 500
        try:
            from core.series_registry import release_file
            release_file(book_id)
        except Exception as exc:
            _log_index_sync_failure(book_id, 'series registry removal', exc)
        purge_book_from_indexes(book_id)
        return jsonify({'ok': True, 'removed_title': removed_title, 'remaining': 0, 'book_deleted': True})

    try:
        book_text.write_doc(out_path, new_book)
    except Exception as exc:
        return jsonify({'error': f'write failed: {exc}'}), 500

    patch_metadata_chapter_count(lib_path, remaining, removed_index=chapter_idx)

    try:
        from core.library_index import patch_index_book
        patch_index_book(book_id, {'chapterCount': remaining, 'modified': int(time.time())})
    except Exception as exc:
        _log_index_sync_failure(book_id, 'index.json chapterCount patch', exc)

    return jsonify({'ok': True, 'removed_title': removed_title, 'remaining': remaining, 'raw_updated': raw_removed})


@bp.route('/api/books/<path:book_id>/tweets/<int:tweet_idx>/delete', methods=['DELETE', 'POST'])
def delete_tweet(book_id, tweet_idx):
    """Hard-delete one tweet from a thread by its reader-displayed position.

    Threads don't get the /chapters/.../delete path above (they have no
    chapters, just one merged body) -- this is the tweet-granular equivalent,
    reusing the same route naming convention. Irreversible, unlike the
    whole-thread /trash route -- see core/thread_tweet_delete.py for why
    tweet-level soft-trash isn't built here (no precedent for it, meaningful
    added scope for a feature nobody asked to be recoverable).
    """
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    book_id = book_id.strip().rstrip('/')
    if not book_id or '..' in book_id:
        return jsonify({'error': 'invalid book_id'}), 400
    if not book_id.startswith('threads:'):
        return jsonify({'error': 'only thread books have tweets to delete'}), 400

    result = _delete_tweet(book_id, tweet_idx)
    if not result.ok:
        if result.message == 'book not found':
            status = 404
        elif result.partial:
            status = 500
        else:
            status = 400
        payload = {'error': result.message}
        if result.partial:
            payload['partial'] = True
        return jsonify(payload), status

    try:
        from api.shared import _invalidate_library_cache
        _invalidate_library_cache()
    except Exception as exc:
        _log_index_sync_failure(book_id, 'library cache invalidate', exc)

    return jsonify({'ok': True, 'tweet_id': result.tweet_id, 'remaining': result.remaining})


def _invalidate_library_cache_safely(book_id: str) -> None:
    try:
        from api.shared import _invalidate_library_cache
        _invalidate_library_cache()
    except Exception as exc:
        _log_index_sync_failure(book_id, 'library cache invalidate', exc)


def _sync_chapter_count_to_index(book_id: str, remaining: int) -> None:
    try:
        from core.library_index import patch_index_book
        patch_index_book(book_id, {'chapterCount': remaining, 'modified': int(time.time())})
    except Exception as exc:
        _log_index_sync_failure(book_id, 'index.json chapterCount patch', exc)


def _trash_last_chapter_as_whole_book(book_id: str, lib_path: Path, removed_title: str):
    # Last chapter deleted — this is the *trash* (recoverable) route, so
    # the whole book entry must move to TRASH_DIR the same way the
    # whole-book POST .../trash route does, not be permanently removed.
    # See devlogs/TODO.md [Bug][삭제 정책]: this used to call
    # _remove_tree()/_remove_file() directly here, silently downgrading a
    # "trash" click on the last chapter into an unrecoverable delete.
    try:
        result = _trash_ops_module().trash_book(book_id)
    except Exception as exc:
        return _trash_failed(exc, lib_path, 'book trash failed', stage='last_chapter_trash')

    if not result.ok:
        return jsonify({'error': result.message}), 500

    _invalidate_library_cache_safely(book_id)

    payload = {'ok': True, 'removed_title': removed_title, 'remaining': 0, 'book_deleted': True}
    if result.warnings:
        payload['warnings'] = result.warnings
    return jsonify(payload)


def _trash_one_chapter(
    book_id: str,
    out_path: Path,
    lib_path: Path,
    chapter_idx: int,
    new_book: str,
    removed_title: str,
    remaining: int,
):
    try:
        book_text.write_doc(out_path, new_book)
    except Exception as exc:
        return jsonify({'error': f'write failed: {exc}'}), 500

    raw_file = RAW_DIR / f"{book_id}.txt"
    raw_removed = False
    if raw_file.exists() and removed_title:
        raw_removed = remove_chapter_from_raw(raw_file, removed_title)

    patch_metadata_chapter_count(lib_path, remaining, removed_index=chapter_idx)
    _sync_chapter_count_to_index(book_id, remaining)
    _invalidate_library_cache_safely(book_id)

    return jsonify({'ok': True, 'removed_title': removed_title, 'remaining': remaining, 'raw_updated': raw_removed})


@bp.route('/api/books/<path:book_id>/chapters/<int:chapter_idx>/trash', methods=['POST'])
def trash_chapter(book_id, chapter_idx):
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard

    book_id = book_id.strip().rstrip('/')
    if not book_id or '..' in book_id:
        return jsonify({'error': 'invalid book_id'}), 400
    if book_id.startswith('threads:'):
        # See the matching check in delete_chapter() above -- a thread book
        # is always exactly one chapter, so there's no per-chapter trash
        # concept for it.
        return jsonify({'error': 'threads have no chapters to trash -- trash the whole thread instead'}), 400

    problem, found = _splice_requested_chapter(book_id, chapter_idx)
    if problem:
        return problem
    lib_path, out_path, removed_title, remaining, new_book = found

    if remaining == 0:
        return _trash_last_chapter_as_whole_book(book_id, lib_path, removed_title)

    return _trash_one_chapter(book_id, out_path, lib_path, chapter_idx, new_book, removed_title, remaining)


def _read_trash_meta(entry: Path) -> dict:
    """Extract title/author/series (and, for a trashed thread, the real
    book_id) from a trashed book directory's metadata.json.

    A thread's trash directory is named after book_id with ":" sanitized to
    "_" (see core.trash_ops.trash_thread_group()) -- the directory name
    alone can't be reversed back to the real threads:{handle}:{root_id} id,
    so its metadata.json carries an "id" field the regular per-book
    metadata.json never has. When present, list_trash() must report that
    instead of the directory name, or the frontend's restore button would
    send the sanitized (unrecognizable) id back to /api/trash/<id>/restore.
    """
    import json as _json
    meta_path = entry / 'metadata.json'
    if not meta_path.exists():
        return {}
    try:
        data = _json.loads(meta_path.read_text(encoding='utf-8'))
        book = data.get('book') or {}
        result = {
            'title': book.get('title') or '',
            'author': book.get('author') or '',
            'series': book.get('series_name') or '',
        }
        real_id = data.get('id')
        if real_id:
            result['id'] = str(real_id)
        return result
    except Exception:
        return {}


@bp.route('/api/trash', methods=['GET'])
def list_trash():
    items = []
    if TRASH_DIR.exists():
        for day_dir in sorted(TRASH_DIR.iterdir(), reverse=True):
            if not day_dir.is_dir():
                continue
            try:
                day_dt = datetime.strptime(day_dir.name, "%Y-%m-%d")
            except ValueError:
                continue
            expire_dt = day_dt + timedelta(days=TRASH_RETENTION_DAYS)
            for entry in sorted(day_dir.iterdir()):
                if entry.is_file() and (entry.name.endswith('.raw.txt') or entry.name.endswith('.annotations.json')):
                    continue
                if entry.is_file() and entry.suffix == '.txt' and (day_dir / entry.stem).is_dir():
                    continue
                item: dict = {
                    'id': entry.name,
                    'trashed_date': day_dir.name,
                    'expires': expire_dt.strftime("%Y-%m-%d"),
                    'is_raw': entry.suffix == '.txt' and entry.stem.endswith('.raw'),
                }
                if entry.is_dir():
                    item.update(_read_trash_meta(entry))
                items.append(item)
    return jsonify({'items': items, 'total': len(items)})


@bp.route('/api/trash/<path:book_id>/restore', methods=['POST'])
def restore_trash(book_id):
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    book_id = book_id.strip().rstrip('/')
    if not book_id or '..' in book_id:
        return jsonify({'error': 'invalid book_id'}), 400

    try:
        if book_id.startswith('threads:'):
            result = _trash_ops_module().restore_thread_group(book_id)
        else:
            result = _trash_ops_module().restore_book(book_id)
    except Exception as exc:
        return jsonify({'error': f'restore failed: {exc}'}), 500

    if not result.ok:
        status = 409 if result.message.startswith('already exists') else 404
        return jsonify({'error': result.message}), status

    # Restoring is an explicit "I want this back" signal -- clear any
    # lingering block on its URL (from before this behavior changed, or a
    # stale entry from some other path) so it isn't silently unrecrawlable
    # again later. Threads have no single library/raw file to read a
    # source: field back out of here, so this only covers the regular-book
    # case for now.
    if not book_id.startswith('threads:') and result.restored_path is not None:
        source_urls: list[str] = []
        if result.restored_path.exists():
            source_urls.extend(_source_urls_from_library(result.restored_path))
        if result.raw_path is not None and result.raw_path.exists():
            source_urls.extend(_source_urls_from_raw(result.raw_path))
        if source_urls:
            remove_blocked_urls(source_urls)

    payload = {'ok': True, 'restored': book_id, 'annotations': result.annotations}
    if result.warnings:
        payload['warnings'] = result.warnings
    return jsonify(payload)


@bp.route('/api/trash/purge-all', methods=['DELETE', 'POST'])
def purge_all_trash():
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    if not TRASH_DIR.exists():
        return jsonify({'ok': True, 'deleted': 0})
    count = 0
    for day_dir in list(TRASH_DIR.iterdir()):
        if day_dir.is_dir():
            try:
                _remove_tree(day_dir)
            except Exception as exc:
                return jsonify({'error': f'purge failed: {exc}', 'stage': 'purge_all', 'partial': count > 0, 'deleted': count}), 500
            count += 1
    return jsonify({'ok': True, 'deleted': count})
