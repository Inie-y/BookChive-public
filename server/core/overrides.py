"""Persistent user override layer for generated BookChive data."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core.comments import canonical_comment_fields
from core.settings import OVERRIDES_DIR


# core.library_index needs to know whenever an override is written (its
# index cache goes stale), but this module must not import core.library_index
# to reach it -- library_index already imports apply_override/load_override
# from here at module level, and the reverse import used to make this a
# circular import (devlogs/TODO.md [Cleaning] "core/*.py 함수 내부 지연 import로
# 인한 순환 참조"). A hook registry lets library_index subscribe itself
# instead, so this module never needs to know it exists.
_write_hooks: list[Callable[[], None]] = []


def register_write_hook(fn: Callable[[], None]) -> None:
    _write_hooks.append(fn)


def _notify_write() -> None:
    for hook in _write_hooks:
        try:
            hook()
        except Exception:
            pass


ALLOWED_KEYS = {
    "thread_edits",   # {post id: text} -- what the user rewrote in a saved thread (core.thread_edit)
    "author",
    "title",
    "subtitle",     # user-set subtitle shown below the title
    "adult",
    "rating",
    "rating_at",    # ms timestamp of the last rating write (set by save_override); picks the latest of a series' legacy ratings
    "bookmarked",
    "tags",
    "fandom",       # fanfic source fandom
    "pairing",      # list of pairing strings
    "highlights",
    "bookmarks",
    "notes",
    "text_patch",   # list of {chapter, original, fixed} corrections
    "comments",     # the series' comments (한줄평): [{id, text, createdAt}], see core.comments; the old `memo` string is migrated on read
    "series_id",   # user-confirmed series grouping (overrides fuzzy clustering)
    "series_name",  # display title for user-confirmed series grouping
    "view_count",   # user-corrected view count (integer)
    "date",         # user-set publication date in YYYY.MM.DD format
    "source",       # original crawl URL override
}

_MERGE_IGNORED_PATH   = OVERRIDES_DIR / "merge_suggestions_ignored.json"
_MERGE_IGNORED_MEMBERS_PATH = OVERRIDES_DIR / "merge_suggestions_ignored_members.json"


def load_merge_ignored() -> set[str]:
    """Return the set of group_keys the user has chosen to ignore."""
    if not _MERGE_IGNORED_PATH.exists():
        return set()
    try:
        data = json.loads(_MERGE_IGNORED_PATH.read_text(encoding="utf-8"))
        return set(data) if isinstance(data, list) else set()
    except Exception:
        return set()


def load_merge_ignored_members() -> dict[str, set[str]]:
    """{group_key: the file_ids the group had when it was ignored}. A key without an entry here (ignored before
    this existed) is ignored whatever it holds; a key WITH one comes back as soon as the group gains a file."""
    if not _MERGE_IGNORED_MEMBERS_PATH.exists():
        return {}
    try:
        data = json.loads(_MERGE_IGNORED_MEMBERS_PATH.read_text(encoding="utf-8"))
        return {str(k): {str(i) for i in v} for k, v in data.items()} if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_merge_ignored_members(members: dict[str, set[str]]) -> None:
    _MERGE_IGNORED_MEMBERS_PATH.parent.mkdir(parents=True, exist_ok=True)
    _MERGE_IGNORED_MEMBERS_PATH.write_text(
        json.dumps({k: sorted(v) for k, v in sorted(members.items())}, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def save_merge_ignored(keys: set[str]) -> None:
    _MERGE_IGNORED_PATH.parent.mkdir(parents=True, exist_ok=True)
    _MERGE_IGNORED_PATH.write_text(
        json.dumps(sorted(keys), ensure_ascii=False, indent=2), encoding="utf-8"
    )


def safe_file_id(file_id: str) -> str:
    value = str(file_id or "").strip()
    value = value.replace("\\", "/").rsplit("/", 1)[-1]
    return re.sub(r"[^A-Za-z0-9가-힣._%+~ -]+", "_", value).strip() or "unknown"


def override_path(file_id: str) -> Path:
    return OVERRIDES_DIR / f"{safe_file_id(file_id)}.json"


def load_override(file_id: str) -> dict:
    path = override_path(file_id)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def load_overrides_bulk(file_ids: list[str]) -> dict[str, dict]:
    """Load overrides for many IDs with a single directory scan.

    Replaces 2000+ path.exists() calls (one per book) with one glob().
    """
    if not OVERRIDES_DIR.exists():
        return {}
    if len(file_ids) <= _BULK_DIRECT_MAX_IDS:
        # A few ids (a search's matched threads): open those files directly. Globbing the whole directory (3,600 entries)
        # to find them cost 0.2 s on every new search query.
        wanted = [(file_id, OVERRIDES_DIR / f"{safe_file_id(file_id)}.json") for file_id in file_ids]
    else:
        existing = {p.stem: p for p in OVERRIDES_DIR.glob("*.json")}
        wanted = [(file_id, existing[safe_file_id(file_id)]) for file_id in file_ids if safe_file_id(file_id) in existing]

    def read(entry: tuple[str, Path]) -> tuple[str, dict | None]:
        file_id, path = entry
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return file_id, None                      # a missing, unreadable or broken file is skipped, as before
        return file_id, data if isinstance(data, dict) else None

    # A cold read waits on the disk once per file (~3,150 files = 6 s one after another on this disk): a few threads
    # overlap those waits, the same measure core/series_registry.py uses for the series files.
    if len(wanted) >= _BULK_PARALLEL_MIN_FILES:
        with ThreadPoolExecutor(max_workers=_BULK_PARALLEL_WORKERS) as pool:
            loaded = list(pool.map(read, wanted))
    else:
        loaded = [read(entry) for entry in wanted]
    return {file_id: data for file_id, data in loaded if data is not None}


_BULK_DIRECT_MAX_IDS = 64
_BULK_PARALLEL_MIN_FILES = 24
_BULK_PARALLEL_WORKERS = 8


def list_override_ids() -> list[str]:
    """Return the original book_id for every override file.

    safe_file_id() is a one-way sanitize (e.g. "threads:h:1" -> "threads_h_1"),
    so the filename stem alone cannot be trusted for ids containing characters
    it strips. Prefer the "id" field written by _atomic_write_json() and fall
    back to the stem only for files saved before that field existed.
    """
    if not OVERRIDES_DIR.exists():
        return []
    result = []
    for path in OVERRIDES_DIR.glob("*.json"):
        original_id = None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                original_id = data.get("id")
        except Exception:
            pass
        result.append(str(original_id) if original_id else path.stem)
    return sorted(result, key=str.casefold)


def _atomic_write_json(path: Path, data: dict, file_id: str | None = None) -> None:
    from core.library_store import write_text_atomic      # it imports back into this module's users
    payload = dict(data)
    payload["updated_at"] = int(time.time() * 1000)
    if file_id is not None:
        # safe_file_id() is a one-way sanitize (e.g. "threads:h:1" -> "threads_h_1")
        # -- list_override_ids() needs the original id back to answer lookups
        # keyed by book_id, so every write refreshes it here.
        payload["id"] = file_id
    write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2))


def save_override(file_id: str, changes: dict) -> dict:
    existing = load_override(file_id)
    clean_changes = {
        key: value
        for key, value in canonical_comment_fields(changes or {}).items()   # a legacy `memo` is stored as ONE comment
        if key in ALLOWED_KEYS and value is not None
    }
    if "rating" in clean_changes and "rating_at" not in clean_changes:
        clean_changes["rating_at"] = int(time.time() * 1000)
    merged = {**existing, **clean_changes}
    if "comments" in clean_changes:
        merged.pop("memo", None)             # one source of truth: a stale memo must not outlive the list that replaced it
    _atomic_write_json(override_path(file_id), merged, file_id)
    _notify_write()
    return merged


def remove_override_key(file_id: str, key: str) -> dict:
    data = load_override(file_id)
    data.pop(str(key or ""), None)
    _atomic_write_json(override_path(file_id), data, file_id)
    _notify_write()
    return data


def _recompute_title_parts(meta: dict) -> None:
    title = str(meta.get("title") or "").strip()
    if not title:
        return

    subtitle = str(meta.get("subtitle") or "").strip()
    if subtitle and title.endswith(" " + subtitle):
        meta["series_title"] = title[: -(len(subtitle) + 1)].strip()
        return

    meta["series_title"] = title


def apply_override(auto_meta: dict, override: dict) -> dict:
    result = dict(auto_meta or {})
    override_dict = dict(override or {})
    for key, value in override_dict.items():
        if key == "updated_at":
            continue
        if value is not None:
            result[key] = value

    if "title" in override_dict or "subtitle" in override_dict:
        _recompute_title_parts(result)

    if "bookmarked" in result:
        result["starred"] = bool(result.get("bookmarked"))
    return result


def annotation_data(file_id: str) -> dict:
    data = load_override(file_id)
    return {
        "bookmarks": list(data.get("bookmarks") or []),
        "highlights": list(data.get("highlights") or []),
        "notes": list(data.get("notes") or []),
    }


def all_annotations() -> dict[str, dict]:
    """{book id: {bookmarks, highlights, notes}} for every override file that holds at least one annotation.

    Each file is read ONCE. The reader state used to ask list_override_ids() (opens every file for its "id") and then
    annotation_data() per id (opens it again): ~2,900 reads for ~1,450 files, 1-2 s on this disk, repeated for every
    reader-state request. The id is the file's "id" field, else its name; ids come back in list_override_ids() order."""
    if not OVERRIDES_DIR.exists():
        return {}

    def read(path: Path) -> tuple[str, dict] | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None                                # an unreadable file holds no usable annotation
        if not isinstance(data, dict):
            return None
        annotations = {
            "bookmarks": list(data.get("bookmarks") or []),
            "highlights": list(data.get("highlights") or []),
            "notes": list(data.get("notes") or []),
        }
        if not (annotations["bookmarks"] or annotations["highlights"] or annotations["notes"]):
            return None
        return str(data.get("id") or path.stem), annotations

    paths = list(OVERRIDES_DIR.glob("*.json"))
    if len(paths) >= _BULK_PARALLEL_MIN_FILES:
        with ThreadPoolExecutor(max_workers=_BULK_PARALLEL_WORKERS) as pool:
            found = list(pool.map(read, paths))
    else:
        found = [read(path) for path in paths]
    return dict(sorted((entry for entry in found if entry), key=lambda entry: entry[0].casefold()))


