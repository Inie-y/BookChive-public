"""Reader overrides + annotations routes: GET/PATCH/POST/DELETE
/api/overrides/<book_id>, GET/POST/DELETE /api/annotations/<book_id>.

Split out of api/books.py 2026-09-15 (continuing the same Anti-Spaghetti
sweep that already produced api/book_recommendations.py earlier today --
see devlogs/DEVLOG-2026-09.md for both). A cohesive concern: user-editable
per-book overrides (title/author/tags/etc. patches) and the
bookmarks/highlights/notes annotation buckets, both keyed by file_id and
persisted through core.overrides, independent of the book/chapter-content
CRUD that makes up the rest of api/books.py.

Registers its two routes onto api.books's OWN Blueprint object (imported,
not a second one) -- same pattern api/book_recommendations.py and
api/admin_apply.py already established. Every dependency this module
calls -- safe_book_path, _require_admin_for_remote_mutation,
_invalidate_library_cache, load_override/remove_override_key/
toggle_override_bookmark/save_override, annotation_data/save_annotations,
_push_annotation_if_enabled, parse_thread_book_id/find_thread_group -- is
reached through `books_mod.<name>` (module-qualified attribute access on
`import api.books as books_mod`, never `from api.books import <name>`),
because a wide set of existing tests (tests/test_annotations_api.py,
tests/test_api_book_meta.py, tests/test_api_book_chapter.py, and others)
monkeypatch several of these directly on `books_api` -- patching an
attribute on a module object is visible to any code that reads that same
attribute off that same module object, however it got there. books.py
keeps importing all of these itself too (several are also used by code
that stays there, e.g. safe_book_path/save_override), which is exactly
what makes them valid attributes on api.books for this module to read.
"""
import uuid

from flask import request, jsonify
from flask.typing import ResponseReturnValue

import api.books as books_mod
from api.books import bp


@bp.route('/api/overrides/<path:book_id>', methods=['GET', 'PATCH', 'POST', 'DELETE'])
def api_overrides(book_id: str) -> ResponseReturnValue:
    # Shares _resolve_annotations_file_id()'s thread-id fallback (below) --
    # threads:{handle}:{root_id} has no single physical file for
    # safe_book_path() to resolve. Before this, GET/PATCH/POST/DELETE here
    # all 404'd for thread books even though the sibling routes
    # (api_annotations, api_text_patch in books.py) already handled it;
    # reader-settings.tsx's text-patch GET silently always came back empty
    # for threads as a result (devlogs/TODO.md).
    file_id, not_found = _resolve_annotations_file_id(book_id)
    if not_found:
        return not_found
    if request.method == 'GET':
        return jsonify(books_mod.load_override(file_id))
    guard = books_mod._require_admin_for_remote_mutation()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    if request.method == 'DELETE':
        key = str(data.get('key') or request.args.get('key') or '')
        if not key:
            return jsonify({'error': 'key required'}), 400
        saved = books_mod.remove_override_key(file_id, key)
    else:
        if data.get('toggleBookmark'):
            saved = books_mod.toggle_override_bookmark(file_id)
        else:
            saved = books_mod.save_override(file_id, data)
            # Rating and comment belong to the whole series (core.series_scope): every other file of it gets the same value.
            from core.series_scope import propagate_series_fields
            propagate_series_fields(file_id, data)
    books_mod._invalidate_library_cache()
    return jsonify(saved)


def _remove_annotation_id(items: dict, bucket: str, item_id: str) -> bool:
    """Remove item_id from items[bucket] in place if present. Returns
    whether anything was actually removed."""
    if not isinstance(items.get(bucket), list):
        return False
    before = len(items[bucket])
    items[bucket] = [x for x in items[bucket] if str(x.get('id', '')) != item_id]
    return len(items[bucket]) != before


def _annotations_delete(book_id: str) -> ResponseReturnValue:
    """DELETE branch of api_annotations() -- must work even when the book no
    longer exists in library/ (source deleted, orphaned highlight/note),
    since annotations are stored independent of library resolution, keyed by
    file_id (unlike GET/POST, which need the book to actually exist -- they'd
    otherwise attach new annotations to a dead id)."""
    guard = books_mod._require_admin_for_remote_mutation()
    if guard:
        return guard
    file_id = book_id
    items = books_mod.annotation_data(file_id)
    data = request.get_json(silent=True) or {}
    item_id = str(data.get('id', ''))
    kind = str(data.get('kind', ''))
    removed_kind = None
    if kind in items and isinstance(items[kind], list):
        if _remove_annotation_id(items, kind, item_id):
            removed_kind = kind
    elif item_id:
        # No kind given by the client -- search every bucket. Deliberately
        # does not stop at the first match: matches the original behavior
        # (an id present in more than one bucket, which shouldn't happen in
        # practice, ends with removed_kind set to the *last* bucket checked).
        for bucket in ('bookmarks', 'highlights', 'notes'):
            if _remove_annotation_id(items, bucket, item_id):
                removed_kind = bucket
    books_mod.save_annotations(file_id, items)
    books_mod._invalidate_library_cache()
    if removed_kind and item_id:
        books_mod._push_annotation_if_enabled(file_id, removed_kind, {'id': item_id}, deleted=True)
    return jsonify(items)


