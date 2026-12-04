"""Highlights, notes and bookmarks live and die with their book: set aside on trash, back on restore, gone on purge."""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

KINDS = ("bookmarks", "highlights", "notes")
Entries = list[tuple[str, dict[str, Any]]]


def stash_path(day_dir: Path, book_id: str) -> Path:
    return day_dir / f"{book_id.replace(':', '_')}.annotations.json"


def _entries(data: dict[str, list[dict[str, Any]]]) -> Entries:
    return [(kind, entry) for kind in KINDS for entry in data.get(kind, [])]


def _clear(book_id: str) -> None:
    from core.overrides import save_override

    save_override(book_id, {kind: [] for kind in KINDS})


def stash(book_id: str, day_dir: Path) -> Entries:
    """Move the book's annotations into the trash folder (written before they are cleared)."""
    from core.overrides import annotation_data

    data = annotation_data(book_id)
    entries = _entries(data)
    if entries:
        stash_path(day_dir, book_id).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        _clear(book_id)
    return entries


def restore(book_id: str, day_dir: Path) -> Entries:
    """Put the stashed annotations back (ids already present are kept as they are)."""
    from core.overrides import annotation_data, save_override

    path = stash_path(day_dir, book_id)
    if not path.exists():
        return []
    saved = json.loads(path.read_text(encoding="utf-8"))
    current = annotation_data(book_id)
    merged: dict[str, list[dict[str, Any]]] = {}
    restored: Entries = []
    for kind in KINDS:
        have = {e.get("id") for e in current[kind]}
        back = [e for e in saved.get(kind, []) if e.get("id") not in have]
        merged[kind] = current[kind] + back
        restored += [(kind, e) for e in back]
    save_override(book_id, merged)
    path.unlink()
    return restored


def drop(book_id: str) -> Entries:
    """Permanent delete: the annotations go with the book."""
    from core.overrides import annotation_data

    entries = _entries(annotation_data(book_id))
    if entries:
        _clear(book_id)
    return entries


def push_to_cloud(book_id: str, entries: Entries, deleted: bool, wait: bool = False) -> None:
    """Mirror to the phone's D1 (tombstones when `deleted`); best effort, one worker thread."""
    if not entries:
        return

    def run() -> None:
        import cloudflare_sync

        for kind, entry in entries:
            cloudflare_sync.push_annotation(book_id, kind, entry, deleted=deleted, wait=True)

    if wait:
        run()
    else:
        threading.Thread(target=run, daemon=True).start()
