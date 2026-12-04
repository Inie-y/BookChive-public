"""GET /api/dupes/books: the light book list the Admin Dupes tab compares.

The tab used to refresh the whole library on every open (/api/files/output?limit=5000: 12.6 MB and 44.6 s on
2026-10-14: list build, thread rows, per-row series summaries, reader state). Dupes only compares title / author /
subtitle / size / opening / series membership, and all of that is in index.json, so this answers from the index
alone. Series membership comes from the registry (always current), not the index's persisted seriesId.

Registers onto api.books's own Blueprint (same pattern as api/book_recommendations.py).
"""
from __future__ import annotations

from flask import jsonify
from flask.typing import ResponseReturnValue

import core.library_index as library_index
from api.books import bp

# The only index fields the comparison and its cards read (normalizeBook on the client maps the rest).
_FIELDS = (
    "title", "author", "subtitle", "charCount", "chapterCount", "excerpt", "source_url", "sourceUrl",
    "published_at", "publishedAt", "date", "views", "stats", "tags", "adult", "consolidated", "imageCount",
    "contentKind", "modified", "seriesOrder",
)


_EXCERPT_CHARS = 300


@bp.route('/api/dupes/books')
def dupes_books() -> ResponseReturnValue:
    from core.dupes_userdata import user_data_counts
    from core.series_registry import file_series_index

    rows = library_index.load_library_index()
    series_of = file_series_index()
    books = []
    for row in rows:
        file_id = str(row.get('file_id') or row.get('id') or '')
        if not file_id:
            continue
        entry = {key: row[key] for key in _FIELDS if key in row}
        if isinstance(entry.get('excerpt'), str):
            entry['excerpt'] = entry['excerpt'][:_EXCERPT_CHARS]       # cards show ~3 lines, the comparison 40 chars
        entry['id'] = file_id
        entry['file_id'] = file_id
        entry['seriesId'] = series_of.get(file_id, '')
        entry['userData'] = user_data_counts(row)       # what the user made on this copy (highlights, notes, rating, comment)
        books.append(entry)
    return jsonify({'books': books, 'total': len(books)})


_MAX_COMPARE_PAIRS = 30


@bp.route('/api/dupes/compare', methods=['POST'])
def dupes_compare() -> ResponseReturnValue:
    """Body {"pairs": [[idA, idB], ...]} -> {"results": [{"a", "b", "same", "overlap"} | {"a", "b", "error"}]}.

    Read-only. For pairs the list-level check (title / author / size / opening) cannot decide: reads both entries'
    output.txt and compares a position-independent fingerprint (core.dupes_compare). A missing file is reported per
    pair, never guessed as "same" or "different"."""
    from flask import request
    import api.books as books_api
    from core import dupes_compare

    data = request.get_json(silent=True) or {}
    raw_pairs = data.get('pairs')
    if not isinstance(raw_pairs, list) or len(raw_pairs) > _MAX_COMPARE_PAIRS:
        return jsonify({'error': f'pairs must be a list of at most {_MAX_COMPARE_PAIRS}'}), 400
    results = []
    for pair in raw_pairs:
        if not (isinstance(pair, list) and len(pair) == 2):
            return jsonify({'error': 'each pair must be [idA, idB]'}), 400
        a, b = str(pair[0] or '').strip(), str(pair[1] or '').strip()
        text_a = dupes_compare.read_entry_text(books_api.LIBRARY_DIR, a)
        text_b = dupes_compare.read_entry_text(books_api.LIBRARY_DIR, b)
        if text_a is None or text_b is None:
            missing = a if text_a is None else b
            results.append({'a': a, 'b': b, 'error': f'text not found for {missing}'})
            continue
        same, score = dupes_compare.same_text(text_a, text_b)
        results.append({'a': a, 'b': b, 'same': same, 'overlap': round(score, 3)})
    return jsonify({'results': results})


@bp.route('/api/dupes/adopt-metadata', methods=['POST'])
def dupes_adopt_metadata() -> ResponseReturnValue:
    """Keep `to_id` and take what `from_id` (the copy about to be replaced) has that it lacks. Writes a user override on `to_id`
    only; nothing is deleted here (the Dupes tab trashes the other copy separately).

    * the user's own data always moves (core.dupes_userdata): highlights, notes, bookmarks, rating, one-line comment, star;
    * the facts (EMPTY date / views / source / tags, core.metadata_adopt) are filled unless the body says {"facts": false}."""
    from flask import request
    import api.books as books_api
    from core.metadata_adopt import adopt_missing_metadata
    from core.dupes_userdata import user_data_changes
    from core import overrides

    guard = books_api._require_admin_for_remote_mutation()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    from_id = str(data.get('from_id') or '').strip()
    to_id = str(data.get('to_id') or '').strip()
    if not from_id or not to_id or from_id == to_id:
        return jsonify({'error': 'from_id and to_id are required and must differ'}), 400
    rows = {str(r.get('file_id') or r.get('id') or ''): r for r in library_index.load_library_index()}
    if from_id not in rows or to_id not in rows:
        return jsonify({'error': 'book not found'}), 404
    changes = adopt_missing_metadata(rows[from_id], rows[to_id]) if data.get('facts') is not False else {}
    changes.update(user_data_changes(overrides.load_override(from_id), overrides.load_override(to_id)))
    if changes:
        overrides.save_override(to_id, changes)
        books_api._invalidate_library_cache()
        books_api._upsert_index_after_override(to_id)
    return jsonify({'ok': True, 'adopted': [key for key in changes if key != 'rating_at'], 'changes': changes})