def _resolve_annotations_file_id(book_id: str) -> tuple[str, ResponseReturnValue | None]:
    """Shared GET/POST path resolution -- ('', 404 response) on failure, else
    (file_id, None). Virtual per-thread books (id "threads:{handle}:{root_id}",
    one per Twitter thread -- see mobile_reader.list_thread_groups) have no
    single physical file for safe_book_path() to resolve, so this falls back
    to the same group lookup the reader itself uses instead of a file path."""
    path = books_mod.safe_book_path(book_id)
    if not path:
        parsed = books_mod.parse_thread_book_id(book_id)
        if not (parsed and books_mod.find_thread_group(*parsed)):
            return '', (jsonify({'error': 'book not found'}), 404)
    file_id = path.parent.name if path and path.name == 'output.txt' else book_id
    return file_id, None


def _same_highlight(a: dict, b: dict) -> bool:
    """Server mirror of design/data/highlightIdentity.ts (same chapter + same
    selected text or image) plus an equal note: a different note is a
    separate memo the UI pages through, so it is kept. Empty-identity
    records never match, so they can't swallow each other."""
    if (a.get('chapter_id') or '') != (b.get('chapter_id') or ''):
        return False
    if (a.get('note') or '') != (b.get('note') or ''):
        return False
    if a.get('imageUrl') or b.get('imageUrl'):
        return bool(a.get('imageUrl')) and a.get('imageUrl') == b.get('imageUrl')
    text = a.get('selected_text') or a.get('text') or ''
    return bool(text) and text == (b.get('selected_text') or b.get('text') or '')


def _annotations_post(file_id: str) -> ResponseReturnValue:
    guard = books_mod._require_admin_for_remote_mutation()
    if guard:
        return guard
    items = books_mod.annotation_data(file_id)
    data = request.get_json(silent=True) or {}
    kind = str(data.get('kind', ''))
    if kind not in items:
        return jsonify({'error': 'invalid annotation kind'}), 400
    entry = dict(data.get('entry') or {})
    entry.setdefault('id', uuid.uuid4().hex[:12])
    requested_id = file_id
    if kind == 'highlights':
        # One home per highlight (core.annotation_homes): a chapter_id that names another LIVE book stores it THERE.
        from core.annotation_homes import route_highlight
        file_id, entry = route_highlight(file_id, entry)
        if file_id != requested_id:
            items = books_mod.annotation_data(file_id)
    # Upsert by id -- lets the reader re-POST an existing highlight (e.g. after
    # editing its note) to update it in place instead of always appending a
    # duplicate. New entries always get a fresh id from the client, so this
    # never collides with unrelated items.
    existing_idx = next((i for i, x in enumerate(items[kind]) if x.get('id') == entry['id']), None)
    if existing_idx is not None:
        items[kind][existing_idx] = entry
    elif kind == 'highlights' and any(_same_highlight(x, entry) for x in items[kind]):
        # Same highlight re-sent under a fresh id (stale client state): keep
        # the stored record instead of growing a duplicate group.
        return jsonify(items if file_id == requested_id else books_mod.annotation_data(requested_id))
    else:
        items[kind].append(entry)
    books_mod.save_annotations(file_id, items)
    books_mod._invalidate_library_cache()
    books_mod._push_annotation_if_enabled(file_id, kind, entry, deleted=False)
    return jsonify(items if file_id == requested_id else books_mod.annotation_data(requested_id))


@bp.route('/api/annotations/<path:book_id>', methods=['GET', 'POST', 'DELETE'])
def api_annotations(book_id: str) -> ResponseReturnValue:
    if request.method == 'DELETE':
        return _annotations_delete(book_id)
    file_id, not_found = _resolve_annotations_file_id(book_id)
    if not_found:
        return not_found
    if request.method == 'GET':
        return jsonify(books_mod.annotation_data(file_id))
    return _annotations_post(file_id)
