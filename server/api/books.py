"""Reader, book metadata, overrides, annotations, progress, similar."""
import re
import uuid
import logging
# Not called directly in this file any more (api_book_recrawl moved to
# api/book_recrawl.py 2026-09-15) -- kept as a plain module import so
# tests/test_api_book_recrawl_route.py's
# `monkeypatch.setattr(books_api.subprocess, "Popen", ...)` still has an
# attribute to patch (a shared module-object attribute, not a name-bound
# copy, so patching it here affects every importer of `subprocess`,
# including api/book_recrawl.py's own `import subprocess`).
import subprocess  # noqa: F401

log = logging.getLogger(__name__)
from pathlib import Path

from flask import Blueprint, request, jsonify, send_from_directory
from flask.typing import ResponseReturnValue

from api.shared import (
    RAW_DIR, LIBRARY_DIR,
    _normalise_reader_state, _book_progress,
    _library_records_response, _invalidate_library_cache, _etagged_json,
)
from api.jobs import _run_job, _broadcast
from api.cloud_sync import _save_and_push_state, _push_annotation_if_enabled
from api.image_paths import existing_image_path
from api.auth import _require_admin_for_remote_mutation
# Not called directly in this file any more (api_author_works moved to
# api/book_recommendations.py 2026-09-15) -- kept as a re-exported
# attribute so that module's `books_mod._get_thread_meta(...)` qualified
# access, and tests/test_api_author_works.py's
# `monkeypatch.setattr(books_api, "_get_thread_meta", ...)`, both still
# resolve through this module's namespace.
from api.library_cache import _get_thread_meta  # noqa: F401
from mobile_reader import (
    parse_book, safe_book_path, parse_thread_book_id, find_thread_group, parse_single_thread,
)
from core.overrides import (
    annotation_data,
    load_override, remove_override_key,
    save_annotations, save_override,
    toggle_bookmark as toggle_override_bookmark,
    add_text_patch, remove_text_patch,
)
from core.book_metadata import write_book_metadata
from core.coalesced_worker import CoalescedWorker
from core.library_index import load_library_index

bp: Blueprint = Blueprint('books', __name__)


@bp.route('/reader/api/books')
@bp.route('/api/books')
def reader_books() -> ResponseReturnValue:
    try:
        page = max(0, int(request.args.get('page', 0)))
        size = max(1, min(200, int(request.args.get('size', 50))))
    except (ValueError, TypeError):
        page, size = 0, 50
    q = request.args.get('q', '').strip()
    tag = request.args.get('tag', '').strip()
    fandom = request.args.get('fandom', '').strip()
    pairing = request.args.get('pairing', '').strip()
    offset = page * size
    result = _library_records_response(q=q, tag=tag, fandom=fandom, pairing=pairing, offset=offset, limit=size)
    result['page'] = page
    result['hasNext'] = result.get('hasMore', False)
    result['books'] = result.get('items', [])
    return _etagged_json(result)


