"""Fast library list/search index backed by library/index.json."""

from __future__ import annotations

import contextlib
import json
import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jamo import h2j

from core.comments import apply_series_comments
from core.chapter_unit import detect_chapter_unit
from core.published_at import earliest_published_at, normalize_published_at
from core.library_constants import classify_content_kind
from core.title_policy import strip_leading_adult_marker
from core.library_index_schema import INDEX_SCHEMA_VERSION, payload_version, schema_is_outdated
from core.library_naming import assign_library_paths, build_library_path
from core import book_meta_store, book_text, first_added
from core.library_store import LibraryEntity, entity_for_id, scan_library_entities, write_text_atomic
from core import pairing_learn
from core.pairing_learn import accepted_spellings, pairings_from_tags
from core.overrides import apply_override, load_override, load_overrides_bulk, register_write_hook
from core.settings import LIBRARY_DIR
from core.title_split import split_title_subtitle


INDEX_PATH = LIBRARY_DIR / "index.json"

_index_cache: dict = {"mtime_ns": None, "items": None}

# Cross-process mutex around index.json's read-modify-write cycle.
#
# Each BookChive Capture extension tab spawns its own native_host.py OS
# process (Chrome's native-messaging model), so two tabs capturing near-
# simultaneously can run batch_update_index_items() at the same time. Without
# this, both processes read index.json before either writes it back, and the
# second write silently drops the first process's upsert -- a lost-update
# race, not just slowness (see devlogs/TODO.md, 2026-08-21 entry). A plain
# threading.Lock() would only protect one process's threads, not the
# separate OS processes native messaging actually spawns, so this uses
# exclusive file creation (os.O_CREAT | os.O_EXCL), which is atomic across
# processes on both Windows and POSIX.
_INDEX_LOCK_TIMEOUT_SECONDS = 10.0
_INDEX_LOCK_STALE_SECONDS = 30.0
_INDEX_LOCK_POLL_SECONDS = 0.05


def _lock_holder(lock_path: Path) -> str:
    """The pid the holder wrote into the lock file, or "unknown" (not written yet / already released)."""
    try:
        return lock_path.read_text(encoding="ascii").strip() or "unknown"
    except OSError:
        return "unknown"


