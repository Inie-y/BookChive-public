"""Reader progress and state normalisation helpers.

Extracted from api/shared.py. Import these from api.shared for backward compatibility.
"""
import time
from typing import Any

from mobile_reader import load_state as reader_load_state
from core.logs import log_sync_failure
from core.recent_reads import MAX_RECENT_READS, merge_recent_reads, recent_read_ms as _recent_read_ms  # noqa: F401 -- re-exported
from core.overrides import all_annotations, annotation_data, list_override_ids  # noqa: F401 -- the last two stay importable from here

_MAX_RECENT_READS = MAX_RECENT_READS


def _base_reader_state(data: dict[str, Any] | None = None) -> dict[str, Any]:
    """The stored reader state, normalised, WITHOUT the annotations of all books (see _normalise_reader_state).

    Enough for everything that reads progress (readChapters / current / recentReads / tweaks). Opening one book asks only
    for this: the annotation aggregation reads every override file."""
    state = reader_load_state()
    posted_recent_reads = None
    if isinstance(data, dict) and isinstance(data.get('recentReads'), list):
        posted_recent_reads = data['recentReads']
    stored_recent_reads = state.get('recentReads') if isinstance(state.get('recentReads'), list) else []
    if isinstance(data, dict):
        state.update(data)
        if isinstance(data.get('tweaks'), dict):
            state['tweaksAt'] = int(time.time())     # the phone's older tweaks must not beat this change (cloudflare_sync._merge_state)
    if not isinstance(state.get('readChapters'), dict):
        state['readChapters'] = {}
    if not isinstance(state.get('annotations'), dict):
        state['annotations'] = {}
    if posted_recent_reads is not None:
        state['recentReads'] = merge_recent_reads(stored_recent_reads, posted_recent_reads)
    elif not isinstance(state.get('recentReads'), list):
        state['recentReads'] = []
    else:
        state['recentReads'] = state['recentReads'][:_MAX_RECENT_READS]
    if not isinstance(state.get('current'), dict):
        state['current'] = None
    elif state['current']:
        cur = state['current']
        if 'book_id' not in cur and cur.get('id'):
            cur['book_id'] = cur.get('id')
        if 'chapter' not in cur and 'chapterIndex' in cur:
            cur['chapter'] = cur.get('chapterIndex')
        try:
            cur['chapter'] = max(0, int(cur.get('chapter') or 0))
        except (TypeError, ValueError):
            cur['chapter'] = 0
    if not isinstance(state.get('tweaks'), dict):
        state['tweaks'] = {}
    return state


def _normalise_reader_state(data: dict[str, Any] | None = None) -> dict[str, Any]:
    """The full reader state: _base_reader_state() plus the annotations of every book that has some."""
    state = _base_reader_state(data)
    try:
        state['annotations'].update(all_annotations())
    except Exception as exc:
        log_sync_failure('(all books)', 'annotation aggregation for reader state', exc)
    return state


def _book_progress(
    book_id: str,
    total: int = 0,
    state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    state = _base_reader_state() if state is None else state
    read = state.get('readChapters', {}).get(book_id, [])
    if not isinstance(read, list):
        read = []
    read_count = len({int(x) for x in read if isinstance(x, int) or str(x).isdigit()})
    current = state.get('current') or {}
    chapter = 0
    if current.get('book_id') == book_id:
        chapter = int(current.get('chapter') or 0)
    pct = (read_count / total) if total else 0
    return {
        'book_id': book_id,
        'chapter': chapter,
        'total': total,
        'read': read_count,
        'pct': round(max(0, min(1, pct)), 4),
        'finished': bool(total and read_count >= total),
    }