@bp.route('/reader/api/book')
@bp.route('/api/book')
def reader_book() -> ResponseReturnValue:
    book_id = request.args.get('id', '')

    # Virtual per-thread book (one per Twitter thread, not per author)
    if book_id.startswith('threads:'):
        # core.thread_book builds the same JSON the R2 push uploads (text_patch applied there).
        from core.thread_book import build_thread_book_payload
        payload = build_thread_book_payload(book_id)
        if payload is None:
            return jsonify({'error': 'book not found'}), 404
        meta = payload['book']
        meta['progress'] = _book_progress(book_id, len(payload['chapters']))
        return jsonify(payload)

    path = safe_book_path(book_id)
    resolved_from = None
    resolved_chapter = None
    if not path:
        # book_id may be a chapter that has since been absorbed into another
        # book's own canonical during a series merge (consolidate_series.py)
        # -- it no longer exists as a standalone library entry, but its
        # content isn't gone, just living under a different file_id now.
        # core.identity's absorbed_books table (populated at merge time)
        # already knows this mapping; try it before giving up with a flat
        # 404, so a highlight/note saved against the old chapter id can
        # still open the book instead of permanently reading as "deleted"
        # (devlogs/TODO.md, user-reported 2026-09-02, real case: 8 of 9
        # "헤이! 라임!" chapter ids absorbed into postype_10000001_aaaaaaaa).
        # resolve_file_id_and_chapter() also recovers the exact chapter
        # index when the merge recorded per-chapter source_file_id tags
        # (added 2026-09-02 -- an older merge predating that returns just
        # the canonical, no chapter index, degrading to the same "book
        # found, chapter unknown" behavior as before this addition).
        from core.book_metadata import resolve_file_id_and_chapter
        candidate_id, candidate_chapter = resolve_file_id_and_chapter(book_id)
        if candidate_id and candidate_id != book_id:
            candidate_path = safe_book_path(candidate_id)
            if candidate_path:
                path = candidate_path
                resolved_from = book_id
                resolved_chapter = candidate_chapter

    if not path:
        # Still nothing -- no absorption record exists at all (a merge
        # predating identity tracking entirely, or a non-merge deletion/
        # move). Last resort, only if the caller supplied the highlight's
        # own saved text: search the library's full-text index for that
        # EXACT passage. Resolves ONLY when it uniquely identifies 1 live
        # file (0 or 2+ matches stays unresolved, per the user's own explicit
        # instruction, devlogs/TODO.md 2026-09-02) -- a successful match is
        # also PERSISTED as a real identity absorption, so this search never
        # has to run again for the same book_id.
        highlight_text = request.args.get('text', '')
        if highlight_text:
            from core.book_metadata import resolve_and_link_via_exact_text_search
            found = resolve_and_link_via_exact_text_search(book_id, highlight_text)
            if found:
                found_id, found_chapter = found
                found_path = safe_book_path(found_id)
                if found_path:
                    path = found_path
                    resolved_from = book_id
                    resolved_chapter = found_chapter

    if not path:
        return jsonify({'error': 'book not found'}), 404
    response_id = path.parent.name if path.parent.parent.resolve() == LIBRARY_DIR.resolve() else path.name
    override = load_override(response_id)
    from core.book_metadata import load_reader_book_payload
    payload = load_reader_book_payload(path, response_id, override)
    payload['book']['progress'] = _book_progress(response_id, len(payload['chapters']))
    if resolved_from:
        # Lets the caller know book_id it originally asked for was resolved
        # to a different (current) canonical -- e.g. so a client-side cache
        # keyed by the OLD id can still find this response next time
        # without re-resolving, and so a "this moved" note can be shown
        # instead of silently swapping content under the same id.
        payload['book']['resolvedFrom'] = resolved_from
        if resolved_chapter is not None:
            payload['book']['resolvedChapter'] = resolved_chapter
    return jsonify(payload)


@bp.route('/api/reader/lines/<book_id>/<int:chapter_index>')
def reader_chapter_lines(book_id: str, chapter_index: int) -> ResponseReturnValue:
    if not book_id or '/' in book_id or '\\' in book_id:
        return jsonify({'error': 'invalid book_id'}), 400
    if book_id.startswith('threads:'):
        parsed = parse_thread_book_id(book_id)
        group = find_thread_group(*parsed) if parsed else None
        chapter = parse_single_thread(group) if group else None
        chapters = [chapter] if chapter else []
    else:
        path = safe_book_path(book_id)
        if not path:
            return jsonify({'error': 'book not found'}), 404
        chapters = parse_book(path)
    if chapter_index < 0 or chapter_index >= len(chapters):
        return jsonify({'error': 'chapter not found'}), 404
    body = chapters[chapter_index].body or ''
    lines = [
        {'idx': i, 'text': line.strip()}
        for i, line in enumerate(body.split('\n'))
        if line.strip()
    ]
    return jsonify({'lines': lines, 'chapterIndex': chapter_index, 'totalChars': len(body)})


@bp.route('/api/library/<file_id>/images/<path:filename>')
def serve_library_image(file_id: str, filename: str) -> ResponseReturnValue:
    try:
        if not file_id or '/' in file_id or '\\' in file_id:
            return jsonify({'error': 'invalid file id'}), 400
        # Thread IDs contain ":" which is an illegal folder char on Windows.
        # Thread images are stored under raw/images/ keyed by stem of their .thread.txt file.
        if file_id.startswith('threads:'):
            img_dir = (RAW_DIR / 'images').resolve()
        else:
            img_dir = (LIBRARY_DIR / file_id / 'images').resolve()
        path = existing_image_path(img_dir, filename)
        if not path:
            return jsonify({'error': 'not found'}), 404
        return send_from_directory(str(img_dir), path.relative_to(img_dir).as_posix(),
                                   max_age=86400)
    except Exception:
        return jsonify({'error': 'not found'}), 404


