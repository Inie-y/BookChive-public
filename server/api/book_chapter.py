"""Single-chapter edit route: PATCH /api/book/chapter.

Split out of api/books.py 2026-09-15 (fourth extraction of the day,
continuing the same Anti-Spaghetti sweep as api/book_recommendations.py,
api/overrides_annotations.py, and api/book_recrawl.py -- see
devlogs/DEVLOG-2026-09.md for all three). Creates the first chapter of a
book or rewrites an existing one, keeping the YAML-header format and the chapter title-cleaning/adult-flag rules self-contained
here rather than mixed into the rest of api/books.py's book/reader
routes.

Registers its route onto api.books's OWN Blueprint object (imported, not
a second one) -- same pattern as the other three splits. `safe_book_path`,
`_require_admin_for_remote_mutation`, `_invalidate_library_cache`, and
`parse_book` are reached through `books_mod.<name>` (module-qualified
attribute access on `import api.books as books_mod`, never
`from api.books import <name>`), because tests/test_api_book_chapter.py
monkeypatches all four directly on `books_api`. `parse_book_header` and
`quote_yaml_value` are plain fresh imports instead -- pure, stateless
formatting helpers with no current test mocking them on `books_api`
(unlike their sibling `parse_book`, which is).
"""
import re
from dataclasses import asdict
from pathlib import Path

from flask import request, jsonify
from flask.typing import ResponseReturnValue

from core.book_doc import BookDoc, Chapter
from mobile_reader import parse_book_header
from core import book_text, thread_edit
from core.overrides import save_override
from core.thread_book import build_thread_book_payload
from core.utils import quote_yaml_value

import api.books as books_mod
from api.books import bp


def _clean_adult_prefix(title: str) -> str:
    t = re.sub(
        r'^\s*(?:\[[^\]]*19[^\]]*\]|\([^\)]*19[^\)]*\)|\[성인\]|\(성인\)|19금|R19|R18|🔞)\s*',
        '', str(title or ''), flags=re.IGNORECASE
    )
    # Also strip bare "19 " prefix (legacy format written by old _chapter_heading)
    t = re.sub(r'^19\s+', '', t.strip())
    return t.strip()


def _chapter_heading(title: str, adult: bool) -> str:
    # adult flag is stored in YAML separately; title stays clean for search/sort/edit
    return _clean_adult_prefix(title)


def _rewrite_adult_header(text: str, adult: bool) -> str:
    value = 'true' if adult else 'false'
    if re.search(r'(?m)^adult:\s*\S+', text):
        return re.sub(r'(?m)^adult:\s*\S+', f'adult: {value}', text, count=1)
    if text.startswith('---'):
        end = text.find('\n---', 3)
        if end >= 0:
            return text[:end] + f'\nadult: {value}' + text[end:]
    return text


def _parse_chapter_patch_fields(data: dict) -> tuple[int, str, str, bool] | None:
    """Returns (chapter_index, title, body, adult), or None if chapterIndex
    itself was unparseable (caller returns 400 'chapterIndex required')."""
    try:
        chapter_index = int(data.get('chapterIndex', 0))
    except (TypeError, ValueError):
        return None
    title = _clean_adult_prefix(data.get('title') or '')
    body = str(data.get('body') or '').replace('\r\n', '\n').replace('\r', '\n').strip()
    adult = bool(data.get('adult'))
    return chapter_index, title, body, adult


def _build_chapter_response(path: Path, book_id: str, body: str, chapter_index: int) -> ResponseReturnValue:
    books_mod._invalidate_library_cache()
    from db import refresh_output_file
    from core.output_file import sync_excerpt
    refresh_output_file(path)
    sync_excerpt(book_id, body)
    refreshed = books_mod.parse_book(path)
    meta = parse_book_header(path)
    meta['chapterCount'] = len(refreshed)
    meta['chapterAdult'] = [bool(ch.adult) for ch in refreshed]
    if any(meta['chapterAdult']):
        meta['adult'] = True
    return jsonify({'ok': True, 'book': meta, 'chapter': asdict(refreshed[chapter_index])})


