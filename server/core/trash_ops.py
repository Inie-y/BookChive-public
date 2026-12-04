"""Reusable book trash/restore operations shared by CLI and API."""

from __future__ import annotations

import json
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from core import entity_data
from core.fs_remove import remove_file, remove_tree
from core.library_constants import _EXCLUDED_PATH, _load_excluded_raw, load_excluded_ids  # noqa: F401 -- re-exported, callers unaffected
from core.settings import LIBRARY_DIR, RAW_DIR, TRASH_DIR

# ── Excluded IDs: persistent blocklist written on trash, checked by rebuild ──
# _EXCLUDED_PATH/_load_excluded_raw/load_excluded_ids moved to
# core.library_constants (circular-import cluster A fix); mutation helpers
# below stay here since they're trash_ops-specific writes.


def _save_excluded(data: dict[str, str]) -> None:
    TRASH_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _EXCLUDED_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(_EXCLUDED_PATH)


def _add_excluded(book_id: str) -> None:
    data = _load_excluded_raw()
    data[book_id] = time.strftime("%Y-%m-%dT%H:%M:%S")
    _save_excluded(data)


def _remove_excluded(book_id: str) -> None:
    data = _load_excluded_raw()
    data.pop(book_id, None)
    _save_excluded(data)


@dataclass(frozen=True)
class TrashResult:
    book_id: str
    ok: bool
    message: str = ""
    trashed_path: Path | None = None
    restored_path: Path | None = None
    raw_path: Path | None = None
    warnings: list[str] = field(default_factory=list)
    stage: str = ""
    partial: bool = False
    annotations: int = 0          # highlights / notes / bookmarks set aside (trash), put back (restore) or deleted


def _is_safe_book_id(book_id: str) -> bool:
    return bool(book_id and not re.search(r"\.\.", book_id) and not Path(book_id).is_absolute())


