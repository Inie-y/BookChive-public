"""Delete operations on chapters and books.

Responsibilities:
  - splice_chapter()               : a book without one of its chapters
  - patch_metadata_chapter_count() : update chapterCount in metadata.json without re-parsing
  - remove_chapter_from_raw()      : remove a chapter block from the raw source file
  - purge_book_from_indexes()      : remove a book from SQLite, index.json, and FTS

Explicitly NOT here:
  - HTTP routing (api/trash.py)
  - Full pipeline rebuild (core/output.py / build_output_text)
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from core import book_meta_store, book_text
from core.book_doc import RULE, BookDoc, Chapter

_NUM_PREFIX_RE    = re.compile(r'^(\d+[.．])\s*')
_TOC_BLOCK_RE     = re.compile(r'\[(?:contents|목차)\][^\[]*', re.DOTALL)


def splice_chapter(
    out_path: Path,
    chapter_idx: int,
) -> tuple[str | None, int, BookDoc | None]:
    """The book without the chapter at chapter_idx, the rest renumbered. Nothing is written.

    No tag processing, no full pipeline rebuild — purely structural.

    Returns:
        (removed_title, remaining_count, new_book)
        On failure: (None, chapter_count_or_0, None)
    """
    doc = book_text.read_doc(out_path)
    chapters = list(doc.chapters)
    if chapter_idx < 0 or chapter_idx >= len(chapters):
        return None, len(chapters), None

    first_line = chapters.pop(chapter_idx).heading.strip()
    m = _NUM_PREFIX_RE.match(first_line)
    removed_title = first_line[m.end():].strip() if m else first_line

    # Renumber remaining chapters (replace leading "N." in the heading only)
    renumbered: list[Chapter] = []
    for i, chapter in enumerate(chapters, 1):
        heading = chapter.heading.strip()
        m2 = _NUM_PREFIX_RE.match(heading)
        renumbered.append(Chapter(f'{i}. {heading[m2.end():]}' if m2 else heading, chapter.body))

    # Rebuild [contents] block in header
    header = doc.header
    new_toc = '[contents]\n' + '\n'.join(chapter.heading for chapter in renumbered)
    if _TOC_BLOCK_RE.search(header):
        header = _TOC_BLOCK_RE.sub(lambda _: new_toc + '\n', header, count=1)

    return removed_title, len(renumbered), BookDoc(header.rstrip(), renumbered)


_METADATA_CHAPTER_ID_RE = re.compile(r'^output:\d+$')


def patch_metadata_chapter_count(lib_path: Path, chapter_count: int, removed_index: int | None = None) -> None:
    """Surgically update chapterCount in metadata.json.

    Avoids re-parsing output.txt (no mobile_reader import, no I/O beyond the JSON file).

    removed_index (0-based, optional): when a single chapter was just spliced
    out of output.txt (splice_chapter()), the SAME index must also be removed
    from metadata.json's own 'chapters': [...] array -- mobile_reader.
    load_book_detail() prefers that cached array over re-parsing output.txt,
    so leaving it stale means the reader keeps serving the deleted chapter's
    title/body forever even though output.txt and book.chapterCount are both
    already correct (found 2026-08-03 repairing devlogs/TODO.md [Bug][대형] --
    confirmed live: /api/book kept returning the deleted chapter). Remaining
    entries' 'id'/'order' fields are renumbered to stay consistent with
    splice_chapter()'s own "N." renumbering of output.txt, but only when they
    already look like the plain output:N / int-N shape this pipeline writes --
    an unrecognized shape is left as-is rather than guessed at.
    """
    def patch(meta: dict) -> None:
        book = meta.get('book') or {}
        book['chapterCount'] = chapter_count
        book['modified'] = int(time.time())
        meta['book'] = book

        chapters = meta.get('chapters')
        if removed_index is not None and isinstance(chapters, list) and 0 <= removed_index < len(chapters):
            del chapters[removed_index]
            for i, ch in enumerate(chapters):
                if not isinstance(ch, dict):
                    continue
                if isinstance(ch.get('id'), str) and _METADATA_CHAPTER_ID_RE.match(ch['id']):
                    ch['id'] = f'output:{i + 1}'
                if isinstance(ch.get('order'), int):
                    ch['order'] = i + 1
            meta['chapters'] = chapters

    try:
        book_meta_store.update(lib_path.name, patch)
    except Exception as exc:
        from core.logs import log_sync_failure
        log_sync_failure(lib_path.name, 'stored facts chapterCount patch', exc)


def remove_chapter_from_raw(raw_path: Path, chapter_title: str) -> bool:
    """Remove the matching chapter block from the raw source file.

    Matches by title (stripped of leading number prefix -- accepts both
    "N. Title" and "N Title", since real raw/*.txt files use the former,
    matching output.txt's own numbering convention; "N Title" alone used to
    be the only accepted shape, so this silently never matched a real raw
    file and always returned False). Returns True if a block was removed and
    the file was rewritten.

    If MORE THAN ONE block shares the exact same title (reprints, "번외"/
    "후기" reused across chapters, or a leaked-header chapter that happens
    to share its title with the real chapter next to it -- see
    manual_aaaaaaaaaaaaaaaa in devlogs/DEVLOG-2026-08.md), this refuses to
    delete anything rather than guess which one was meant and silently
    remove all of them -- callers already treat a False return as "raw
    untouched", so failing safe here needs no caller-side changes.
    """
    text = raw_path.read_text(encoding='utf-8')
    parts = text.split(RULE)                      # a raw file is one text
    match_indexes = []
    for i, part in enumerate(parts):
        stripped = part.strip()
        if not stripped:
            continue
        m = re.match(r'^\d+[.．]?\s+(.+?)(?:\n|$)', stripped)
        title_in_block = m.group(1).strip() if m else ''
        if title_in_block == chapter_title:
            match_indexes.append(i)

    if len(match_indexes) > 1:
        try:
            from core.logs import write_log
            write_log(
                [f'{raw_path}: {len(match_indexes)} blocks share title {chapter_title!r} -- refused to delete, raw left untouched'],
                log_name='ambiguous_chapter_delete.log',
            )
        except Exception:
            pass
        return False

    if not match_indexes:
        return False

    del parts[match_indexes[0]]
    raw_path.write_text(RULE.join(parts), encoding='utf-8')
    return True


def purge_book_from_indexes(book_id: str) -> dict:
    """Remove a book from SQLite output_files, index.json, and FTS search index.

    Uses surgical patch — does NOT rescan the full library.
    Safe to call even if the book is already absent from some indexes.
    Never raises — this runs after a delete/trash operation has already
    committed, so a failure here must not fail the whole request.

    Returns {'db': bool, 'index': bool, 'search': bool}. Any False also gets
    appended to logs/purge_failures.log — previously all three failures were
    silently swallowed with no signal anywhere, letting a deleted book keep
    showing up in DB-backed listings, index.json, or search results with no
    trace of why. See DEVLOG workflow audit finding #6.
    """
    from core.db_paths import resolve_bookchive_db_path, output_files_id_variants
    from core.logs import write_log

    result = {'db': False, 'index': False, 'search': False}
    failures: list[str] = []

    try:
        import sqlite3
        db_path = resolve_bookchive_db_path()
        if db_path.exists():
            con = sqlite3.connect(str(db_path))
            con.execute(
                'DELETE FROM output_files WHERE id=? OR id=? OR id=?',
                output_files_id_variants(book_id),
            )
            con.commit()
            con.close()
        result['db'] = True
    except Exception as exc:
        failures.append(f'{book_id}: sqlite output_files delete failed: {exc}')

    try:
        from core.library_index import patch_index_book
        patch_index_book(book_id, None)
        result['index'] = True
    except Exception as exc:
        failures.append(f'{book_id}: index.json patch failed: {exc}')

    try:
        from core.library_search import delete_search_document
        delete_search_document(book_id)
        result['search'] = True
    except Exception as exc:
        failures.append(f'{book_id}: search index delete failed: {exc}')

    if failures:
        try:
            write_log(failures, log_name='purge_failures.log')
        except Exception:
            pass

    return result
