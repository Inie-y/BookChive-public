"""On-disk store of Korean chapter translations (data/translations/<book>.json).

A translation belongs to the exact source text it was made from: it carries that text's hash, and a chapter whose text has
changed since (a recrawl, an edit) is no longer served, so the reader never shows a translation of different words. The
file also holds the book's glossary, which the next chapter's translation starts from.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from pathlib import Path
from typing import Any

from core.gemini_translate import merge_glossary
from core.settings import TRANSLATIONS_DIR


_lock = threading.RLock()           # several episodes are translated at once: every read-modify-write of a book's file takes this


def source_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _path(book_id: str) -> Path:
    readable = re.sub(r"[^\w.-]+", "_", book_id)[:60]
    return TRANSLATIONS_DIR / f"{readable}-{hashlib.sha1(book_id.encode('utf-8', 'surrogatepass')).hexdigest()[:8]}.json"


def _load(book_id: str) -> dict[str, Any]:
    try:
        data = json.loads(_path(book_id).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def glossary(book_id: str) -> list[dict[str, str]]:
    items = _load(book_id).get("glossary")
    return [g for g in items if isinstance(g, dict) and g.get("src") and g.get("ko")] if isinstance(items, list) else []


def get(book_id: str, chapter: int, text: str) -> dict[str, Any] | None:
    """The stored translation of `chapter` if it was made from exactly `text`, else None."""
    entry = (_load(book_id).get("chapters") or {}).get(str(chapter))
    if not isinstance(entry, dict) or entry.get("source_hash") != source_hash(text) or not isinstance(entry.get("lines"), list):
        return None
    return entry


def put(book_id: str, chapter: int, text: str, lines: list[str], terms: list[dict[str, str]], *, model: str, skipped: int = 0) -> None:
    with _lock:
        data = _load(book_id)
        data["book_id"] = book_id
        data["glossary"] = merge_glossary(glossary(book_id), terms)       # what other episodes added meanwhile stays
        chapters: dict[str, Any] = data["chapters"] if isinstance(data.get("chapters"), dict) else {}
        chapters[str(chapter)] = {"source_hash": source_hash(text), "lines": lines, "model": model, "skipped": skipped, "at": int(time.time())}
        data["chapters"] = chapters
        _write(book_id, data)


def _write(book_id: str, data: dict[str, Any]) -> None:
    path = _path(book_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def put_glossary(book_id: str, terms: list[dict[str, str]]) -> None:
    with _lock:
        data = _load(book_id)
        data["book_id"] = book_id
        data["glossary"] = merge_glossary(glossary(book_id), terms)
        _write(book_id, data)


def get_meta(book_id: str, key: str) -> Any:
    """A small per-book value kept beside the chapters (the Korean title of a whole work, ...)."""
    meta = _load(book_id).get("meta")
    return meta.get(key) if isinstance(meta, dict) else None


def put_meta(book_id: str, key: str, value: Any) -> None:
    with _lock:
        data = _load(book_id)
        data["book_id"] = book_id
        meta: dict[str, Any] = data["meta"] if isinstance(data.get("meta"), dict) else {}
        meta[key] = value
        data["meta"] = meta
        _write(book_id, data)
