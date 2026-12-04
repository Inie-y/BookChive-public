"""File writer boundary for BookChive pipeline output.

This module owns the legacy file-save path used after pipeline processing.
It intentionally preserves the existing behavior and delegates helper logic
back to text_extractor while the monolith is being split.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

_log = logging.getLogger(__name__)


@dataclass
class WriteGroupResult:
    path: Path
    count: int
    warnings: list[str]
    char_count: int
    post_task_errors: list[str] = field(default_factory=list)


def normalize_paragraphs(text: str) -> str:
    """Normalize reader-facing library text without touching raw source files."""
    lines = str(text or "").replace("\r\n", "\n").replace("\r", "\n").splitlines()
    cleaned: list[str] = []
    blank_count = 0

    for line in lines:
        line = line.rstrip()
        if not line.strip():
            blank_count += 1
            if blank_count <= 2:
                cleaned.append("")
            continue

        blank_count = 0
        if not re.match(r"\s*(?:\[/?(?:box|박스)\]|\[(?:image|삽화):|---|\* \* \*|#{1,6}\s)", line):
            line = re.sub(r"^\s{2,}", "", line)
        cleaned.append(line)

    return "\n".join(cleaned).strip() + "\n"


def _normalize_items_for_output(items: Iterable[dict]) -> list[dict]:
    normalized = []
    for item in items or []:
        copied = dict(item or {})
        copied["body"] = normalize_paragraphs(copied.get("body", "")).rstrip()
        normalized.append(copied)
    return normalized


def write_output_group(items: Iterable[dict], outpath: Path) -> WriteGroupResult:
    from core.done_index import _append_done_urls
    from core.logs import write_missing_log, write_warning_coordinate_log
    from core.output import _invalidate_parse_cache, backup_existing_file, verify_result
    from core.output_render import build_output_text
    from core.enrich import update_tag_memory_for_items

    items = _normalize_items_for_output(items)

    # Auto-detect fandom/pairing for items that have none set.
    # Only injects on 'high' confidence (direct name match in title) to avoid false positives.
    # The result is written into the first item so build_output_text picks it up via
    # collect_fandom_for_toc / collect_pairing_for_toc.
    if items and not any(str(it.get('fandom') or '').strip() for it in items):
        try:
            from core.fandom_detector import detect_fandom_from_items
            from core.fandom_registry import load_registry
            _fd_result = detect_fandom_from_items(items, load_registry())
            if _fd_result['confidence'] == 'high' and _fd_result.get('fandom'):
                items[0].setdefault('fandom', _fd_result['fandom'])
                if _fd_result.get('pairing') and not items[0].get('pairing'):
                    items[0]['pairing'] = _fd_result['pairing']
        except Exception as _e:
            _log.warning("fandom detection failed for %s: %s", outpath.name if outpath else '?', _e)

    result, missing_warnings = build_output_text(items, output_path=outpath)
    backup_existing_file(outpath)
    outpath.write_text(result, encoding="utf-8")

    _post_errors: list[str] = []
    _label = outpath.name if outpath else '?'

    # Download CDN images BEFORE building metadata so that book.images reflects
    # the localized paths (images/illust_001.webp), not the original CDN URLs.
    # Old order had metadata written first → previewImages stored CDN URLs that
    # didn't match the local paths written into the body by download_images_for_file.
    try:
        from core.image_store import download_images_for_file, has_remote_media_markers

        if has_remote_media_markers(result):
            download_images_for_file(outpath)
    except Exception as _e:
        _msg = f"image download failed for {_label}: {_e}"
        _log.warning(_msg)
        _post_errors.append(_msg)

    try:
        from core.book_metadata import write_book_metadata

        write_book_metadata(outpath)
    except Exception as _e:
        _msg = f"book metadata update failed for {_label}: {_e}"
        _log.warning(_msg)
        _post_errors.append(_msg)

    _invalidate_parse_cache(outpath)
    update_tag_memory_for_items(items)
    _append_done_urls(items)

    write_missing_log(outpath, missing_warnings)

    combined_warnings = verify_result(result) + missing_warnings
    write_warning_coordinate_log(outpath, result, combined_warnings)

    # Push the newly written book to R2 so it is immediately readable offline.
    # Runs in a background thread — R2 failure must never block the write path.
    try:
        from cloudflare_sync import push_book_to_r2
        from core.library_store import stable_file_id
        import threading as _t
        _bid = stable_file_id(outpath)
        _t.Thread(target=push_book_to_r2, args=(_bid, outpath), daemon=True).start()
    except Exception as _e:
        _msg = f"R2 push thread setup failed for {_label}: {_e}"
        _log.warning(_msg)
        _post_errors.append(_msg)

    return WriteGroupResult(
        path=outpath,
        count=len(items),
        warnings=combined_warnings,
        char_count=len(result),
        post_task_errors=_post_errors,
    )


def write_items_to_file(
    items: Iterable[dict],
    fallback_author: str = "Unknown",
    merge_callback: Any = None,
) -> tuple[list, int, list]:
    """Write items as new output file(s).

    Never merges into an existing output file by author+title match — that
    write-time auto-merge was removed 2026-07-10 (see DEVLOG). Merging
    separate library entries is now exclusively the admin merge tab's job
    (scripts/consolidate_series.py).
    """
    from core.output import output_paths_for_groups, sort_items_for_output, split_items_by_output_size, validate_items_before_save
    from core.settings import load_settings

    items = sort_items_for_output(list(items or []))
    validate_items_before_save(items)

    settings = load_settings()
    max_chars = int(settings.get("max_output_chars") or 0)
    groups = split_items_by_output_size(items, max_chars)
    outpaths = output_paths_for_groups(groups, fallback_author, existing_path=None)

    saved = []
    warnings = []
    for group, outpath in zip(groups, outpaths):
        r = write_output_group(group, outpath)
        saved.append({"path": r.path, "count": r.count, "char_count": r.char_count})
        warnings.extend(r.warnings)

    return saved, len(items), warnings


def print_saved_outputs(saved: list, total_count: int) -> None:
    if len(saved) == 1:
        info = saved[0]
        print(f'저장 완료: {info["path"]} ({total_count}개, {info["char_count"]}자)')
        return
    print(f'분할 저장 완료: {len(saved)}개 파일 ({total_count}개)')
    for info in saved:
        print(f'- {info["path"]} ({info["count"]}개, {info["char_count"]}자)')