def _ensure_library_child(path: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(LIBRARY_DIR.resolve()):
        raise ValueError("invalid book_id")
    return resolved


def _trash_day_dir() -> Path:
    day_dir = TRASH_DIR / time.strftime("%Y-%m-%d")
    day_dir.mkdir(parents=True, exist_ok=True)
    return day_dir


def _raw_source_for(book_id: str) -> Path | None:
    for ext in (".txt", ".thread.txt"):
        candidate = RAW_DIR / f"{book_id}{ext}"
        if candidate.exists():
            return candidate
    return None


def _raw_trash_path(day_dir: Path, book_id: str, raw_path: Path) -> Path:
    if raw_path.name.endswith(".thread.txt"):
        return day_dir / f"{book_id}.raw.thread.txt"
    return day_dir / f"{book_id}.raw.txt"


def trash_book(book_id: str) -> TrashResult:
    book_id = book_id.strip().rstrip("/")
    if not _is_safe_book_id(book_id):
        return TrashResult(book_id=book_id, ok=False, message="invalid book_id")

    lib_path = _ensure_library_child(LIBRARY_DIR / book_id)
    if not lib_path.exists():
        return TrashResult(book_id=book_id, ok=False, message=f"not found: {lib_path}")

    day_dir = _trash_day_dir()
    dest = day_dir / book_id
    if dest.exists():
        dest = day_dir / f"{book_id}.{time.strftime('%H%M%S')}"

    warnings: list[str] = []
    shutil.move(str(lib_path), str(dest))
    entity_data.stash(book_id, dest)

    raw_path = _raw_source_for(book_id)
    moved_raw: Path | None = None
    if raw_path is not None:
        moved_raw = _raw_trash_path(day_dir, book_id, raw_path)
        try:
            shutil.move(str(raw_path), str(moved_raw))
        except Exception as exc:
            rollback_error = None
            try:
                if not lib_path.exists() and dest.exists():
                    shutil.move(str(dest), str(lib_path))
                    entity_data.take(book_id, lib_path)
            except Exception as rb_exc:
                rollback_error = str(rb_exc)
            detail = f"raw move failed: {exc}"
            if rollback_error:
                detail += f"; rollback failed: {rollback_error}"
            raise RuntimeError(detail) from exc

    try:
        from core.series_registry import release_file
        release_file(book_id)
    except Exception as exc:
        warnings.append(f"series registry removal failed: {exc}")

    from core.chapter_delete import purge_book_from_indexes
    purge_book_from_indexes(book_id)

    _add_excluded(book_id)
    stashed = annotations_step("stash", book_id, warnings, day_dir)

    return TrashResult(
        book_id=book_id,
        ok=True,
        trashed_path=dest,
        raw_path=moved_raw,
        warnings=warnings,
        annotations=stashed,
    )


def _find_trashed_entry(book_id: str) -> Path | None:
    if not TRASH_DIR.exists():
        return None
    for day_dir in TRASH_DIR.iterdir():
        candidate = day_dir / book_id
        if candidate.exists():
            return candidate
    return None


def _restore_raw_source(found: Path, book_id: str) -> Path | None:
    candidates = (
        found.parent / f"{book_id}.raw.txt",
        found.parent / f"{book_id}.txt",
        found.parent / f"{book_id}.raw.thread.txt",
    )
    for raw_src in candidates:
        if not raw_src.exists():
            continue
        dest_name = f"{book_id}.thread.txt" if raw_src.name.endswith(".raw.thread.txt") else f"{book_id}.txt"
        restored_raw = RAW_DIR / dest_name
        shutil.move(str(raw_src), str(restored_raw))
        return restored_raw
    return None


def restore_book(book_id: str) -> TrashResult:
    book_id = book_id.strip().rstrip("/")
    if not _is_safe_book_id(book_id):
        return TrashResult(book_id=book_id, ok=False, message="invalid book_id")

    found = _find_trashed_entry(book_id)
    if not found:
        return TrashResult(book_id=book_id, ok=False, message=f"{book_id} not found in trash")

    dest = _ensure_library_child(LIBRARY_DIR / book_id)
    if dest.exists():
        return TrashResult(book_id=book_id, ok=False, message=f"already exists in library: {dest}")

    warnings: list[str] = []
    shutil.move(str(found), str(dest))
    entity_data.take(book_id, dest)
    restored_raw = _restore_raw_source(found, book_id)
    back = annotations_step("restore", book_id, warnings, found.parent)

    try:
        from core.raw_metadata import load_raw
        from core.series_registry import register_entry

        if restored_raw and restored_raw.exists():
            doc = load_raw(restored_raw)
            sid = str(doc.meta.get("series_id") or "").strip()
            if sid:
                platform = sid.split(":")[0] if ":" in sid else "unknown"
                register_entry(
                    series_id=sid,
                    title=str(doc.meta.get("series_title") or ""),
                    author=str(doc.meta.get("author") or ""),
                    platform=platform,
                    file_id=doc.file_id,
                    published_at=str(doc.meta.get("published_at") or ""),
                )
    except Exception as exc:
        warnings.append(f"series registry restore failed: {exc}")

    _remove_excluded(book_id)

    try:
        from core.library_index import upsert_index_item
        from core.library_search import upsert_search_document

        item = upsert_index_item(book_id)
        if item:
            upsert_search_document(item)
    except Exception as exc:
        warnings.append(f"index/search upsert failed: {exc}")

    return TrashResult(
        book_id=book_id,
        ok=True,
        restored_path=dest,
        raw_path=restored_raw,
        warnings=warnings,
        annotations=back,
    )


def annotations_step(action: str, book_id: str, warnings: list[str], day_dir: Path | None = None) -> int:
    """stash / restore / drop the book's annotations and mirror it to the phone; a failure becomes a warning."""
    from core import annotation_lifecycle as lifecycle

    try:
        if action == "stash":
            entries = lifecycle.stash(book_id, day_dir)  # type: ignore[arg-type]
            lifecycle.push_to_cloud(book_id, entries, deleted=True)
        elif action == "restore":
            entries = lifecycle.restore(book_id, day_dir)  # type: ignore[arg-type]
            lifecycle.push_to_cloud(book_id, entries, deleted=False)
        else:
            entries = lifecycle.drop(book_id)
            lifecycle.push_to_cloud(book_id, entries, deleted=True)
        return len(entries)
    except Exception as exc:
        warnings.append(f"annotations {action} failed: {exc}")
        return 0


def trash_thread_group(book_id: str) -> TrashResult:
    """Move one thread's raw file(s) into trash/ -- recoverable via
    restore_thread_group(). Threads have no library/<id>/ directory (virtual
    book, raw/ only), so this can't reuse trash_book()'s shutil.move(lib_path,
    ...) path above -- it moves the group's raw .thread.txt file(s) into a
    dedicated trash subdirectory instead, named after book_id with ":"
    sanitized to "_" (colons aren't valid in Windows filenames). The real
    book_id (with colons) is written into that directory's metadata.json so
    list_trash()/restore_thread_group() can recover it -- the sanitized
    directory name alone can't be reversed (same lesson as
    core/overrides.py's id round-trip fix earlier this session).
    """
    from mobile_reader import parse_thread_book_id, find_thread_group, thread_header_for_group

    book_id = book_id.strip().rstrip("/")
    if not _is_safe_book_id(book_id):
        return TrashResult(book_id=book_id, ok=False, message="invalid book_id")

    parsed = parse_thread_book_id(book_id)
    group = find_thread_group(*parsed) if parsed else None
    if group is None:
        return TrashResult(book_id=book_id, ok=False, message="book not found")

    header = thread_header_for_group(group)

    day_dir = _trash_day_dir()
    safe_name = book_id.replace(":", "_")
    dest_dir = day_dir / safe_name
    if dest_dir.exists():
        dest_dir = day_dir / f"{safe_name}.{time.strftime('%H%M%S')}"
    dest_dir.mkdir(parents=True)

    moved: list[Path] = []
    try:
        for tp in group.paths:
            target = dest_dir / tp.name
            shutil.move(str(tp), str(target))
            moved.append(target)
        (dest_dir / "metadata.json").write_text(
            json.dumps({
                "id": book_id,
                "book": {"title": header.get("title", ""), "author": header.get("author", "")},
            }, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception as exc:
        for m in moved:
            try:
                shutil.move(str(m), str(RAW_DIR / m.name))
            except Exception:
                pass
        try:
            if dest_dir.exists() and not any(dest_dir.iterdir()):
                dest_dir.rmdir()
        except Exception:
            pass
        return TrashResult(
            book_id=book_id, ok=False, message=f"thread move failed: {exc}",
            stage="thread_move", partial=bool(moved),
        )

    from core.chapter_delete import purge_book_from_indexes
    purge_book_from_indexes(book_id)

    warnings: list[str] = []
    stashed = annotations_step("stash", book_id, warnings, day_dir)
    return TrashResult(book_id=book_id, ok=True, trashed_path=dest_dir, warnings=warnings, annotations=stashed)


def _find_trashed_thread_dir(book_id: str) -> Path | None:
    safe_name = book_id.replace(":", "_")
    if not TRASH_DIR.exists():
        return None
    for day_dir in TRASH_DIR.iterdir():
        if not day_dir.is_dir():
            continue
        candidate = day_dir / safe_name
        if candidate.is_dir():
            return candidate
    return None


def restore_thread_group(book_id: str) -> TrashResult:
    book_id = book_id.strip().rstrip("/")
    if not _is_safe_book_id(book_id):
        return TrashResult(book_id=book_id, ok=False, message="invalid book_id")

    found = _find_trashed_thread_dir(book_id)
    if found is None:
        return TrashResult(book_id=book_id, ok=False, message=f"{book_id} not found in trash")

    files = [p for p in found.iterdir() if p.name != "metadata.json"]
    conflicts = [p.name for p in files if (RAW_DIR / p.name).exists()]
    if conflicts:
        return TrashResult(
            book_id=book_id, ok=False,
            message=f"already exists in raw/: {', '.join(conflicts)}",
        )

    moved: list[Path] = []
    try:
        for tp in files:
            target = RAW_DIR / tp.name
            shutil.move(str(tp), str(target))
            moved.append(target)
        (found / "metadata.json").unlink(missing_ok=True)
        found.rmdir()
    except Exception as exc:
        return TrashResult(
            book_id=book_id, ok=False, message=f"restore failed: {exc}", partial=bool(moved),
        )

    warnings: list[str] = []
    back = annotations_step("restore", book_id, warnings, found.parent)
    return TrashResult(book_id=book_id, ok=True, restored_path=RAW_DIR, warnings=warnings, annotations=back)


def _remove_tree(path: Path) -> None:
    remove_tree(path)


def _remove_file(path: Path) -> None:
    remove_file(path)


def permanently_delete_book(book_id: str) -> TrashResult:
    """Irreversibly remove a book's library entry and raw source file(s).

    Unlike trash_book() above (moves to trash/, recoverable via
    restore_book()), this deletes for real — no staging, no restore path.
    Previously this exact logic lived only inside api/trash.py's route
    handler, reimplemented from scratch with its own shutil.rmtree/unlink
    calls instead of this module — despite this module's own docstring
    claiming to be "shared by CLI and API." "delete" (this) and "trash"
    (trash_book) shared a name and nothing else. See DEVLOG workflow audit
    finding #5.

    On partial failure (thread files removed but the library dir delete
    then fails, etc.) the returned TrashResult has ok=False, stage set to
    where it stopped, and partial=True if anything was already removed.
    """
    book_id = book_id.strip().rstrip("/")
    if not _is_safe_book_id(book_id):
        return TrashResult(book_id=book_id, ok=False, message="invalid book_id")

    deleted_any = False

    if book_id.startswith("threads:"):
        from mobile_reader import parse_thread_book_id, find_thread_group

        parsed = parse_thread_book_id(book_id)
        group = find_thread_group(*parsed) if parsed else None
        if group is None:
            return TrashResult(book_id=book_id, ok=False, message="book not found")

        errors = []
        # Only this thread's own files -- a bare threads:{handle} id (or one
        # whose group can't be found) never reaches here, so this can no
        # longer delete every thread by the author instead of just this one
        # (see DEVLOG per-thread migration: root_id scopes the group).
        for tp in group.paths:
            try:
                _remove_file(tp)
                deleted_any = True
            except Exception as exc:
                errors.append(f"{tp.name}: {exc}")
        if errors:
            return TrashResult(
                book_id=book_id, ok=False, message="thread delete failed: " + "; ".join(errors),
                stage="thread_delete", partial=deleted_any,
            )
        if not deleted_any:
            return TrashResult(book_id=book_id, ok=False, message="book not found")
        from core.chapter_delete import purge_book_from_indexes
        purge_book_from_indexes(book_id)
        thread_warnings: list[str] = []
        gone = annotations_step("drop", book_id, thread_warnings)
        return TrashResult(book_id=book_id, ok=True, warnings=thread_warnings, annotations=gone)

    thread_path = RAW_DIR / book_id
    if thread_path.exists() and book_id.endswith(".thread.txt"):
        try:
            _remove_file(thread_path)
            img_dir = RAW_DIR / "images" / Path(book_id).stem
            if img_dir.exists():
                _remove_tree(img_dir)
            deleted_any = True
        except Exception as exc:
            return TrashResult(
                book_id=book_id, ok=False, message=f"thread delete failed: {exc}",
                stage="thread_delete", partial=deleted_any,
            )

    lib_path = (LIBRARY_DIR / book_id).resolve()
    if lib_path.is_relative_to(LIBRARY_DIR.resolve()) and lib_path.exists():
        try:
            _remove_tree(lib_path)
            deleted_any = True
        except Exception as exc:
            return TrashResult(
                book_id=book_id, ok=False, message=f"library delete failed: {exc}",
                stage="library_delete", partial=deleted_any,
            )

    entity_data.delete(book_id)

    raw_file = RAW_DIR / f"{book_id}.txt"
    if raw_file.exists():
        try:
            _remove_file(raw_file)
            deleted_any = True
        except Exception as exc:
            return TrashResult(
                book_id=book_id, ok=False, message=f"raw delete failed: {exc}",
                stage="raw_delete", partial=deleted_any,
            )

    if not deleted_any:
        return TrashResult(book_id=book_id, ok=False, message="book not found")

    warnings: list[str] = []
    try:
        from core.series_registry import release_file
        release_file(book_id)
    except Exception as exc:
        warnings.append(f"series registry removal failed: {exc}")

    from core.chapter_delete import purge_book_from_indexes
    purge_book_from_indexes(book_id)
    from core.first_added import forget
    forget(book_id)
    gone = annotations_step("drop", book_id, warnings)

    return TrashResult(book_id=book_id, ok=True, warnings=warnings, annotations=gone)
