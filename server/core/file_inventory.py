"""Cached filesystem inventories for repeated maintenance scans."""

from __future__ import annotations

import os
from pathlib import Path


_text_file_cache: dict[Path, tuple[int, int, list[Path]]] = {}


def _dir_signature(path: Path) -> tuple[int, int]:
    try:
        stat = path.stat()
    except OSError:
        return 0, 0
    return stat.st_mtime_ns, stat.st_size


def text_files(path: Path) -> list[Path]:
    """Return sorted direct child .txt files with a cheap per-process cache."""
    path = Path(path)
    if not path.exists():
        return []
    key = path.resolve()
    sig = _dir_signature(key)
    cached = _text_file_cache.get(key)
    if cached and cached[0] == sig[0] and cached[1] == sig[1]:
        return list(cached[2])

    # os.scandir caches DirEntry attributes on Windows — avoids one stat() per file
    # compared to Path.iterdir() which returns bare Path objects requiring extra stat.
    with os.scandir(key) as it:
        files = sorted(
            (Path(e.path) for e in it if e.is_file() and e.name.casefold().endswith(".txt")),
            key=lambda p: p.name.casefold(),
        )
    _text_file_cache[key] = (sig[0], sig[1], files)
    return list(files)
