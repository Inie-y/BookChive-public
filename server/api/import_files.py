"""Web-based manual file import: upload → preview metadata → confirm.

Flow:
  POST /api/import/stage   — upload file, detect metadata, return preview
  POST /api/import/confirm — save to raw/ with user-confirmed metadata + rebuild
  POST /api/import/cancel  — discard staged file
"""
from __future__ import annotations

import logging
import re
import time
import uuid
from pathlib import Path

from flask import Blueprint, jsonify, request

_log = logging.getLogger(__name__)

bp = Blueprint("import_files", __name__)

# ---------------------------------------------------------------------------
# Staging helpers
# ---------------------------------------------------------------------------

def _staging_dir() -> Path:
    from core.settings import STAGING_DIR
    STAGING_DIR.mkdir(parents=True, exist_ok=True)
    return STAGING_DIR


def _stage_dir(stage_id: str) -> Path:
    return _staging_dir() / stage_id


def _cleanup_old_staging(max_age_sec: int = 3600) -> None:
    """Remove staging subdirs older than max_age_sec."""
    cutoff = time.time() - max_age_sec
    for d in _staging_dir().iterdir():
        if d.is_dir() and d.stat().st_mtime < cutoff:
            try:
                import shutil
                shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass


# Parsing/heuristic-detection logic (heading/divider detection, chapter
# splitting, metadata sniffing) lives in core/manual_import_parser.py --
# see DEVLOG [Cleaning] api/import_files.py. This file only orchestrates.
from core.manual_import_parser import (
    _detect_meta, _find_series_match, _chapter_preview_payload,
    _render_import_chapters, _split_by_line_indices, _extract_work_from_chunk,
    _split_import_chapters, _chapter_group_key, _split_work_preview,
)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@bp.route("/api/import/stage", methods=["OPTIONS"])
def import_stage_options():
    return "", 204


@bp.route("/api/import/stage", methods=["POST"])
def import_stage():
    """Upload a file, detect metadata, return preview for user review."""
    from api.auth import _require_admin_for_remote_mutation
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard

    _cleanup_old_staging()

    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"error": "No file"}), 400

    filename = file.filename
    ext = Path(filename).suffix.lower()
    if ext not in (".txt", ".md", ".text", ""):
        return jsonify({"error": f"Unsupported file type: {ext}  (.txt .md .text only)"}), 400

    # Save to staging/<uuid>/<original_filename>
    stage_id = uuid.uuid4().hex[:12]
    stage_dir = _stage_dir(stage_id)
    stage_dir.mkdir(parents=True, exist_ok=True)

    # Keep original filename so manual_file_id is stable across re-uploads
    safe_name = re.sub(r"[^\w.\-가-힣]", "_", filename)
    staged_path = stage_dir / safe_name

    try:
        file.save(str(staged_path))
    except Exception as e:
        return jsonify({"error": f"File save failed: {e}"}), 500

    from scripts.import_manual_files import safe_read, is_garbled
    text, encoding = safe_read(staged_path)
    if not text:
        import shutil; shutil.rmtree(stage_dir, ignore_errors=True)
        return jsonify({"error": "Could not read the file (encoding error)"}), 400

    encoding_warning = is_garbled(text)
    detected = _detect_meta(text, filename)
    series_match = _find_series_match(detected["title"], detected["author"])
    chapter_preview = _chapter_preview_payload(text, detected["title"])

    return jsonify({
        "stage_id":        stage_id,
        "filename":        filename,
        "char_count":      len(text),
        "line_count":      text.count("\n"),
        "encoding":        encoding,
        "encoding_warning": encoding_warning,
        "detected":        detected,
        "series_match":    series_match,
        "chapter_preview": chapter_preview,
    })


@bp.route("/api/import/confirm", methods=["OPTIONS"])
def import_confirm_options():
    return "", 204


def _render_manual_header(meta: dict, tags: list[str], view_count: int | None = None) -> str:
    """The front matter of an uploaded file's raw/ copy: `meta` as flat YAML, then the tags list and the view-count
    `stats:` block (the crawler's own shapes). The ONE place that shape is built -- the single-file and the split
    writers both call it."""
    from core.utils import quote_yaml_value
    from scripts.import_manual_files import _render_yaml

    raw_text = _render_yaml(meta)
    if tags:
        tag_block = "tags:\n" + "".join(f"  - {quote_yaml_value(t)}\n" for t in tags)
        raw_text = re.sub(r"---\n*$", tag_block + "---\n\n", raw_text.rstrip())
    if isinstance(view_count, int) and not isinstance(view_count, bool) and view_count > 0:
        raw_text = re.sub(r"---\n*$", f"stats:\n  view_count: {view_count}\n---\n\n", raw_text.rstrip())
    return raw_text


