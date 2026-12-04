"""Low-level library-entity facts with no dependency on library_store,
library_index, or trash_ops -- so those modules (and raw_metadata,
book_metadata) can share them without importing each other.

Split out of core/library_store.py and core/trash_ops.py (see
devlogs/TODO.md, circular-import cluster A) because each of these was a
single constant or small self-contained function that dragged its whole
owning module into an import cycle for callers that only needed this
one fact.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from core.settings import TRASH_DIR


# Chars-per-image threshold: below this the work is classified as image-primary.
# A typical illustrated novel has >1000 chars/image; manhwa/webtoon is <50.
_IMAGE_CHAR_RATIO = 100


def classify_content_kind(char_count: int, image_count: int) -> str:
    """Classify based on real chars (media markers already stripped).
    image: has images AND avg chars/image < 100 (visual-primary works).
    text:  everything else (novels with occasional illustrations included).

    Split out of core/book_metadata.py (see devlogs/TODO.md, circular-import
    cluster A remainder) -- core/library_index.py only needed this one
    self-contained fact but had to deferred-import the whole of
    book_metadata.py to get it, forming book_metadata -> library_resolver ->
    library_index -> book_metadata.
    """
    if image_count and char_count / image_count < _IMAGE_CHAR_RATIO:
        return 'image'
    if image_count and char_count == 0:
        return 'image'
    return 'text'

STABLE_PREFIXES = ("postype_", "twitter_", "tw_", "dc_", "joara_", "lezhin_",
                   "kakuyomu_", "asianfanfics_", "naver_", "tistory_", "egloos_", "brunch_",
                   "web_", "manual_", "local_", "misc_")


def is_stable_file_id(file_id: str) -> bool:
    """Return True if file_id follows the platform_sourceid_hash convention.

    A strict prefix allowlist -- use for "should this id be migrated?"
    warnings, NOT as a hard write gate (a legit id with a new/unusual
    prefix would be wrongly rejected). For that, see is_wellformed_file_id().
    """
    fid = str(file_id or "")
    return any(fid.startswith(p) for p in STABLE_PREFIXES)


_WELLFORMED_FILE_ID_RE = re.compile(r"^[A-Za-z0-9][\w.:+~@-]*$", re.ASCII)


def is_wellformed_file_id(file_id: str) -> bool:
    """Return True if file_id is a plausible id *token* -- ASCII, no
    whitespace, no leading bracket, no path separators.

    Deliberately looser than is_stable_file_id(): any id-shaped string
    passes, only the shapes that have actually leaked into books.file_id /
    output_files.id fail -- a Korean title with an 8-hex tail (non-ASCII
    stem) and an "[author] title" display string (leading '[', spaces).
    Used as the hard write gate in core.identity.db_register() and
    db.mark_pending_for_file() so a garbage identity / placeholder row
    can't be created (see devlogs/DEVLOG-2026-09.md).
    """
    s = str(file_id or "").strip()
    if not s or len(s) > 200 or not s.isascii():
        return False
    return bool(_WELLFORMED_FILE_ID_RE.match(s))


_EXCLUDED_PATH: Path = TRASH_DIR / "excluded.json"


def _load_excluded_raw() -> dict[str, str]:
    try:
        if _EXCLUDED_PATH.exists():
            data: dict[str, str] = json.loads(_EXCLUDED_PATH.read_text(encoding="utf-8"))
            return data
    except Exception:
        pass
    return {}


def load_excluded_ids() -> set[str]:
    """Return the set of book_ids that must never be rebuilt."""
    return set(_load_excluded_raw().keys())