@bp.route('/api/files/raw/images/<path:filename>')
def serve_raw_image(filename: str) -> ResponseReturnValue:
    try:
        img_root = (RAW_DIR / 'images').resolve()
        path = existing_image_path(img_root, filename)
        if not path:
            return jsonify({'error': 'not found'}), 404
        return send_from_directory(str(img_root), path.relative_to(img_root).as_posix(),
                                   max_age=86400)
    except Exception:
        return jsonify({'error': 'not found'}), 404


@bp.route('/api/book/metadata')
def api_book_metadata() -> ResponseReturnValue:
    book_id = request.args.get('id', '')
    path = safe_book_path(book_id)
    if not path:
        return jsonify({'error': 'book not found'}), 404
    try:
        return jsonify(write_book_metadata(path))
    except Exception as exc:
        return jsonify({'error': str(exc)}), 500


@bp.route('/reader/api/state', methods=['GET', 'POST'])
def reader_state() -> ResponseReturnValue:
    if request.method == 'GET':
        return jsonify(_normalise_reader_state())
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    saved = _save_and_push_state(_normalise_reader_state(data))
    _invalidate_library_cache()
    return jsonify(saved)


@bp.route('/api/progress/<path:book_id>', methods=['GET', 'POST'])
def api_book_progress(book_id: str) -> ResponseReturnValue:
    if book_id.startswith('threads:'):
        parsed = parse_thread_book_id(book_id)
        group = find_thread_group(*parsed) if parsed else None
        chapter = parse_single_thread(group) if group else None
        if chapter is None:
            return jsonify({'error': 'book not found'}), 404
        chapters = [chapter]
    else:
        path = safe_book_path(book_id)
        if not path:
            return jsonify({'error': 'book not found'}), 404
        chapters = parse_book(path)
    state = _normalise_reader_state()
    if request.method == 'POST':
        guard = _require_admin_for_remote_mutation()
        if guard:
            return guard
        data = request.get_json(silent=True) or {}
        try:
            chapter_idx = max(0, min(len(chapters) - 1, int(data.get('chapter', 0))))
        except (TypeError, ValueError):
            chapter_idx = 0
        # book_id (the real, route-level id) -- not path.name, which is
        # always the literal "output.txt" for every non-thread book and
        # previously made every book's "current" marker collapse onto the
        # same key (see tests/test_api_book_progress_thread_and_id.py).
        state['current'] = {'book_id': book_id, 'chapter': chapter_idx}
        state = _save_and_push_state(state)
        _invalidate_library_cache()
    return jsonify(_book_progress(book_id, len(chapters), state))


def _normalize_date(raw: str) -> str | None:
    """Normalize date string to YYYY.MM.DD. Returns None if format is unrecognized."""
    raw = raw.strip()
    m = re.match(r'^(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})$', raw)
    if m:
        return f'{m.group(1)}.{int(m.group(2)):02d}.{int(m.group(3)):02d}'
    m = re.match(r'^(\d{4})(\d{2})(\d{2})$', raw)
    if m:
        return f'{m.group(1)}.{m.group(2)}.{m.group(3)}'
    return None


# Fields that all follow the exact same rule: include in `changes` (even as
# an empty string) whenever the client sent the key at all, stripped.
_BOOK_META_STRIP_FIELDS = ('subtitle', 'fandom', 'memo', 'source')

# Fields that only get included when the client sent a *list* -- tags as-is,
# pairing with each entry stripped and blank entries dropped.
_BOOK_META_LIST_FIELDS = {
    'tags': lambda items: items,
    'pairing': lambda items: [str(p).strip() for p in items if str(p).strip()],
}


def _book_meta_date_change(data: dict) -> tuple[str | None, ResponseReturnValue | None]:
    """('' or normalized date, None) on success, (None, error_response) if
    a provided non-empty date fails to normalize. The caller only sets
    changes['date'] when the first element isn't None -- distinguishes "no
    date key sent" from "date key sent" without a third state."""
    if 'date' not in data:
        return None, None
    raw_date = str(data.get('date') or '').strip()
    if not raw_date:
        return '', None
    normalized = _normalize_date(raw_date)
    if normalized is None:
        return None, (jsonify({'error': 'date format unrecognized — use YYYY.MM.DD, YYYY-MM-DD, YYYY/MM/DD, or YYYYMMDD'}), 400)
    return normalized, None


