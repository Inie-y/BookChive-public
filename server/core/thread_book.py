"""Twitter thread books as cloud-syncable units.

A thread is a virtual book (id `threads:<handle>:<root_id>`): built per request from
data/raw/*.thread.txt, never part of library/index.json. This module is the one place that
turns a thread group into the `{book, chapters}` JSON the reader route serves, so the local
route (api/books.py) and the R2 push (cloudflare_sync.py) cannot drift apart.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, replace
from pathlib import Path

from core import thread_edit


def _text_patches(book_id: str) -> list[dict]:
    """FixSheet corrections for chapter 0 -- the only chapter a thread has."""
    from core.overrides import load_override
    return [p for p in (load_override(book_id).get('text_patch') or []) if p.get('chapter') in (None, 0)]


def build_thread_book_payload(book_id: str) -> dict | None:
    """`{book, chapters}` for one thread id, or None when the id is not a live thread.

    Same JSON GET /api/book?id=threads:... answers (minus the per-device `progress`, which the
    route adds). text_patch corrections are applied here: nothing else ever reads them back
    into a thread's text.
    """
    from mobile_reader import find_thread_group, parse_single_thread, parse_thread_book_id, thread_header_for_group
    parsed = parse_thread_book_id(book_id)
    group = find_thread_group(*parsed) if parsed else None
    if group is None:
        return None
    chapter = parse_single_thread(group)
    if chapter is None:
        return None
    patches = _text_patches(book_id)
    edits = thread_edit.edits_of(book_id)
    if patches or edits:
        body, written = thread_edit.apply(chapter.body, chapter.tweet_id, edits), chapter.original
        for p in patches:
            wrong = str(p.get('original') or '')
            if wrong:
                body = body.replace(wrong, str(p.get('fixed') or ''))
                written = written.replace(wrong, str(p.get('fixed') or ''))
        chapter = replace(chapter, body=body, original=written, blocks=[])
    meta = thread_header_for_group(group, chapter)
    meta.update(thread_edit.meta_overrides(book_id))
    chapter = replace(chapter, title=meta.get('title') or chapter.title)
    chapters = [asdict(chapter)]
    meta['chapterCount'] = len(chapters)
    meta['chapterAdult'] = [bool(chapter.adult)]
    return {'book': meta, 'chapters': chapters}


def thread_fingerprint(group, book_id: str) -> str:
    """Identity of a thread's current content for the R2 manifest: every file of the group
    (a re-crawl rewrites one of several) plus its text patches."""
    parts = []
    for p in group.paths:
        st = Path(p).stat()
        parts.append(f'{Path(p).name}:{st.st_mtime_ns}:{st.st_size}')
    parts.append(json.dumps(_text_patches(book_id), sort_keys=True, ensure_ascii=False))
    changed = {**thread_edit.meta_overrides(book_id), 'posts': thread_edit.edits_of(book_id)}
    if any(changed.values()):                    # unchanged threads keep the fingerprint they were uploaded with
        parts.append(json.dumps(changed, sort_keys=True, ensure_ascii=False))
    return hashlib.sha1('|'.join(parts).encode('utf-8')).hexdigest()


def list_thread_book_ids() -> list[tuple[str, object]]:
    """[(book_id, group)] for every thread on disk."""
    from mobile_reader import list_thread_groups, thread_book_id
    return [(thread_book_id(g.handle, g.root_id), g) for g in list_thread_groups()]
