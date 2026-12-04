"""Deterministic human-readable names for generated library entries.

The physical library entity is still anchored by file_id.  These helpers
produce display paths that can be stored in metadata/indexes without depending
on the current filesystem state.
"""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import PurePosixPath
from typing import Iterable


FORBIDDEN_FS_CHARS_RE = re.compile(r'[\\/:*?"<>|]')
WHITESPACE_RE = re.compile(r"\s+")
MAX_COMPONENT_LEN = 96


def normalize_library_component(value: object, fallback: str = "unknown") -> str:
    """Return a filesystem-safe, deterministic display component."""
    text = str(value or "").strip()
    if not text:
        text = fallback
    text = text.replace("_", " ").replace("+", " ")
    text = FORBIDDEN_FS_CHARS_RE.sub("", text)
    text = WHITESPACE_RE.sub(" ", text).strip(" .")
    text = text.casefold()
    if not text:
        text = fallback
    return text[:MAX_COMPONENT_LEN].rstrip(" .") or fallback


def collision_suffix(file_id: str) -> str:
    """Stable suffix used when two different file_ids share one display path."""
    key = str(file_id or "unknown").strip()
    match = re.search(r"([0-9a-f]{10,})$", key, flags=re.IGNORECASE)
    if match:
        return match.group(1)[:6].casefold()
    return key[:6] or "unknown"


def _author_and_name(meta: dict) -> tuple[str, str]:
    """The two path components of a book: the author folder and ``author - title`` (the one place that builds them)."""
    file_id = str(meta.get("file_id") or meta.get("id") or "").strip()
    author = normalize_library_component(meta.get("author"), "unknown")
    title = normalize_library_component(meta.get("title") or file_id, file_id or "untitled")
    return author, f"{author} - {title}"


def build_library_path(meta: dict, *, with_suffix: bool = False) -> str:
    """Build ``author/author - title`` as a stable display path."""
    meta = meta or {}
    author, name = _author_and_name(meta)
    if with_suffix:
        name = f"{name} [{collision_suffix(str(meta.get('file_id') or meta.get('id') or '').strip())}]"
    return PurePosixPath(author, name).as_posix()


def assign_library_paths(items: Iterable[dict]) -> list[dict]:
    """Attach collision-safe libraryPath/libraryName/authorPath to rows.

    Collision detection is based only on item metadata, not existing folders.
    Rebuilding the same input therefore produces the same paths every time.

    Plain string joins, one normalisation per row: this runs for every book on each cold library load (~6,000 rows) and the
    old version built ~24,000 PurePosixPath objects for it (4-8 s). A component never holds "/" or a lone ".", so
    "author/name" is exactly what PurePosixPath(author, name).as_posix() returned.
    """
    rows = [dict(item) for item in items]
    components = [_author_and_name(row) for row in rows]
    counts: dict[str, int] = defaultdict(int)
    for author, name in components:
        counts[f"{author}/{name}".casefold()] += 1

    for item, (author, name) in zip(rows, components):
        if counts[f"{author}/{name}".casefold()] > 1:
            file_id = str(item.get("file_id") or item.get("id") or "").strip()
            name = f"{name} [{collision_suffix(file_id)}]"
        path = f"{author}/{name}"
        item["authorPath"] = author
        item["libraryName"] = name
        item["libraryPath"] = path
        item["library_path"] = path
    return rows