def _create_first_chapter(path: Path, book_id: str, chapter_index: int, title: str, body: str, adult: bool) -> ResponseReturnValue:
    """A fresh/empty book has no chapters yet -- a whole new header, contents list and chapter 1 from scratch."""
    if chapter_index != 0:
        return jsonify({'error': 'chapter not found'}), 404
    meta = parse_book_header(path)
    new_heading = _chapter_heading(title, adult)
    header = (
        '---\n'
        f'title: {quote_yaml_value(meta.get("title") or path.stem)}\n'
        f'author: {quote_yaml_value(meta.get("author") or "Unknown")}\n'
        f'adult: {"true" if adult else "false"}\n'
        '---\n\n'
        '[contents]\n'
        f'1. {new_heading}'
    )
    from core.output import backup_existing_file
    backup_existing_file(path)
    book_text.write_doc(path, BookDoc(header, [Chapter.titled(f'1. {new_heading}', f'\n{body}')]))
    from core.patches import upsert_patch
    upsert_patch(book_id, 0, title, title=title, body=body, adult=adult)
    return _build_chapter_response(path, book_id, body, 0)


def _edit_existing_chapter(
    path: Path, book_id: str, chapter_index: int, title: str, body: str, adult: bool,
    doc: BookDoc, current_chapters: list,
) -> ResponseReturnValue:
    if chapter_index < 0 or chapter_index >= len(doc.chapters):
        return jsonify({'error': 'chapter not found'}), 404
    if len(current_chapters) != len(doc.chapters):
        return jsonify({'error': 'chapter parse mismatch'}), 409

    # Capture original title before overwriting (for patch hint)
    original_title = getattr(current_chapters[chapter_index], 'title', '') or ''

    new_heading = _chapter_heading(title, adult)
    doc.chapters[chapter_index] = Chapter.titled(f'{chapter_index + 1}. {new_heading}', f'\n{body}')
    any_adult = adult or any(ch.adult for i, ch in enumerate(current_chapters) if i != chapter_index)
    header = _rewrite_adult_header(doc.header.rstrip(), any_adult)

    def _toc_repl(m):
        num = int(m.group(1))
        if num == chapter_index + 1:
            return f'{num}. {new_heading}'
        return m.group(0)
    doc.header = re.sub(r'(?m)^(\d+)\.\s+.+$', _toc_repl, header)

    from core.output import backup_existing_file
    backup_existing_file(path)
    book_text.write_doc(path, doc)

    # Persist user edit so rebuild/recrawl doesn't wipe it
    from core.patches import upsert_patch
    upsert_patch(book_id, chapter_index, original_title, title=title, body=body, adult=adult)

    return _build_chapter_response(path, book_id, body, chapter_index)


def _edit_thread(book_id: str, chapter_index: int, title: str, body: str) -> ResponseReturnValue:
    """A thread is one chapter: the changed posts and a changed title are kept as overrides (core.thread_edit)."""
    book = build_thread_book_payload(book_id)
    if book is None or chapter_index != 0:
        return jsonify({'error': 'book not found'}), 404
    shown = book['chapters'][0]
    try:
        thread_edit.save_text(book_id, shown['body'], body, shown['tweet_id'])
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    if title != _clean_adult_prefix(shown['title']):
        save_override(book_id, {'title': title})
    books_mod._invalidate_library_cache()
    saved = build_thread_book_payload(book_id)
    return jsonify({'ok': True, 'book': saved['book'], 'chapter': saved['chapters'][0]})


@bp.route('/api/book/chapter', methods=['PATCH'])
def api_book_chapter() -> ResponseReturnValue:
    guard = books_mod._require_admin_for_remote_mutation()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    book_id = data.get('id', '')
    parsed = _parse_chapter_patch_fields(data)
    if parsed is None:
        return jsonify({'error': 'chapterIndex required'}), 400
    chapter_index, title, body, adult = parsed
    if not book_id or not title:
        return jsonify({'error': 'id and title required'}), 400
    if book_id.startswith('threads:'):
        return _edit_thread(book_id, chapter_index, title, body)
    path = books_mod.safe_book_path(book_id)
    if not path:
        return jsonify({'error': 'book not found'}), 404
    doc = book_text.read_doc(path)
    if not doc.chapters:
        return _create_first_chapter(path, book_id, chapter_index, title, body, adult)

    current_chapters = books_mod.parse_book(path)
    return _edit_existing_chapter(path, book_id, chapter_index, title, body, adult, doc, current_chapters)