def save_annotations(file_id: str, annotations: dict) -> dict:
    return save_override(file_id, {
        "bookmarks": list((annotations or {}).get("bookmarks") or []),
        "highlights": list((annotations or {}).get("highlights") or []),
        "notes": list((annotations or {}).get("notes") or []),
    })


def add_highlight(file_id: str, highlight: dict) -> dict:
    data = load_override(file_id)
    items = list(data.get("highlights") or [])
    items.append(dict(highlight or {}))
    return save_override(file_id, {"highlights": items})


def toggle_bookmark(file_id: str) -> dict:
    data = load_override(file_id)
    return save_override(file_id, {"bookmarked": not bool(data.get("bookmarked"))})


# ─── text_patch helpers ───────────────────────────────────────────────────────

def add_text_patch(file_id: str, chapter: int | None, original: str, fixed: str) -> dict:
    """Append or update a single text correction.

    Same (chapter, original) deduplicates — updating the fix, not appending again.
    chapter=None means the patch applies across all chapters.
    """
    original = str(original or "").strip()
    if not original:
        raise ValueError("original text must not be empty")
    data = load_override(file_id)
    patches = list(data.get("text_patch") or [])
    patches = [
        p for p in patches
        if not (p.get("chapter") == chapter and p.get("original") == original)
    ]
    patches.append({
        "chapter": chapter,
        "original": original,
        "fixed": str(fixed or ""),
        "created_at": int(time.time() * 1000),
    })
    return save_override(file_id, {"text_patch": patches})


def remove_text_patch(file_id: str, original: str, chapter: int | None = None) -> dict:
    """Remove a correction by its original text (and optional chapter scope)."""
    data = load_override(file_id)
    patches = list(data.get("text_patch") or [])
    if chapter is None:
        patches = [p for p in patches if p.get("original") != original]
    else:
        patches = [
            p for p in patches
            if not (p.get("chapter") == chapter and p.get("original") == original)
        ]
    return save_override(file_id, {"text_patch": patches})
