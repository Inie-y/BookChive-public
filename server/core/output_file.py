"""
Single boundary for output.txt downstream sync.
Each function has exactly one responsibility.
"""

from __future__ import annotations

import json
import re
import time

from core.link_card import strip_markers


def sync_excerpt(book_id: str, body: str, max_chars: int = 350) -> None:
    """Patch only the excerpt field in index.json directly from chapter body text.

    Body is already in memory when saving — no write_book_metadata chain needed.
    Silently skips if index.json is missing (first run or rebuild in progress).
    """
    from core.library_index import INDEX_PATH, invalidate_index_cache
    from core.library_store import write_text_atomic

    excerpt = _extract_excerpt(body, max_chars)
    if not excerpt or not INDEX_PATH.exists():
        return

    try:
        data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    except Exception:
        return

    items = data.get("items", []) if isinstance(data, dict) else []
    for item in items:
        if (item.get("file_id") or item.get("id") or "") == book_id:
            item["excerpt"] = excerpt
            break

    payload = {"version": data.get("version", 1), "updated_at": int(time.time()), "items": items}
    write_text_atomic(INDEX_PATH, json.dumps(payload, ensure_ascii=False, indent=2))
    invalidate_index_cache()


def _extract_excerpt(text: str, max_chars: int) -> str:
    """Clean and truncate body text to excerpt length."""
    t = re.sub(r'\[[^\]]*\]', '', strip_markers(text))
    t = re.sub(r'\*\*([^*]+)\*\*', r'\1', t)
    t = re.sub(r'\*([^*]+)\*', r'\1', t)
    t = ' '.join(t.split()).strip()
    if not t:
        return ''
    return (t[:max_chars].rsplit(' ', 1)[0] if len(t) > max_chars else t)
