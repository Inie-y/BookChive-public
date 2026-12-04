"""User-deleted source URL blocklist.

Deleted books should not reappear during recrawl-all just because their source
URL still exists in a links file or gets re-expanded from a channel page.
"""
from __future__ import annotations

import threading
from pathlib import Path

from core.done_index import url_canonical
from core.library_store import write_text_atomic
from core.settings import BLOCKED_URLS, LINKS_ALL, LINKS_MERGE, LINKS_PLAIN, LINKS_SPLIT
from core.text_patterns import URL_RE as _URL_RE

_lock = threading.Lock()
_cache: set[str] | None = None
_cache_mtime: float | None = None


def _load_unlocked() -> set[str]:
    global _cache, _cache_mtime
    try:
        mtime = BLOCKED_URLS.stat().st_mtime if BLOCKED_URLS.exists() else -1.0
    except OSError:
        mtime = -1.0
    if _cache is None or _cache_mtime != mtime:
        if BLOCKED_URLS.exists():
            _cache = {
                line.strip()
                for line in BLOCKED_URLS.read_text(encoding="utf-8", errors="ignore").splitlines()
                if line.strip()
            }
        else:
            _cache = set()
        _cache_mtime = mtime
    return _cache


def load_blocked_urls() -> set[str]:
    with _lock:
        return set(_load_unlocked())


def is_blocked_url(url: str) -> bool:
    raw = str(url or "").strip()
    if not raw:
        return False
    blocked = load_blocked_urls()
    key = url_canonical(raw)
    return raw in blocked or key in blocked


def filter_blocked_urls(urls: list, skipped: list | None = None) -> list:
    kept = []
    for url in urls or []:
        if is_blocked_url(str(url)):
            if skipped is not None:
                skipped.append(str(url))
            print(f"[skip blocked] {url}")
            continue
        kept.append(url)
    return kept


def remove_blocked_urls(urls: list[str]) -> int:
    """Unblock URLs (e.g. on restore-from-trash, where the user has just
    explicitly signaled "I want this back"). Returns the number of
    canonical keys actually removed. See devlogs/DEVLOG-2026-08.md for why
    this counterpart didn't exist before: add_blocked_urls() previously ran
    on soft-trash (recoverable, 30-day retention) too, permanently blocking
    a URL from ever being recrawled with no way to undo it short of editing
    this file by hand."""
    global _cache_mtime
    keys = {
        url_canonical(str(url or "").strip())
        for url in urls
        if str(url or "").strip().startswith(("http://", "https://"))
    }
    keys.discard("")
    if not keys:
        return 0
    with _lock:
        existing = _load_unlocked()
        to_remove = keys & existing
        if not to_remove:
            return 0
        existing -= to_remove
        BLOCKED_URLS.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(BLOCKED_URLS, "\n".join(sorted(existing)) + ("\n" if existing else ""))
        try:
            _cache_mtime = BLOCKED_URLS.stat().st_mtime if BLOCKED_URLS.exists() else None
        except OSError:
            _cache_mtime = None
        return len(to_remove)


def add_blocked_urls(urls: list[str]) -> int:
    global _cache_mtime
    keys = [
        url_canonical(str(url or "").strip())
        for url in urls
        if str(url or "").strip().startswith(("http://", "https://"))
    ]
    keys = [key for key in keys if key]
    if not keys:
        return 0
    BLOCKED_URLS.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        existing = _load_unlocked()
        new = [key for key in keys if key not in existing]
        if not new:
            return 0
        with BLOCKED_URLS.open("a", encoding="utf-8") as f:
            for key in new:
                f.write(key + "\n")
        existing.update(new)
        try:
            _cache_mtime = BLOCKED_URLS.stat().st_mtime
        except OSError:
            _cache_mtime = None
        return len(new)


def remove_blocked_from_link_files(urls: list[str], paths: list[Path] | None = None) -> int:
    keys = {url_canonical(str(url or "").strip()) for url in urls if str(url or "").strip()}
    keys.update(str(url or "").strip() for url in urls if str(url or "").strip())
    keys.discard("")
    if not keys:
        return 0
    total_removed = 0
    for path in paths or [LINKS_PLAIN, LINKS_MERGE, LINKS_SPLIT, LINKS_ALL]:
        if not path.exists():
            continue
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        keep = []
        removed = 0
        for line in lines:
            found = [m.rstrip(").,;]") for m in _URL_RE.findall(line)]
            if found and any(url_canonical(url) in keys or url in keys for url in found):
                removed += 1
                continue
            keep.append(line)
        if removed:
            write_text_atomic(path, "\n".join(keep) + ("\n" if keep else ""))
            total_removed += removed
    return total_removed