@contextlib.contextmanager
def _index_file_lock(timeout: float = _INDEX_LOCK_TIMEOUT_SECONDS):
    lock_path = INDEX_PATH.with_name(INDEX_PATH.name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    fd = None
    while fd is None:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                age = time.time() - lock_path.stat().st_mtime
            except OSError:
                age = 0.0
            if age > _INDEX_LOCK_STALE_SECONDS:
                # A crashed holder never released this -- steal it rather
                # than waiting out the full timeout.
                lock_path.unlink(missing_ok=True)
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError(f"timed out waiting for index lock: {lock_path} (held by pid {_lock_holder(lock_path)})")
            time.sleep(_INDEX_LOCK_POLL_SECONDS)
    try:
        os.write(fd, str(os.getpid()).encode("ascii"))
        os.close(fd)
        yield
    finally:
        lock_path.unlink(missing_ok=True)


def invalidate_index_cache() -> None:
    _index_cache["mtime_ns"] = None
    _index_cache["items"] = None


def _on_override_write() -> None:
    # Named wrapper (not `register_write_hook(invalidate_index_cache)`
    # directly) so a test's `monkeypatch.setattr(library_index,
    # "invalidate_index_cache", fake)` still takes effect -- this does a
    # fresh lookup of the name in this module's namespace on every call,
    # a direct reference would have frozen in the original function object
    # at registration time and ignored the monkeypatch.
    invalidate_index_cache()


register_write_hook(_on_override_write)


def _is_twitter_source(book: dict) -> bool:
    _src = book.get("source")
    source: dict = _src if isinstance(_src, dict) else {}
    urls = (
        str(source.get("url") or ""),
        str(book.get("source_url") or ""),
        str(book.get("source_type") or ""),
    )
    return any(
        "//x.com" in u or "twitter.com" in u
        for u in urls
    )


def _source_url_from_metadata(data: dict, book: dict) -> str:
    source = book.get("source")
    source_dict: dict = source if isinstance(source, dict) else {}
    candidates = (
        source_dict.get("url"),
        book.get("source_url"),
        book.get("url"),
        data.get("source_url"),
        data.get("url"),
        source if isinstance(source, str) else "",
    )
    for value in candidates:
        text = str(value or "").strip()
        if text:
            return text
    return ""


def _preview_images_from_data(book: dict, data: dict, content_type: str) -> list:
    if content_type != "image":
        return []
    images = book.get("images") or data.get("images") or []
    result = []
    for img in images:
        src = str(img or "").strip()
        if src:
            result.append(src)
            if len(result) == 3:
                break
    return result


def _cover_from_metadata(entity: LibraryEntity, data: dict, book: dict, content_type: str) -> str:
    cover = str(
        book.get("cover")
        or book.get("coverImage")
        or book.get("cover_url")
        or ""
    ).strip()
    if cover:
        return cover
    if content_type != "image":
        return ""
    images = book.get("images") or data.get("images") or []
    if not isinstance(images, list):
        return ""
    for image in images:
        src = str(image or "").strip()
        if src:
            return src
    return ""


_subtitle_registry: dict | None = None

def _get_subtitle_registry() -> dict:
    global _subtitle_registry
    if _subtitle_registry is None:
        from core.fandom_registry import load_registry
        _subtitle_registry = load_registry()
    return _subtitle_registry


def _derive_title_parts(book: dict) -> tuple[str, str]:
    """Return (series_title, subtitle).
    series_title is the display title without the pairing suffix.
    subtitle is the pairing/member name suffix, or empty string.
    """
    stored_sub = str(book.get("subtitle") or "").strip()
    full_title = str(book.get("title") or "").strip()
    if stored_sub:
        # subtitle already known; derive series_title by stripping it
        if full_title.endswith(" " + stored_sub):
            return full_title[: -(len(stored_sub) + 1)].strip(), stored_sub
        return full_title, stored_sub
    if not full_title:
        return "", ""
    return split_title_subtitle(full_title, _get_subtitle_registry())


def _clean_excerpt_text(text: str) -> str:
    """Remove formatting markers from excerpt text (multi-pass to handle nesting)."""
    import re as _re
    from core.link_card import strip_markers
    text = strip_markers(text)
    # Pass 1: strip [bracket] tags first so their content doesn't bleed into bold captures
    text = _re.sub(r'\[[^\]]{1,120}\]', '', text)
    # Pass 2: angle-bracket author notes
    text = _re.sub(r'<[^>]{1,80}>', '', text)
    # Pass 3: bold **text** and italic *text* — keep inner content
    text = _re.sub(r'\*{2,}([^*]*)\*{2,}', r'\1', text)
    text = _re.sub(r'\*([^*\n]{1,80})\*', r'\1', text)
    # Pass 4: remaining orphaned asterisks
    text = _re.sub(r'\*+', '', text)
    return ' '.join(text.split()).strip()


def _excerpt_from_data(data: dict, max_chars: int = 350) -> str:
    """Extract a plain-text excerpt from structured metadata.

    Priority:
      1. data.blurb  — manually written summary
      2. chapters[0].blocks — first chapter body from metadata.json

    output.txt fallback removed: blurb or metadata.json chapters[0] is sufficient.
    """
    blurb = (data.get("blurb") or "").strip()
    if blurb:
        return (blurb[:max_chars].rsplit(" ", 1)[0] if len(blurb) > max_chars else blurb)

    chapters = data.get("chapters") or []
    if chapters:
        ch = chapters[0]
        blocks = ch.get("blocks") or []
        parts: list[str] = []
        total = 0
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if block.get("type") not in ("para", "text"):
                continue
            inlines = block.get("inlines") or []
            text = _clean_excerpt_text("".join(str(i) for i in inlines if isinstance(i, str)))
            if not text:
                continue
            parts.append(text)
            total += len(text)
            if total >= max_chars:
                break
        if parts:
            raw = " ".join(parts)
            return (raw[:max_chars].rsplit(" ", 1)[0] if len(raw) > max_chars else raw).strip()

    return ""


def _excerpt_from_output_txt(path: Path, max_chars: int = 350) -> str:
    """An excerpt of the first chapter's text. Merged-series books embed another YAML block as a chapter body, so a
    chapter that starts with 'title: ' is passed over.
    """
    for chapter in book_text.read_doc(path).chapters:
        chunk = chapter.body.lstrip()
        # Skip chapters whose body is an embedded YAML block (merged-series)
        if chunk.startswith('title: ') or chunk.startswith('title:"'):
            continue
        result = _clean_excerpt_text(chunk[:max_chars * 4])[:max_chars]
        if result:
            return result
    return ""


def _parse_views(book: dict) -> int:
    """Extract integer view count from book metadata.

    Checks book.view_count first, then book.stats.view_count (output.py writes it here).
    Strips commas in case the value was stored as a formatted string.
    """
    raw = book.get("view_count") or (book.get("stats") or {}).get("view_count") or 0
    try:
        return int(str(raw).replace(",", "")) if raw else 0
    except (ValueError, TypeError):
        return 0


def _first_added_at_ms(entity: LibraryEntity, modified_ns: int) -> int:
    """Stable "first added" time (ms epoch) for the "추가순" sort: the value core.first_added stores.
    A book with none yet gets one from its file mtime, stored so it stops moving."""
    existing = first_added.get(entity.id)
    if existing is not None:
        return existing
    fallback_ms = int(modified_ns / 1_000_000) if modified_ns else int(time.time() * 1000)
    first_added.set_if_absent(entity.id, fallback_ms)
    return first_added.get(entity.id) or fallback_ms


def _author_fields(book: dict) -> dict:
    """author/author_handle/author_url/author_bio/authorAvatar, each a plain
    `book.get(key) or default` except authorAvatar (two legacy key spellings)."""
    return {
        "author": book.get("author") or "Unknown",
        "author_handle": book.get("author_handle") or "",
        "author_url": book.get("author_url") or "",
        "author_bio": book.get("author_bio") or "",
        "authorAvatar": book.get("author_avatar") or book.get("authorAvatar") or "",
    }


def _fandom_and_series_fields(book: dict) -> dict:
    """fandom/pairing/series_id/series_name -- independent book.get(...) defaults. A book that states no pairing takes
    the pairing names among its tags (core.pairing_learn); pairingFromTags marks those so fill_tag_pairings may redo them."""
    stated = list(book.get("pairing") or [])
    from_tags = [] if stated else pairings_from_tags(book.get("tags") or [])
    return {
        "fandom": book.get("fandom") or "",
        "pairing": stated or from_tags,
        **({"pairingFromTags": True} if from_tags else {}),
        "series_id": book.get("series_id") or "",
        "series_name": book.get("series_name") or "",
    }


def _counts_and_flags_fields(book: dict, data: dict, entity: LibraryEntity) -> dict:
    """tags/adult/chapterCount/chapterUnit/charCount/imageCount/stats/gallery_name --
    type-coerced counters and flags, each independent of the others.

    consolidated: True when this entity still carries a live
    consolidated.flag (the OLD physical-merge marker, "Retire physical
    series merging" TODO) -- the frontend uses this + chapterCount as a
    BRIDGE "외 N편"-equivalent badge for entries not yet migrated onto
    core.series_registry (design/components/LibraryCards.tsx's
    consolidatedChapterBadge, 2026-09-04). Deliberately temporary: delete
    this field, the frontend badge branch that reads it, and this comment
    together once every consolidated.flag entry has been migrated (see
    that TODO's sub-item 4 for current progress).

    Adding/removing a row field anywhere in this builder? Bump
    core.library_index_schema.INDEX_SCHEMA_VERSION, or existing rows never
    get it (exactly what happened to `consolidated` until 2026-10-01).
    """
    return {
        "tags": list(book.get("tags") or []),
        "adult": bool(book.get("adult")),
        "chapterCount": len(data.get("chapters") or []),
        "chapterUnit": detect_chapter_unit(data.get("chapters") or []),
        "publishedAt": earliest_published_at(data.get("chapters") or []) or normalize_published_at(book.get("published_at")),
        "charCount": int(book.get("char_count") or 0),
        "imageCount": int(book.get("image_count") or data.get("image_count") or 0),
        "stats": dict(book.get("stats") or {}),
        # the reader shows this beside the author: a DC gallery's name, else an ordinary web page's publisher
        "gallery_name": str((book.get("platform_raw") or {}).get("gallery_name")
                            or (book.get("platform_raw") or {}).get("site_name") or ""),
        "consolidated": (entity.root / "consolidated.flag").exists(),
    }


def _resolve_library_path(entity: LibraryEntity, book: dict, data: dict) -> str:
    return (
        book.get("library_path")
        or data.get("library_path")
        or build_library_path({
            "file_id": entity.id,
            "author": book.get("author") or "Unknown",
            "title": book.get("title") or entity.id,
        })
    )


def _resolve_content_and_source_type(book: dict, is_twitter: bool) -> tuple[str, str]:
    """Returns (content_type, source_type). Twitter threads always win both;
    otherwise a legacy 'mixed' content_type is re-classified using the
    unified char/image ratio rule (old indexes may still have 'mixed')."""
    if is_twitter:
        return "thread", "twitter_thread"
    source_type = book.get("source_type") or ""
    stored = book.get("content_type") or "text"
    if stored != "mixed":
        return stored, source_type
    char_count = int(book.get("char_count") or 0)
    image_count = int(book.get("image_count") or 0)
    return classify_content_kind(char_count, image_count), source_type


def _resolve_excerpt(entity: LibraryEntity, data: dict) -> str:
    blurb = str(data.get("blurb") or "").strip()
    if blurb:
        max_chars = 350
        return blurb[:max_chars].rsplit(" ", 1)[0] if len(blurb) > max_chars else blurb
    return _excerpt_from_output_txt(entity.output_path) or _excerpt_from_data(data)


def _resolve_uuid(entity: LibraryEntity) -> str:
    """Stable UUID: DB primary source; raw file fallback for not-yet-processed entries."""
    try:
        from core.identity import get_uuid_for_file_id, get_uuid_from_file
        from core.settings import RAW_DIR
        found = get_uuid_for_file_id(entity.id) or ""
        if found:
            return found
        raw_src = RAW_DIR / f"{entity.id}.txt"
        return get_uuid_from_file(raw_src) or ""
    except Exception:
        return ""


def _mtime_ns(path: Path) -> int:
    try:
        return book_text.stat(path).st_mtime_ns
    except OSError:
        return 0


def _metadata_for_entity(entity: LibraryEntity) -> dict:
    data, meta_ns = book_meta_store.read_with_mtime(entity.id) or ({}, 0)
    _book_raw = data.get("book")
    book: dict = _book_raw if isinstance(_book_raw, dict) else {}
    library_path = _resolve_library_path(entity, book, data)
    library_name = str(library_path).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    author_path = str(library_path).replace("\\", "/").split("/", 1)[0]
    modified_ns = max(_mtime_ns(entity.output_path), meta_ns)
    modified = int(modified_ns / 1_000_000_000) if modified_ns else 0
    first_added_at = _first_added_at_ms(entity, modified_ns)
    is_twitter = _is_twitter_source(book)
    content_type, source_type = _resolve_content_and_source_type(book, is_twitter)
    source_url = _source_url_from_metadata(data, book)
    _raw_title = strip_leading_adult_marker(book.get("title") or "") or entity.id
    _series_title, _subtitle = _derive_title_parts({**book, "title": _raw_title})
    _series_title = _series_title or _raw_title
    cover = _cover_from_metadata(entity, data, book, content_type)
    preview_images = _preview_images_from_data(book, data, content_type)
    excerpt = _resolve_excerpt(entity, data)
    _uuid = _resolve_uuid(entity)

    return {
        "uuid": _uuid,
        "file_id": entity.id,
        "id": entity.id,
        # name removed (= id); fileName constant but kept for query_library_index search
        "fileName": "output.txt",
        "path": str(entity.output_path),
        # libraryPath/library_path/libraryName/authorPath overwritten by assign_library_paths
        "libraryPath": library_path,
        "library_path": library_path,
        "libraryName": library_name,
        "authorPath": author_path,
        "title": _raw_title,
        "series_title": _series_title,
        "subtitle": _subtitle,
        "contentKind": content_type,
        # content_type removed (= contentKind); frontend uses contentKind
        "source_type": source_type,
        "source_url": source_url,
        "cover": cover,
        "previewImages": preview_images,
        "excerpt": excerpt,
        # extra removed (always {}); modifiedNs/updated_at removed (unused)
        "rating": 0,
        "starred": False,
        # bookmarked: apply_override sets this from override files when user has bookmarked
        "modified": modified,
        "firstAddedAt": first_added_at,
        "views": _parse_views(book),
        **_author_fields(book),
        **_fandom_and_series_fields(book),
        **_counts_and_flags_fields(book, data, entity),
    }


def _apply_series_fields(items: list[dict], only_ids: set[str] | None = None) -> None:
    """Set seriesCount/seriesViewCount on every item, in place, using a
    {file_id: views} map built from `items` itself -- the same two-pass
    shape api/library_cache.py::_build_library_rows() already uses at
    request time (views_by_id must come from the FULL item set, including
    members outside whatever subset is being touched, since a series
    total/count needs every member regardless of search/filter scope).

    Persisting these into library/index.json (2026-08-27, devlogs/TODO.md
    "외 N편 badge can never reach production") is what lets the field
    survive into core.cloudflare_sync.push_books()'s payload, which reads
    load_library_index()'s persisted result, not api/library_cache.py's
    per-request enrichment -- previously seriesCount only ever existed in
    that one Flask response, invisible to the D1/Worker production mirror.

    core.series_registry.series_summary_for_file() also filters out stale
    sources (a registered member absorbed elsewhere and no longer a real
    library entry, see the 2026-08-27 series_registry fix) via this exact
    views_by_id map, so a full/incremental index rebuild self-heals a
    previously-inflated seriesCount the same way the live request path
    already does.

    only_ids: when given, recompute just those file ids (plus any row that has
    no persisted series fields yet) and leave every other row's persisted
    values untouched. views_by_id is still built from ALL items, since a
    series total needs every member. The incremental upsert path uses this:
    refreshing ~1.8k rows to upsert one cost ~4s per extension capture.
    """
    from core.series_registry import file_series_index, series_positions, series_summary_for_file

    views_by_id = {
        str(it.get("file_id") or it.get("id") or ""): int(it.get("views") or 0)
        for it in items
    }
    # Story order needs every member's title, so (like views_by_id) it is built
    # from the FULL item set, not just the rows being refreshed.
    titles_by_id = {
        str(it.get("file_id") or it.get("id") or ""): str(it.get("title") or "")
        for it in items
    }
    subtitles_by_id = {
        str(it.get("file_id") or it.get("id") or ""): str(it.get("subtitle") or "")
        for it in items
    }
    # The upload date of every file: the last rule of the story order (no episode number / part marker decides -> the day it was posted).
    dates_by_id = {
        str(it.get("file_id") or it.get("id") or ""): str(it.get("publishedAt") or "")
        for it in items
    }
    # series id -> {file_id: position}: the story order of a series is computed ONCE, not once per member row
    # (a 223-member series re-sorted itself 223 times: ~100k episode-number parses, 4-7 s per series edit).
    positions_of: dict[str, dict[str, int]] = {}
    # The summary (id / live count / total views) is the same for every member of a series: filter its sources once.
    series_of_file = file_series_index()
    summary_of: dict[str, dict | None] = {}
    for item in items:
        file_id = str(item.get("file_id") or item.get("id") or "")
        if (only_ids is not None and file_id not in only_ids
                and "seriesCount" in item and "seriesViewCount" in item
                and "seriesId" in item and "seriesOrder" in item and "seriesTitle" in item):
            continue
        series_key = series_of_file.get(file_id) if file_id else None
        if series_key:
            if series_key not in summary_of:
                summary_of[series_key] = series_summary_for_file(file_id, views_by_id=views_by_id)
            summary = summary_of[series_key]
        else:
            # not in the registry's file index: the function answers None at once (and stays the one place that decides)
            summary = series_summary_for_file(file_id, views_by_id=views_by_id) if file_id else None
        item["seriesCount"] = summary["count"] if summary else 0
        item["seriesViewCount"] = summary.get("totalViews", 0) if summary else 0
        # Persisted too: the Library list collapses a series to one card by
        # seriesId, and mobile only ever sees this persisted payload.
        item["seriesId"] = summary.get("id", "") if summary else ""
        # The series' own title (what the user typed when renaming it): the series card shows this instead of the
        # representative book's title. "" = no real title, the card keeps the book title.
        item["seriesTitle"] = _series_card_title(item["seriesId"])
        # Position inside the series (-1 = not in one): lets the reader order
        # members from the library list alone, with no /api/series/detail call.
        position = None
        series_id = str(summary.get("id") or "") if summary else ""
        if series_id:
            if series_id not in positions_of:
                positions_of[series_id] = series_positions(series_id, views_by_id, titles_by_id, dates_by_id, subtitles_by_id)
            position = positions_of[series_id].get(file_id)
        item["seriesOrder"] = -1 if position is None else position


def _series_card_title(series_id: str) -> str:
    """The registry series' title if it is a real one, else "" (see core.series_titles)."""
    if not series_id:
        return ""
    from core.series_registry import _load_series_shared
    from core.series_titles import is_internal_series_title

    title = str((_load_series_shared(series_id) or {}).get("title") or "").strip()
    return "" if is_internal_series_title(title, series_id) else title


def patch_series_fields(file_ids) -> int:
    """Recompute ONLY the persisted series fields (seriesId / Count / ViewCount / Order / Title) of these rows
    and of the siblings whose count they change -- one index read, one write.

    A series edit (add, remove, reorder, rename, merge, delete) changes no book text, yet it used to go through
    batch_update_index_items + a search-DB upsert per member: rebuilding every member's row from its
    metadata.json and re-indexing every member's body (4.7 s for the index step alone on a 72-member series,
    2026-10-15). Callers pass the members as they were BEFORE a destructive edit so an entry that just left the
    series loses its fields. Row order is untouched. Returns the number of index rows that were recomputed;
    a missing index is left alone (0)."""
    ids = {str(i) for i in file_ids if i}
    if not ids:
        return 0
    with _index_file_lock():
        if not _index_file_present():
            return 0
        data = _read_index_payload_or_raise()
        items = data.get("items", []) if isinstance(data, dict) else []
        present = {str(it.get("file_id") or it.get("id") or "") for it in items}
        wanted = {i for i in _series_affected_ids(ids) | ids if i in present}
        if not wanted:
            return 0
        _apply_series_fields(items, only_ids=wanted)
        payload = {"version": payload_version(data), "updated_at": int(time.time()), "items": items}
        write_text_atomic(INDEX_PATH, json.dumps(payload, ensure_ascii=False, indent=2))
        invalidate_index_cache()
    return len(wanted & present)


def fill_tag_pairings() -> int:
    """Redo the tag-derived pairing of every index row (the accepted pairing names changed): one index read, one write.
    A pairing the book states itself or the user typed (override) is left alone. Returns the number of rows changed."""
    with _index_file_lock():
        if not _index_file_present():
            return 0
        data = _read_index_payload_or_raise()
        items = data.get("items", []) if isinstance(data, dict) else []
        overrides = load_overrides_bulk([str(it.get("file_id") or it.get("id") or "") for it in items])
        accepted = accepted_spellings()
        changed = 0
        for item in items:
            if "pairing" in overrides.get(str(item.get("file_id") or item.get("id") or ""), {}):
                continue
            if item.get("pairing") and not item.get("pairingFromTags"):
                continue
            found = pairings_from_tags(item.get("tags") or [], accepted)
            if found == list(item.get("pairing") or []):
                continue
            item["pairing"] = found
            if found:
                item["pairingFromTags"] = True
            else:
                item.pop("pairingFromTags", None)
            changed += 1
        if changed:
            payload = {"version": payload_version(data), "updated_at": int(time.time()), "items": items}
            write_text_atomic(INDEX_PATH, json.dumps(payload, ensure_ascii=False, indent=2))
            invalidate_index_cache()
    return changed


def learn_pairings() -> int:
    """Learn pairing names from the tags of the whole library, then fill the rows. Returns the number of rows changed."""
    pairing_learn.refresh(load_library_index())
    return fill_tag_pairings()


def _series_affected_ids(touched_ids: set[str]) -> set[str]:
    """touched ids plus every registered member of the series they belong to
    -- the only rows whose seriesCount/totalViews an upsert can change."""
    from core.series_registry import file_series_index

    mapping = file_series_index()
    touched_series = {mapping[i] for i in touched_ids if i in mapping}
    return set(touched_ids) | {f for f, sid in mapping.items() if sid in touched_series}


def _series_affected_by_removal(items: list[dict], removed_ids: set[str]) -> set[str]:
    """Rows whose series fields a removal can change: the siblings of the removed rows, found from
    each REMOVED row's persisted seriesId (the registry no longer maps a trashed book by the time
    this runs). Everything else keeps its persisted values -- recomputing all ~3.8k rows cost
    ~13s per trash (2026-10-14)."""
    removed_series = {
        str(it.get("seriesId") or "")
        for it in items
        if str(it.get("file_id") or it.get("id") or "") in removed_ids
    } - {""}
    if not removed_series:
        return set()
    return {
        str(it.get("file_id") or it.get("id") or "")
        for it in items
        if str(it.get("seriesId") or "") in removed_series
    }


def build_library_index() -> list[dict]:
    items = []
    has_meta = book_meta_store.ids()
    has_text = book_text.library_ids()
    for entity in scan_library_entities():
        if entity.id not in has_meta or entity.id not in has_text:
            continue
        item = _metadata_for_entity(entity)
        item = apply_override(item, load_override(entity.id))
        items.append(item)
    items = assign_library_paths(items)
    _apply_series_fields(items)
    items.sort(key=lambda x: str(x.get("title") or x.get("file_id") or "").casefold())
    return items


def _stamp_library_path(data: dict, file_id: str, library_path: str) -> bool:
    """Make the stored facts name the book's own id and library path. False when they already do (nothing is written)."""
    if not data:
        return False
    _book_raw = data.get("book")
    book: dict = _book_raw if isinstance(_book_raw, dict) else {}
    changed = False
    if data.get("file_id") != file_id:
        data["file_id"] = file_id
        changed = True
    if data.get("library_path") != library_path:
        data["library_path"] = library_path
        changed = True
    if book:
        for key, want in (("id", file_id), ("file_id", file_id), ("library_path", library_path)):
            if book.get(key) != want:
                book[key] = want
                changed = True
    if changed:
        data["book"] = book
    return changed


def _persist_library_paths(items: list[dict]) -> None:
    for item in items:
        file_id = str(item.get("file_id") or item.get("id") or "").strip()
        library_path = str(item.get("libraryPath") or item.get("library_path") or "").strip()
        if not file_id or not library_path:
            continue
        book_meta_store.update(file_id, lambda data, fid=file_id, lp=library_path: _stamp_library_path(data, fid, lp))


def heal_index_if_stale() -> bool:
    """Check index.json for ghost entries (paths that no longer exist) or an
    outdated schema version (core.library_index_schema). If either is found,
    rebuild index.json. Returns True if a rebuild was
    triggered -- the caller is then responsible for also calling
    core.library_search.rebuild_search_db() (deliberately not done here: it
    was the only thing coupling this module to library_search.py, which
    itself imports load_library_index from here at module level).
    """
    if not INDEX_PATH.exists():
        return False
    try:
        data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    except Exception:
        return False
    items = data.get("items") or []
    has_text = book_text.library_ids()
    missing = sum(1 for it in items if not book_text.exists(it.get("path", ""), known_ids=has_text))
    outdated = schema_is_outdated(data)
    if not missing and not outdated:
        # Healthy as far as the rows go; library/ may still hold books the index never got (their post-capture
        # index update lost the lock race). core.index_reconcile owns that check.
        from core.index_reconcile import heal_unindexed_entries
        heal_unindexed_entries()
        return False
    if outdated:
        print(f"[index] schema v{payload_version(data)} < v{INDEX_SCHEMA_VERSION} — rebuilding index")
    if missing:
        print(f"[index] {missing} ghost entries detected — rebuilding index")
    new_items = write_library_index()
    print(f"[index] rebuilt ({len(new_items)} entries)")
    return True


def find_stale_series_rows(items: list[dict]) -> list[str]:
    """Ids of index rows whose persisted seriesId / seriesCount no longer match the series registry.

    The registry is the truth; the persisted fields are a copy the Library list and the phone read. A refresh that
    failed (index lock timeout) leaves the copy wrong, and _apply_series_fields(only_ids=...) skips rows that already
    carry the keys, so nothing else would ever correct it. Expectations come from the same series_summary_for_file()
    the writer uses (a series with fewer than MIN_SERIES_SOURCES live members expects "" / 0), computed once per
    series, so a consistent library costs one dict pass and no index write."""
    from core.series_registry import file_series_index, series_summary_for_file

    series_of_file = file_series_index()
    views_by_id = {str(it.get("file_id") or it.get("id") or ""): int(it.get("views") or 0) for it in items}
    expected_of: dict[str, tuple[str, int]] = {}
    stale: list[str] = []
    for item in items:
        file_id = str(item.get("file_id") or item.get("id") or "")
        series_key = series_of_file.get(file_id) if file_id else None
        if series_key:
            if series_key not in expected_of:
                summary = series_summary_for_file(file_id, views_by_id=views_by_id)
                expected_of[series_key] = (str(summary.get("id", "")), int(summary["count"])) if summary else ("", 0)
            expected = expected_of[series_key]
        else:
            expected = ("", 0)
        if (str(item.get("seriesId") or ""), int(item.get("seriesCount") or 0)) != expected:
            stale.append(file_id)
    return stale


def heal_stale_series_rows() -> int:
    """Recompute the series fields of every row find_stale_series_rows() reports. Returns how many rows were
    recomputed (0 = already consistent, or no index). A lock timeout propagates: the caller logs it and tries again
    on its next pass."""
    if not INDEX_PATH.exists():
        return 0
    try:
        data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    items = data.get("items") if isinstance(data, dict) else None
    stale = find_stale_series_rows(items or [])
    return patch_series_fields(stale) if stale else 0


def patch_index_book(book_id: str, updates: dict | None) -> bool:
    """Surgical patch of one entry in index.json. updates=None removes the entry.
    O(1) — does NOT rescan the library. Use for delete/chapter-count changes."""
    if not INDEX_PATH.exists():
        return False
    try:
        data = json.loads(INDEX_PATH.read_text(encoding='utf-8'))
        items = data.get('items', []) if isinstance(data, dict) else data
        new_items = []
        found = False
        for item in items:
            eid = item.get('file_id') or item.get('id') or ''
            if eid == book_id:
                found = True
                if updates is not None:
                    item.update(updates)
                    new_items.append(item)
                # else: updates=None → drop the entry (book deleted)
            else:
                new_items.append(item)
        if not found:
            return False
        payload = {'version': payload_version(data), 'updated_at': int(time.time()), 'items': new_items}
        write_text_atomic(INDEX_PATH, json.dumps(payload, ensure_ascii=False, indent=2))
        invalidate_index_cache()
        return True
    except Exception:
        return False


_INDEX_READ_ATTEMPTS = 6
_EMPTY_INDEX_MAX_BYTES = 150      # an index with `items: []` is ~65 bytes


def _index_file_present() -> bool:
    """Path.exists() on Windows can be False for a moment while another process replaces the file;
    treating that as "no index yet" once wiped the whole library list (2026-10-14 14:56)."""
    for _ in range(4):
        if INDEX_PATH.exists():
            return True
        time.sleep(0.15)
    return False


def _library_looks_populated(min_entities: int = 50) -> bool:
    # The folder that holds the index (== LIBRARY_DIR in production): judged from INDEX_PATH itself so a test or
    # tool that points INDEX_PATH elsewhere is not compared against the real library.
    try:
        seen = 0
        for child in INDEX_PATH.parent.iterdir():
            if child.is_dir() and book_text.exists(child / "output.txt"):
                seen += 1
                if seen >= min_entities:
                    return True
    except OSError:
        return False
    return False


def _index_file_has_rows() -> bool:
    try:
        return INDEX_PATH.stat().st_size > _EMPTY_INDEX_MAX_BYTES
    except OSError:
        return False


def _read_index_payload_or_raise() -> Any:
    """Parsed index.json. Another process replacing the file makes a read fail for a moment
    (PermissionError / WinError 32), so retry; if it stays unreadable raise instead of letting
    a read-modify-write caller save an empty index over the real one."""
    last: Exception | None = None
    for attempt in range(_INDEX_READ_ATTEMPTS):
        try:
            return json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            last = exc
            time.sleep(0.2 * (attempt + 1))
    raise RuntimeError(f"index.json is unreadable, refusing to overwrite it: {last}")


def batch_update_index_items(
    remove_ids: list[str] | None = None,
    upsert_ids: list[str] | None = None,
) -> dict:
    """Remove and/or upsert several entities in a single index.json round-trip.

    Equivalent to calling remove_index_item()/upsert_index_item() once per id,
    but reads+parses+sorts+writes index.json exactly once no matter how many
    ids are touched. Operations like consolidate (merge) used to pay one full
    index.json read-modify-write per absorbed entry — see DEVLOG [Cleaning P6].

    Returns {"removed": set of remove_ids actually found & dropped,
             "upserted": {file_id: item_or_None}} — item is None when the
    entity's output.txt/metadata.json is missing or unreadable.
    """
    remove_ids = list(remove_ids or [])
    upsert_ids = list(upsert_ids or [])
    if not remove_ids and not upsert_ids:
        return {"removed": set(), "upserted": {}}

    def item_id(it: dict) -> str:
        return it.get("file_id") or it.get("id") or ""

    with _index_file_lock():
        items: list[dict] = []
        # A MISSING file starts a fresh index (first run). An existing but unreadable one must
        # never be treated as empty: the write below would replace the whole library list with
        # this call's one remove/upsert (2026-10-14: index.json became 65 bytes, 3,600 rows gone).
        version = INDEX_SCHEMA_VERSION
        if _index_file_present():
            data = _read_index_payload_or_raise()
            items = data.get("items", []) if isinstance(data, dict) else []
            version = payload_version(data)
        elif _library_looks_populated():
            raise RuntimeError("index.json is missing but library/ holds books; run `manage.py sync-index` instead of starting a new index")

        rows_read = len(items)
        drop_ids = set(remove_ids) | set(upsert_ids)  # upserted ids get replaced, not duplicated
        affected_by_removal = _series_affected_by_removal(items, set(remove_ids)) if remove_ids else set()
        present_ids = {item_id(it) for it in items}
        removed = set(remove_ids) & present_ids
        items = [it for it in items if item_id(it) not in drop_ids]

        upserted: dict[str, dict | None] = {}
        for file_id in upsert_ids:
            entity = entity_for_id(file_id)
            if not book_text.exists(entity.output_path) or not book_meta_store.exists(file_id):
                upserted[file_id] = None
                continue
            try:
                item = apply_override(_metadata_for_entity(entity), load_override(file_id))
            except Exception:
                upserted[file_id] = None
                continue
            items.append(item)
            upserted[file_id] = item

        # Refresh seriesCount/seriesViewCount for every item, not just the
        # upserted ones -- a series' aggregate can change even for members
        # this call didn't touch directly (e.g. upserting one member after
        # its own view count changed affects every sibling's total). Cheap:
        # this function already does a full read+write of the whole index
        # regardless. Mutates in place, so `upserted`'s dict references
        # (the same objects, not copies) pick up the new fields too.
        # Only the touched series are refreshed (see _apply_series_fields): the upserted
        # ids' series via the registry, and the series of every REMOVED row via that
        # row's persisted seriesId (_series_affected_by_removal) -- the registry no
        # longer maps a trashed book. A full `sync-index` still heals everything.
        _apply_series_fields(items, only_ids=_series_affected_ids(set(upsert_ids)) | affected_by_removal)
        items.sort(key=lambda x: str(x.get("title") or x.get("file_id") or "").casefold())

        LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
        removed_every_row = bool(removed) and len(removed) == rows_read
        if not items and not removed_every_row and _index_file_has_rows():
            raise RuntimeError("refusing to replace a populated index.json with an empty one")
        payload = {"version": version, "updated_at": int(time.time()), "items": items}
        write_text_atomic(INDEX_PATH, json.dumps(payload, ensure_ascii=False, indent=2))
        invalidate_index_cache()

    return {"removed": removed, "upserted": upserted}


def upsert_index_item(file_id: str) -> dict | None:
    """Build the index entry for one entity and upsert it into index.json.

    Much faster than write_library_index() for single-file imports — reads only
    this entity's metadata.json instead of rescanning all 900+ entities.
    Returns the item dict on success, None on failure.
    """
    return batch_update_index_items(upsert_ids=[file_id])["upserted"][file_id]


def remove_index_item(file_id: str) -> bool:
    """Remove a single entity from index.json without a full rebuild.

    Returns True if the item was found and removed, False otherwise.
    Used after trash operations so refreshLibrary() does not re-surface the entry.
    """
    if not INDEX_PATH.exists():
        return False
    return file_id in batch_update_index_items(remove_ids=[file_id])["removed"]


def write_library_index(items: list[dict] | None = None) -> list[dict]:
    LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    assigned_items = assign_library_paths(items if items is not None else build_library_index())
    _persist_library_paths(assigned_items)
    payload = {
        "version": INDEX_SCHEMA_VERSION,
        "updated_at": int(time.time()),
        "items": assigned_items,
    }
    write_text_atomic(INDEX_PATH, json.dumps(payload, ensure_ascii=False, indent=2))
    invalidate_index_cache()
    return list(payload["items"])  # type: ignore[call-overload]


def load_library_index() -> list[dict]:
    try:
        mtime_ns = INDEX_PATH.stat().st_mtime_ns
    except OSError:
        return []
    if _index_cache["items"] is not None and _index_cache["mtime_ns"] == mtime_ns:
        return [dict(item) for item in _index_cache["items"]]
    try:
        data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        items = []
    valid_items = [item for item in items if isinstance(item, dict)]
    file_ids = [item.get("file_id") or item.get("id") or "" for item in valid_items]
    overrides = load_overrides_bulk(file_ids)
    merged = [
        apply_override(dict(item), overrides.get(fid, {}))
        for item, fid in zip(valid_items, file_ids)
    ]
    merged = assign_library_paths(merged)
    from core.series_registry import file_series_index
    apply_series_comments(merged, file_series_index())       # the comments belong to the series: every reader gets them resolved
    _index_cache["mtime_ns"] = mtime_ns
    _index_cache["items"] = [dict(item) for item in merged]
    return merged


_SEARCH_TOKEN_SPLIT_RE = re.compile(r"[\s,]+")
_WHITESPACE_RE = re.compile(r"\s+")


def _search_tokens(q_key: str) -> list[str]:
    return [t for t in _SEARCH_TOKEN_SPLIT_RE.split(q_key) if t]


def _search_haystacks(item: dict, mode: str) -> list[str]:
    """Casefolded field set to search, per `mode` -- shared by the exact and
    fuzzy matchers below so the two never drift on which fields a mode
    covers (Anti-Spaghetti Rule 3, shared-policy single source).

    mode values:
      'all'        — file_id + fileName + title + author + fandom + tags + pairing
      'title'      — title + author
      'title_only' — title only
      'tag'        — tags + pairing only
      'author'     — author only
    """
    tags = [str(t) for t in item.get("tags") or []]
    pairing = [str(t) for t in item.get("pairing") or []]
    title = str(item.get("title") or "").casefold()
    author = str(item.get("author") or "").casefold()
    tags_cf = [t.casefold() for t in tags]
    # The "19" chip is drawn from the adult flag, not from a stored tag (no book carries a literal "19" tag), so it is also
    # something a search can match: clicking the chip searches for it.
    if item.get("adult") and "19" not in tags_cf:
        tags_cf.append("19")
    pairing_cf = [p.casefold() for p in pairing]

    if mode == "title":
        return [title, author]
    if mode == "title_only":
        return [title]
    if mode == "tag":
        return tags_cf + pairing_cf
    if mode == "author":
        return [author]
    return [  # 'all'
        str(item.get("file_id") or "").casefold(),
        str(item.get("fileName") or "").casefold(),
        title,
        author,
        str(item.get("fandom") or "").casefold(),
        *tags_cf,
        *pairing_cf,
    ]


def matches_search_query(item: dict, q_key: str, mode: str = "all") -> bool:
    """True if `item` matches an already-casefolded `q_key` under `mode`.

    Shared by query_library_index() (regular library items) and
    api/library_cache.py's thread-collection injection -- the latter used to
    append every thread to every search result completely unconditionally,
    never calling this check at all, so a title-scoped search still showed
    every unrelated thread in the library regardless of the query (see
    DEVLOG [Search P0]). Thread items have the same title/author/tags/
    fandom/pairing shape (tags/pairing/fandom just always empty), so this
    works unmodified for both.

    `q_key` is split on whitespace/commas into tokens; every token must be
    found as a substring SOMEWHERE in the mode's field set (not necessarily
    the same field) -- typing several title fragments as one query (e.g.
    "한 달 도서관 가는 이야기" or comma-separated) used to fail
    entirely because the whole query string was checked as one opaque
    substring, even though each fragment alone matched fine (see DEVLOG).
    This does not add typo tolerance -- each token is still an exact
    substring check. See matches_search_query_fuzzy() for the typo-tolerant
    sibling, meant to run only as a fallback when this returns no results
    at all.
    """
    if not q_key:
        return True
    tokens = _search_tokens(q_key)
    if not tokens:
        return True
    haystacks = _search_haystacks(item, mode)
    # A token also matches the field with its whitespace removed: uploaded files keep their uploader's spacing
    # ("푸른 고래 트위스트", "별의지도"), and the user types it either way (2026-10-15).
    squeezed = [_WHITESPACE_RE.sub("", h) for h in haystacks]
    return all(
        any(token in h for h in haystacks) or any(token in sq for sq in squeezed)
        for token in tokens
    )


# Tokens shorter than this (in jamo count, not syllable count) are never
# fuzzed -- a 1-2 syllable query is too ambiguous to safely edit-distance
# match (it would land within threshold of almost anything short). Exact
# match still works fine for short queries; only the fuzzy fallback declines
# to guess on them.
_FUZZY_MIN_JAMO_LEN = 4


def _jamo_key(s: str) -> str:
    """Decompose Hangul syllables into individual jamo (initial/medial/final
    consonants and vowels) for edit-distance comparison -- a plain
    syllable-level Levenshtein distance treats a 1-jamo difference (e.g. a
    single vowel swap, ㅐ vs ㅔ) the same as swapping the whole syllable for
    something unrelated, which makes a sane distance threshold impossible to
    tune. Non-Hangul characters (ASCII, digits, punctuation) pass through
    h2j() unchanged, so mixed-language fields degrade gracefully."""
    return h2j(s)


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[-1]


def _fuzzy_token_in_haystack(token: str, haystack: str) -> bool:
    token_j = _jamo_key(token)
    if len(token_j) < _FUZZY_MIN_JAMO_LEN:
        return False
    # Roughly 1 allowed jamo-edit per 4 jamo of query length -- covers a
    # single vowel/consonant swap or a dropped syllable (2 jamo) on typical
    # title-length tokens without being loose enough to match unrelated words.
    threshold = max(1, len(token_j) // 4)
    for word in haystack.split():
        word_j = _jamo_key(word)
        if abs(len(word_j) - len(token_j)) > threshold:
            continue  # cheap length-based prune before the O(n*m) DP
        if _levenshtein(token_j, word_j) <= threshold:
            return True
    return False


def matches_search_query_fuzzy(item: dict, q_key: str, mode: str = "all") -> bool:
    """Typo-tolerant sibling of matches_search_query() -- jamo-level edit
    distance instead of an exact substring check. Meant to run ONLY as a
    fallback when matches_search_query() finds nothing at all for a query
    (see query_library_index()) -- never as the default path, since a fuzzy
    scan of the whole library on every keystroke would be a real perf cost
    the exact substring check doesn't have. Same multi-token AND semantics
    and mode scoping as matches_search_query() (shares _search_haystacks()).
    """
    if not q_key:
        return True
    tokens = _search_tokens(q_key)
    if not tokens:
        return True
    haystacks = _search_haystacks(item, mode)
    return all(any(_fuzzy_token_in_haystack(token, h) for h in haystacks) for token in tokens)


# The casefolded field set (and its whitespace-squeezed twin) of every index item, per mode, built once per loaded index
# instead of once per item per query (about 0.8 s of a 1.7 s new-query build on 9,600 items). Keyed by the identity and
# length of the cached index list, so any reload (a new list object) starts over.
_haystack_memo: dict = {"key": None, "by_mode": {}}


def _precomputed_haystacks(mode: str) -> list[tuple[list[str], list[str]]] | None:
    items = _index_cache["items"]
    if items is None:
        return None
    key = (id(items), len(items))
    if _haystack_memo["key"] != key:
        _haystack_memo["key"] = key
        _haystack_memo["by_mode"] = {}
    by_mode = _haystack_memo["by_mode"]
    if mode not in by_mode:
        built = []
        for item in items:
            hays = _search_haystacks(item, mode)
            built.append((hays, [_WHITESPACE_RE.sub("", h) for h in hays]))
        by_mode[mode] = built
    return by_mode[mode]


def _token_hits(tokens: list[str], hays: list[str], squeezed: list[str]) -> bool:
    return all(any(t in h for h in hays) or any(t in sq for sq in squeezed) for t in tokens)


# Fuzzy matching, same idea: every item's words as jamo strings, per mode, built once per loaded index (decomposing the
# whole library into jamo on every zero-result keystroke cost 1.5 s).
_jamo_memo: dict = {"key": None, "by_mode": {}}


def _precomputed_jamo_words(mode: str) -> list[list[str]] | None:
    items = _index_cache["items"]
    if items is None:
        return None
    key = (id(items), len(items))
    if _jamo_memo["key"] != key:
        _jamo_memo["key"] = key
        _jamo_memo["by_mode"] = {}
    by_mode = _jamo_memo["by_mode"]
    if mode not in by_mode:
        by_mode[mode] = [
            list({_jamo_key(word) for hay in _search_haystacks(item, mode) for word in hay.split()})
            for item in items
        ]
    return by_mode[mode]


def fuzzy_can_match(q_key: str) -> bool:
    """False when no item can fuzzy-match `q_key`: a token under _FUZZY_MIN_JAMO_LEN jamo is never fuzzed, and every token must match."""
    tokens = _search_tokens(q_key)
    return bool(tokens) and all(len(_jamo_key(t)) >= _FUZZY_MIN_JAMO_LEN for t in tokens)


def _within_distance(a: str, b: str, limit: int) -> bool:
    """`_levenshtein(a, b) <= limit`, giving up as soon as a whole DP row is over the limit."""
    if abs(len(a) - len(b)) > limit:
        return False
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + (0 if ca == cb else 1))
        if min(curr) > limit:
            return False
        prev = curr
    return prev[-1] <= limit


def _fuzzy_index_matcher(q_key: str, words_by_item: list[list[str]]) -> Callable[[int], bool]:
    """Each token is compared with every DISTINCT word of the library once (not once per item that repeats it)."""
    token_js = [_jamo_key(t) for t in _search_tokens(q_key)]
    distinct = set().union(*words_by_item) if words_by_item else set()
    close_words = [
        {w for w in distinct if _within_distance(tj, w, max(1, len(tj) // 4))}
        for tj in token_js
    ]
    return lambda index: all(not close.isdisjoint(words_by_item[index]) for close in close_words)


def _filter_library_items(
    items: list[dict], q_key: str, tag_key: str, fandom_key: str, pairing_key: str, mode: str,
    match_fn: Callable[[dict, str, str], bool],
    index_match: Callable[[int], bool] | None = None,
) -> list[dict]:
    result = []
    for index, item in enumerate(items):
        if index_match is not None:
            if not index_match(index):
                continue
        elif not match_fn(item, q_key, mode):
            continue
        tags = [str(t) for t in item.get("tags") or []]
        pairing = [str(p) for p in item.get("pairing") or []]
        row_fandom = str(item.get("fandom") or "").casefold()
        if tag_key and tag_key != "all" and tag_key not in [t.casefold() for t in tags]:
            continue
        if fandom_key and fandom_key not in row_fandom:
            continue
        if pairing_key and pairing_key not in [p.casefold() for p in pairing]:
            continue
        result.append(dict(item))
    return result


def query_library_index(
    q: str = "",
    tag: str = "",
    fandom: str = "",
    pairing: str = "",
    mode: str = "all",
    fuzzy: bool = False,
) -> list[dict]:
    """Search the library index.

    mode values:
      'all'     — title + author + tag + fandom + pairing (default)
      'title'   — title + author only
      'tag'     — tags + pairing only
      'author'  — author only

    `pairing`, like `tag`, is an exact array-membership filter (not a
    substring match like `fandom`) -- a pairing badge click should show
    exactly the books tagged with that pairing, not every book whose
    pairing/fandom name happens to contain it as a substring. Independent
    of `mode`: `mode` only scopes the free-text `q` haystack search, `tag`/
    `fandom`/`pairing` always filter on their own dedicated fields.

    `fuzzy=True` uses matches_search_query_fuzzy() (jamo-level typo
    tolerance) instead of the default exact substring check -- this function
    does NOT auto-retry with fuzzy on its own zero-result case, since
    api/library_cache.py's caller also needs to retry its separate
    thread-collection pass in the same all-or-nothing decision (both regular
    books and threads should either both be exact-matched or both be
    fuzzy-matched, never a mix -- see _compute_library_records()).
    """
    q_key = str(q or "").strip().casefold()
    tag_key = str(tag or "").strip().casefold()
    fandom_key = str(fandom or "").strip().casefold()
    pairing_key = str(pairing or "").strip().casefold()
    match_fn = matches_search_query_fuzzy if fuzzy else matches_search_query
    items = load_library_index()
    index_match = _index_matcher(q_key, mode, fuzzy, len(items))
    return _filter_library_items(items, q_key, tag_key, fandom_key, pairing_key, mode, match_fn, index_match)


def _index_matcher(q_key: str, mode: str, fuzzy: bool, count: int) -> Callable[[int], bool] | None:
    """The precomputed matcher for the loaded index, or None to fall back to the per-item matcher (no query, no tokens, no cache)."""
    tokens = _search_tokens(q_key) if q_key else []
    if not tokens:
        return None
    if fuzzy:
        if not fuzzy_can_match(q_key):
            return lambda _index: False
        words = _precomputed_jamo_words(mode)
        return _fuzzy_index_matcher(q_key, words) if words is not None and len(words) == count else None
    hays = _precomputed_haystacks(mode)
    if hays is None or len(hays) != count:
        return None
    return lambda index: _token_hits(tokens, hays[index][0], hays[index][1])