def _book_meta_changes(data: dict, new_title: str, new_author: str) -> tuple[dict, ResponseReturnValue | None]:
    """Build the override `changes` dict for api_book_meta() from the PATCH
    payload. Returns (changes, None) on success, or ({}, error_response) if
    the date fails to normalize -- the one field here that can fail
    validation instead of just being included-or-not."""
    changes: dict = {'title': new_title} if new_title else {}
    if new_author:
        changes['author'] = new_author
    if 'adult' in data:
        changes['adult'] = bool(data.get('adult'))
    for key, transform in _BOOK_META_LIST_FIELDS.items():
        if isinstance(data.get(key), list):
            changes[key] = transform(data[key])
    for key in _BOOK_META_STRIP_FIELDS:
        if key in data:
            changes[key] = str(data.get(key) or '').strip()
    if data.get('view_count') is not None:
        try:
            changes['view_count'] = int(data['view_count'])
        except (ValueError, TypeError):
            pass
    date, error = _book_meta_date_change(data)
    if error:
        return {}, error
    if date is not None:
        changes['date'] = date
    return changes, None


def _upsert_index_after_override(book_id: str) -> None:
    try:
        from core.library_index import upsert_index_item
        upsert_index_item(book_id)
    except Exception as exc:
        from core.logs import log_sync_failure
        log_sync_failure(book_id, 'index.json upsert after override save', exc)


def _process_index_upserts(book_ids: list[str]) -> None:
    for book_id in book_ids:
        _upsert_index_after_override(book_id)
    _invalidate_library_cache()          # the list must see the rewritten rows, not what it cached before the upsert


# The Edit page (and its autosave) must not wait for the index rewrite -- a 14 MB read + write, 1.7-4 s: the override is
# stored first, the answer goes out, and this worker rewrites the row afterwards (a burst of saves costs <= 2 runs).
_index_upsert_worker = CoalescedWorker(_process_index_upserts, 'book-index-upsert')


def _thread_exists(book_id: str) -> bool:
    parsed = parse_thread_book_id(book_id)
    return bool(parsed and find_thread_group(*parsed))


@bp.route('/api/book/meta', methods=['PATCH'])
def api_book_meta() -> ResponseReturnValue:
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    book_id = data.get('id', '')
    new_author = (data.get('author') or '').strip()
    new_title  = (data.get('title')  or '').strip()
    # `title` is optional: the Edit page sends only the fields that changed, so an author-only (or memo-only, ...)
    # save has none. A title that IS sent must not be blank. (Requiring it made every save without a title edit fail
    # with 400, and the page just kept saying "Unsaved changes".)
    if not book_id or ('title' in data and not new_title):
        return jsonify({'error': 'id required, and title cannot be blank when sent'}), 400
    thread = book_id.startswith('threads:')       # built per request: no library entry, only its overrides
    if not (_thread_exists(book_id) if thread else safe_book_path(book_id)):
        return jsonify({'error': 'book not found'}), 404
    changes, error = _book_meta_changes(data, new_title, new_author)
    if error:
        return error
    if not changes:                      # nothing usable in the payload: not an error, nothing to write
        return jsonify({'ok': True, 'newId': book_id, 'override': {}})
    saved = save_override(book_id, changes)
    from core.series_scope import propagate_series_fields      # the comment (memo) belongs to the whole series
    propagate_series_fields(book_id, changes)
    _invalidate_library_cache()
    if not thread:
        _index_upsert_worker.add([book_id])
    return jsonify({'ok': True, 'newId': book_id, 'override': saved})


# _clean_adult_prefix / _chapter_heading / _rewrite_adult_header /
# _parse_chapter_patch_fields / _build_chapter_response /
# _create_first_chapter / _edit_existing_chapter / api_book_chapter moved
# to api/book_chapter.py 2026-09-15 (size gate). Imported at the bottom of
# this file (needs `bp` to already exist) -- see that module's own
# docstring.


# api_overrides / api_annotations + their helpers (_remove_annotation_id,
# _annotations_delete, _resolve_annotations_file_id, _annotations_post)
# moved to api/overrides_annotations.py 2026-09-15 (size gate). Imported at
# the bottom of this file (needs `bp` to already exist) -- see that
# module's own docstring.


