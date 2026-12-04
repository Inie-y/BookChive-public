"""Read-only discovery routes: GET /api/similar/<book_id>, GET
/api/author/<handle>/works.

Split out of api/books.py 2026-09-15 (that file was 882 non-blank lines,
the worst file-size offender in the repo -- part of the same
Anti-Spaghetti sweep that already cleared api/run.py, see
devlogs/DEVLOG-2026-09.md 2026-09-13/15). Both routes are pure
recommendation/lookup over the library index; neither reads nor writes
any mutable state, unlike the CRUD-ish book/chapter/override editing that
makes up the rest of api/books.py -- a clean, self-contained seam.

Registers its two routes onto api.books's OWN Blueprint object (imported,
not a second one), so app.py's `from api.books import bp as books_bp` and
every test's `app.register_blueprint(books_api.bp)` keep working with
zero changes -- same pattern api/series_merge.py established for
api/series.py (2026-09-12) and api/admin_apply.py for api/run.py
(2026-09-15).

`load_library_index` and `_get_thread_meta` are reached through
`books_mod.<name>` (module-qualified attribute access on
`import api.books as books_mod`, never `from api.books import <name>`),
because tests/test_api_similar.py and tests/test_api_author_works.py both
do `monkeypatch.setattr(books_api, "load_library_index", ...)` /
`monkeypatch.setattr(books_api, "_get_thread_meta", ...)` -- patching an
attribute on a module object is visible to any code that reads that same
attribute off that same module object, however it got there; a
`from api.books import load_library_index` copy would not see the patch.
"""
from flask import request, jsonify
from flask.typing import ResponseReturnValue

import api.books as books_mod
from api.books import bp
from core.author_identity import author_key


def _parse_limit(raw: str | int, *, default: int, cap: int) -> int:
    try:
        return max(1, min(cap, int(raw)))
    except (ValueError, TypeError):
        return default


def _tag_set(book: dict) -> set[str]:
    return {str(t).casefold() for t in (book.get('tags') or [])}


def _similar_book_candidate(
    target_tags: set[str], target_author: str, target_fandom: str, book: dict, bid: str,
) -> dict | None:
    """Score one candidate book against the target's tags/author/fandom.
    Returns the /api/similar result item, or None if the score is 0 (no
    overlap at all -- not worth returning as a "similar" book).

    Returns the FULL library-index record (same shape the main book list
    already returns) plus the score/overlap fields on top -- not a
    hand-picked subset. This used to return only id/title/author/tags/
    chapterCount/adult, which meant every OTHER field the frontend's
    CompactRow needs (excerpt, views, seriesCount/seriesViewCount, author
    avatar/handle, addedAt source fields) was silently undefined for a
    /api/similar result: "비슷한 작품" always showed 0 views and no
    preview text, even though the exact same book already had all of
    this data one field-lookup away in `book` (2026-09-04, user report
    -- "왜 미리보기 안뜨냐? 조회수가 0이다"). `book` here already IS one
    full record from load_library_index(), the same list authorBooks is
    filtered from client-side, so there is no extra cost to spreading it
    whole instead of re-picking fields one at a time."""
    tags = _tag_set(book)
    author = str(book.get('author') or '').casefold()
    fandom = str(book.get('fandom') or '').casefold()
    overlap = target_tags & tags
    score = len(overlap) * 2
    if author and author == target_author:
        score += 3
    if target_fandom and fandom and fandom == target_fandom:
        score += 4
    if score == 0:
        return None
    return {
        **book,
        'id': bid,
        'score': score,
        'overlap_tags': sorted(overlap),
        'same_author': author == target_author,
        'same_fandom': fandom == target_fandom and bool(target_fandom),
    }


@bp.route('/api/similar/<path:book_id>')
def api_similar(book_id: str) -> ResponseReturnValue:
    limit = _parse_limit(request.args.get('limit', 5), default=5, cap=20)
    all_books = books_mod.load_library_index()
    target = next((b for b in all_books if b.get('id') == book_id or b.get('file_id') == book_id), None)
    if not target:
        return jsonify({'items': [], 'total': 0})
    target_tags = _tag_set(target)
    target_author = str(target.get('author') or '').casefold()
    target_fandom = str(target.get('fandom') or '').casefold()

    scored = []
    for book in all_books:
        bid = book.get('id') or book.get('file_id') or ''
        if bid == book_id:
            continue
        item = _similar_book_candidate(target_tags, target_author, target_fandom, book, bid)
        if item:
            scored.append(item)
    scored.sort(key=lambda x: -x['score'])
    return jsonify({'items': scored[:limit], 'total': len(scored)})