def _write_manual_raw(file_id: str, raw_text: str) -> str:
    """Write raw/<file_id>.txt unless it already holds exactly this text (backing up a different one first).
    Returns "imported" or "already_exists"."""
    from scripts.import_manual_files import _backup_existing, mark_pending_best_effort
    from core.settings import RAW_DIR
    from core.library_store import write_text_atomic

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    dest = RAW_DIR / f"{file_id}.txt"
    if dest.exists():
        existing = dest.read_text(encoding="utf-8", errors="replace")
        if existing.strip() == raw_text.strip():
            return "already_exists"
        _backup_existing(dest)
    write_text_atomic(dest, raw_text)
    mark_pending_best_effort(file_id)
    return "imported"


def _int_or_none(value) -> int | None:
    try:
        number = int(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _persist_staged_import(stage_id: str, title: str, author: str, series_name: str, adult: bool, tags: list[str],
                           date: str = "", view_count: int | None = None) -> dict:
    """Validate one staged file and write it to raw/ with confirmed metadata.

    Returns {"error": msg, "status_code": n} on failure, or
    {"file_id": ..., "status": "imported"|"already_exists"} on success.
    Does NOT touch the index/search DBs — callers call _rebuild_after_import()
    themselves, since single-confirm rebuilds immediately while confirm-batch
    defers to one pass after the whole loop.
    """
    if not stage_id:
        return {"error": "stage_id missing", "status_code": 400}

    stage_dir = _stage_dir(stage_id)
    if not stage_dir.exists():
        return {"error": "Staged file not found (expired or already processed)", "status_code": 404}

    files = list(stage_dir.iterdir())
    if not files:
        return {"error": "Staged file is empty", "status_code": 404}
    staged_path = files[0]

    if not title:
        return {"error": "Enter a title", "status_code": 400}

    from scripts.import_manual_files import safe_read, manual_file_id

    text, encoding = safe_read(staged_path)
    if not text:
        return {"error": "File read failed", "status_code": 500}

    file_id = manual_file_id(staged_path, text)

    # Build meta dict with user-confirmed values
    meta: dict = {
        "file_id":           file_id,
        "title":             title,
        "author":            author or "Unknown",
        "adult":             adult,
        "source":            "manual",
        "crawl_version":     999,
        "original_filename": staged_path.name,
        "encoding":          encoding,
    }
    if series_name:
        meta["series_name"] = series_name
    # The post date / view count the user confirmed (pre-filled from the file's own header). Same shapes a crawled
    # post's raw file uses, so the library build and the index treat them alike; an unparseable date is dropped.
    from core.published_at import normalize_published_at
    published = normalize_published_at(date.replace(".", "-").strip()) if date else ""
    if published:
        meta["published_at"] = published

    raw_text = _render_manual_header(meta, tags, view_count) + _render_import_chapters(text, title)
    status = _write_manual_raw(file_id, raw_text)

    # Cleanup staging dir
    import shutil
    shutil.rmtree(stage_dir, ignore_errors=True)

    return {"file_id": file_id, "status": status}


def _rebuild_after_import(file_id: str) -> bool:
    """Incrementally upsert one imported file into index.json/library.db —
    never a full library rescan (see core/library_index.py, core/library_search.py)."""
    try:
        from db import process_library_file
        from core.library_index import upsert_index_item
        from core.library_search import upsert_search_document
        ok = process_library_file(file_id, update_index=False)
        if ok:
            item = upsert_index_item(file_id)
            if item:
                upsert_search_document(item)
                return True
    except Exception as _e:
        _log.warning("index/search rebuild failed after import for %s: %s", file_id, _e)
    return False


@bp.route("/api/import/confirm", methods=["POST"])
def import_confirm():
    """Save staged file to raw/ with user-confirmed metadata, then rebuild."""
    from api.auth import _require_admin_for_remote_mutation
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard

    data = request.get_json(silent=True) or {}
    result = _persist_staged_import(
        stage_id=str(data.get("stage_id") or "").strip(),
        title=str(data.get("title") or "").strip(),
        author=str(data.get("author") or "").strip(),
        series_name=str(data.get("series_name") or "").strip(),
        adult=bool(data.get("adult", False)),
        tags=[str(t).strip() for t in (data.get("tags") or []) if str(t).strip()],
        date=str(data.get("date") or "").strip(),
        view_count=_int_or_none(data.get("view_count")),
    )
    if "error" in result:
        return jsonify({"error": result["error"]}), result["status_code"]

    # Rebuild this file only — incremental upsert, no full library rescan
    rebuilt = _rebuild_after_import(result["file_id"])
    return jsonify({"ok": True, "file_id": result["file_id"], "status": result["status"], "rebuilt": rebuilt})


@bp.route("/api/import/confirm-batch", methods=["OPTIONS"])
def import_confirm_batch_options():
    return "", 204


@bp.route("/api/import/confirm-batch", methods=["POST"])
def import_confirm_batch():
    """Save N staged files to raw/ then do ONE rebuild pass."""
    from api.auth import _require_admin_for_remote_mutation
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard

    items_data = request.get_json(silent=True) or []
    if not isinstance(items_data, list):
        return jsonify({"error": "Array format required"}), 400

    results = []
    for item in items_data:
        stage_id = str(item.get("stage_id") or "").strip()
        result = _persist_staged_import(
            stage_id=stage_id,
            title=str(item.get("title") or "").strip(),
            author=str(item.get("author") or "").strip(),
            series_name=str(item.get("series_name") or "").strip(),
            adult=bool(item.get("adult", False)),
            tags=[str(t).strip() for t in (item.get("tags") or []) if str(t).strip()],
            date=str(item.get("date") or "").strip(),
            view_count=_int_or_none(item.get("view_count")),
        )
        if "error" in result:
            results.append({"stage_id": stage_id, "error": result["error"]})
        else:
            results.append({"stage_id": stage_id, "file_id": result["file_id"], "status": result["status"]})

    # One rebuild pass at the end, only for files actually (re)written —
    # "already_exists" entries need no reindex.
    saved_ids = {r["file_id"] for r in results if r.get("status") == "imported" and r.get("file_id")}
    rebuilt = False
    for fid in saved_ids:
        if _rebuild_after_import(fid):
            rebuilt = True

    return jsonify({"ok": True, "results": results, "rebuilt": rebuilt})


@bp.route("/api/import/split-preview", methods=["POST"])
def import_split_preview():
    """Preview editable per-work metadata before a manual split mutates files."""
    from api.auth import _require_admin_for_remote_mutation
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard

    data = request.get_json(silent=True) or {}
    stage_id = str(data.get("stage_id") or "").strip()
    stage_dir = _stage_dir(stage_id)
    files = list(stage_dir.iterdir()) if stage_dir.exists() else []
    if not files:
        return jsonify({"error": "Staged file not found"}), 404

    from scripts.import_manual_files import safe_read
    text, _encoding = safe_read(files[0])
    line_indices = [int(i) for i in (data.get("split_line_indices") or []) if isinstance(i, (int, float))]
    chunks = _split_by_line_indices(text, line_indices)
    if len(chunks) <= 1:
        return jsonify({"error": "Cannot split at the given split points"}), 400
    default_author = str(data.get("author") or "").strip()
    works = [
        _split_work_preview(chunk, f"{files[0].stem} {index}", default_author)
        for index, chunk in enumerate(chunks, 1)
    ]
    return jsonify({"works": works})


@bp.route("/api/import/split", methods=["OPTIONS"])
def import_split_options():
    return "", 204


def _build_split_work_defs_from_indices(
    text: str, staged_path: Path, split_line_indices: list,
) -> list[tuple[str, str]] | None:
    """User-specified split: split at given line indices. Returns None if the
    given indices don't produce more than one chunk."""
    from core.archive_format import DIVIDER
    line_indices = [int(i) for i in (split_line_indices or []) if isinstance(i, (int, float))]
    chunks = _split_by_line_indices(text, line_indices)
    if len(chunks) <= 1:
        return None
    work_defs: list[tuple[str, str]] = []
    for idx, chunk in enumerate(chunks, 1):
        t, b = _extract_work_from_chunk(chunk, f"{staged_path.stem} {idx}")
        work_defs.append((t, DIVIDER + f"1. {t}\n\n{b}"))
    return work_defs


def _build_split_work_defs_auto(text: str, staged_path: Path) -> list[tuple[str, str]] | None:
    """Auto-detection: group chapters by title similarity. Returns None if
    everything groups into a single work (nothing to split)."""
    from core.archive_format import DIVIDER
    chapters = _split_import_chapters(text, staged_path.stem)
    groups: dict[str, list[dict]] = {}
    for chapter in chapters:
        key = _chapter_group_key(chapter.get("title", ""))
        groups.setdefault(key, []).append(chapter)
    if len(groups) <= 1:
        return None
    work_defs = []
    for work_title, work_chapters in groups.items():
        t = work_title.strip() or "Untitled"
        if len(work_chapters) == 1:
            b = str(work_chapters[0].get("body") or "").strip()
            block = DIVIDER + f"1. {t}\n\n{b}"
        else:
            parts = []
            for j, ch in enumerate(work_chapters, 1):
                ct = str(ch.get("title") or f"{t} {j}").strip()
                cb = str(ch.get("body") or "").strip()
                parts.append(f"{DIVIDER}{j}. {ct}\n\n{cb}\n")
            block = "".join(parts)
        work_defs.append((t, block))
    return work_defs


def _write_one_split_work(
    work_title: str, chapter_block: str, override: dict,
    author: str, adult: bool, tags: list[str], staged_path: Path, encoding: str,
) -> dict:
    """Write one split work to raw/ (or detect it's an identical duplicate).
    Returns {"file_id", "title", "status"} -- status is "imported" or
    "already_exists"."""
    import hashlib as _hl

    title = str(override.get("title") or work_title).strip() or "Untitled"
    work_author = str(override.get("author") or author).strip() or "Unknown"
    subtitle = str(override.get("subtitle") or "").strip()
    body = chapter_block  # for file_id seed

    # Stable ID: hash of (staged filename, work title, body start)
    seed = f"{staged_path.name}\0{title}\0{str(body or '')[:100]}"
    file_id = "manual_" + _hl.sha1(seed.encode("utf-8", errors="ignore")).hexdigest()[:16]

    meta: dict = {
        "file_id":           file_id,
        "title":             title,
        "author":            work_author,
        "adult":             adult,
        "source":            "manual",
        "crawl_version":     999,
        "original_filename": staged_path.name,
        "encoding":          encoding,
    }
    if subtitle:
        meta["subtitle"] = subtitle
    raw_text = _render_manual_header(meta, list(tags)) + chapter_block
    status = _write_manual_raw(file_id, raw_text)

    return {"file_id": file_id, "title": title, "status": status}


def _override_for_work_index(work_overrides: list, work_index: int) -> dict:
    if work_index < len(work_overrides) and isinstance(work_overrides[work_index], dict):
        return work_overrides[work_index]
    return {}


def _rebuild_split_results(results: list[dict]) -> bool:
    any_rebuilt = False
    for r in results:
        if r.get("status") == "imported" and _rebuild_after_import(r["file_id"]):
            any_rebuilt = True
    return any_rebuilt


@bp.route("/api/import/split", methods=["POST"])
def import_split():
    """Split a staged multi-work file into N separate raw files, one per detected work group."""
    from api.auth import _require_admin_for_remote_mutation
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard

    data = request.get_json(silent=True) or {}
    stage_id = str(data.get("stage_id") or "").strip()
    if not stage_id:
        return jsonify({"error": "stage_id missing"}), 400

    stage_dir = _stage_dir(stage_id)
    if not stage_dir.exists():
        return jsonify({"error": "Staged file not found (expired or already processed)"}), 404

    files = list(stage_dir.iterdir())
    if not files:
        return jsonify({"error": "Staged file is empty"}), 404
    staged_path = files[0]

    author = str(data.get("author") or "").strip()
    adult  = bool(data.get("adult", False))
    tags   = [str(t).strip() for t in (data.get("tags") or []) if str(t).strip()]
    work_overrides = data.get("works") if isinstance(data.get("works"), list) else []

    from scripts.import_manual_files import safe_read
    from core.settings import RAW_DIR

    text, encoding = safe_read(staged_path)
    if not text:
        return jsonify({"error": "File read failed"}), 500

    split_line_indices = data.get("split_line_indices")
    if split_line_indices is not None:
        work_defs = _build_split_work_defs_from_indices(text, staged_path, split_line_indices)
        if work_defs is None:
            return jsonify({"error": "Cannot split at the given split points"}), 400
    else:
        work_defs = _build_split_work_defs_auto(text, staged_path)
        if work_defs is None:
            return jsonify({"error": "Cannot split into separate works (single group)"}), 400

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    for work_index, (work_title, chapter_block) in enumerate(work_defs):
        override = _override_for_work_index(work_overrides, work_index)
        results.append(_write_one_split_work(work_title, chapter_block, override, author, adult, tags, staged_path, encoding))

    import shutil
    shutil.rmtree(stage_dir, ignore_errors=True)

    any_rebuilt = _rebuild_split_results(results)

    return jsonify({"ok": True, "results": results, "count": len(results), "rebuilt": any_rebuilt})


@bp.route("/api/import/cancel", methods=["OPTIONS"])
def import_cancel_options():
    return "", 204


@bp.route("/api/import/cancel", methods=["POST"])
def import_cancel():
    """Discard a staged file."""
    from api.auth import _require_admin_for_remote_mutation
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard

    data = request.get_json(silent=True) or {}
    stage_id = str(data.get("stage_id") or "").strip()
    if stage_id:
        import shutil
        shutil.rmtree(_stage_dir(stage_id), ignore_errors=True)
    return jsonify({"ok": True})