# _recrawl_cmd / api_book_recrawl moved to api/book_recrawl.py 2026-09-15
# (size gate). Imported at the bottom of this file (needs `bp` to already
# exist) -- see that module's own docstring. `subprocess` stays imported
# below (unused directly here now) only so tests/test_api_book_recrawl_
# route.py's `monkeypatch.setattr(books_api.subprocess, "Popen", ...)`
# still has an attribute to patch.


_BAD_TITLE_PAT = re.compile(r'^post_\d+$')


@bp.route('/api/books/bad-titles')
def api_bad_titles() -> ResponseReturnValue:
    """Return library books whose title is a placeholder post_N pattern."""
    all_books = load_library_index()
    bad = [
        {
            'id': b.get('file_id') or b.get('id'),
            'title': b.get('title') or '',
            'source': b.get('source') or b.get('source_url') or '',
            'author': b.get('author') or '',
        }
        for b in all_books
        if _BAD_TITLE_PAT.match(b.get('title') or '')
    ]
    return jsonify({'items': bad, 'count': len(bad)})


@bp.route('/api/overrides/<path:book_id>/text-patch', methods=['POST', 'DELETE'])
def api_text_patch(book_id: str) -> ResponseReturnValue:
    path = safe_book_path(book_id)
    if not path:
        # Same virtual-thread-id gap as api_annotations() above: threads:{handle}:{root_id}
        # has no single physical file for safe_book_path() to resolve, so this always
        # 404'd for threads and FixSheet corrections in ThreadReader silently never saved.
        parsed = parse_thread_book_id(book_id)
        if not (parsed and find_thread_group(*parsed)):
            return jsonify({'error': 'book not found'}), 404
    file_id = path.parent.name if path and path.name == 'output.txt' else book_id
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    original = str(data.get('original') or '').strip()
    if not original:
        return jsonify({'error': 'original is required'}), 400
    chapter = data.get('chapter')
    if chapter is not None:
        try:
            chapter = int(chapter)
        except (TypeError, ValueError):
            chapter = None
    if request.method == 'DELETE':
        saved = remove_text_patch(file_id, original, chapter)
    else:
        fixed = str(data.get('fixed') or '')
        saved = add_text_patch(file_id, chapter, original, fixed)
    _invalidate_library_cache()
    return jsonify({'text_patch': saved.get('text_patch', [])})


# api_similar / api_author_works + their helpers (_parse_limit, _tag_set,
# _similar_book_candidate) moved to api/book_recommendations.py 2026-09-15
# (size gate). Imported at the bottom of this file (needs `bp` to already
# exist) -- see that module's own docstring.


@bp.route('/api/book/image-upload', methods=['POST'])
def api_book_image_upload() -> ResponseReturnValue:
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    book_id = request.form.get('book_id', '').strip()
    if not book_id:
        return jsonify({'error': 'book_id required'}), 400
    file = request.files.get('image')
    if not file or not file.filename:
        return jsonify({'error': 'image file required'}), 400

    # Validate extension
    allowed = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.avif'}
    ext = Path(file.filename).suffix.lower()
    if ext not in allowed:
        return jsonify({'error': f'unsupported image type: {ext}'}), 400

    # Resolve book directory
    book_path = safe_book_path(book_id)
    if not book_path:
        return jsonify({'error': 'book not found'}), 404

    img_dir = book_path.parent / 'images'
    img_dir.mkdir(parents=True, exist_ok=True)

    filename = f'{uuid.uuid4().hex}{ext}'
    dest = img_dir / filename
    file.save(str(dest))

    # Images are served via the existing /api/library/<book_id>/images/<filename> route
    url = f'/api/library/{book_id}/images/{filename}'
    return jsonify({'ok': True, 'url': url, 'filename': filename})


# api/book_recommendations.py + api/overrides_annotations.py +
# api/book_recrawl.py + api/book_chapter.py all need `bp` (defined above)
# to already exist -- see their own module docstrings. Importing them
# here, at the bottom, avoids that ordering problem (same pattern
# api/series.py uses for api/series_merge.py) and triggers their
# @bp.route(...) registration.
import api.book_recommendations  # noqa: E402,F401
import api.overrides_annotations  # noqa: E402,F401
import api.book_chapter  # noqa: E402,F401
import api.dupes_books  # noqa: E402,F401