@bp.route('/api/author/<path:handle>/works')
def api_author_works(handle: str) -> ResponseReturnValue:
    """Return all books by a given author handle, excluding the requesting book.

    Twitter threads never appear in load_library_index() (see
    core/library_index.py -- they're virtual books assembled on the fly from
    raw/), so this used to be structurally blind to them: opening a thread
    and asking "this author's other works" always came back empty for their
    other threads. _get_thread_meta() is api/library_cache.py's existing
    single source of truth for "what threads exist", reused here rather than
    re-deriving thread metadata a second way (devlogs/TODO.md, "Author's
    other works... can't even be merged right now").

    Note both text books and threads key their book-level `author` field to
    the crawled/parsed DISPLAY name, not a platform handle (see
    mobile_reader.thread_header_for_group() -- `'author': display_name`) --
    the `handle` path segment here is really "the author string the caller's
    open book carries," so threads are matched the same way text books
    already are: by that display value, not by `authorHandle`.
    """
    handle_norm = handle.lstrip('@').casefold()
    exclude_id = request.args.get('exclude', '')
    limit = _parse_limit(request.args.get('limit', 20), default=20, cap=50)

    all_books = books_mod.load_library_index()
    thread_items = books_mod._get_thread_meta(set())
    # Identity, not the name string: unrelated authors can share a name (bug
    # 2026-10-12). When the requesting book is known, match everything against
    # ITS author identity; otherwise fall back to the legacy name match.
    target_key = None
    for known in (*all_books, *thread_items):
        if exclude_id and (known.get('id') or known.get('file_id')) == exclude_id:
            target_key = author_key(known)
            break

    def _is_same_author(item: dict) -> bool:
        if target_key is not None:
            return author_key(item) == target_key
        return str(item.get('author') or '').lstrip('@').casefold() == handle_norm

    results = []
    for book in all_books:
        bid = book.get('id') or book.get('file_id') or ''
        if bid == exclude_id:
            continue
        if not _is_same_author(book):
            continue
        # Full record (same shape /api/similar returns, see
        # _similar_book_candidate()'s own comment) instead of a hand-picked
        # subset -- this endpoint's only consumer used to be the reader's
        # minimal title-only sidebar, which never needed excerpt/views/tags,
        # but now feeds the same rich CompactRow BookDetailScreen uses
        # (2026-09-04, reader sidebar retired in favor of an end-of-work
        # .compact-list-row section) -- the narrow projection would silently
        # reproduce the exact "0 views, no preview" bug just fixed there.
        results.append({
            **book,
            'id': bid,
            # load_library_index() dicts carry 'contentKind', not
            # 'content_type' (see core/library_index.py's own comment) --
            # kept as an explicit response field for any caller still on
            # the old key, same as the threads loop below.
            'content_type': book.get('contentKind') or book.get('content_type') or '',
        })

    for item in thread_items:
        tid = item.get('id') or ''
        if tid == exclude_id:
            continue
        if not _is_same_author(item):
            continue
        preview_images = item.get('previewImages') or []
        results.append({
            **item,
            'id': tid,
            'source_type': item.get('source_type') or 'twitter_thread',
            'content_type': item.get('content_type') or 'thread',
            'cover': preview_images[0] if preview_images else '',
        })

    # Sorted by recency (not title) so a hard `limit` cap keeps the most
    # recently modified items -- callers building a "N most recent" panel
    # (design/reader-author-works.tsx's per-type tiers) need the truncated
    # slice to actually be the recent ones, not an alphabetically arbitrary
    # subset. See devlogs/TODO.md "Author's other works" sub-item (2).
    results.sort(key=lambda x: x.get('modified') or 0, reverse=True)
    return jsonify({'handle': handle, 'items': results[:limit], 'total': len(results)})
