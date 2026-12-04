"""
SCRIPT_CLASS: operational command
DESTRUCTIVE: regenerates library output files of new or changed raw files; raw files untouched
DRY_RUN_DEFAULT: no (one pass, then exits)
MANAGE_REGISTERED: yes — manage.py watch

Process new or changed raw/ files into library/ once and exit (the Admin "Watch (one pass)" button).
The always-on polling loop was removed 2026-10-22: nothing started it, and every capture path
processes its own files.

Uses the same rebuild pipeline as rebuild_library.py.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

from core import book_text  # noqa: E402
from core.library_store import ensure_entity_dir  # noqa: E402
from core.raw_metadata import load_library_meta, load_raw, needs_reprocess  # noqa: E402
from core.settings import LOG_DIR, RAW_DIR  # noqa: E402

REBUILD_LOCK = LOG_DIR / "rebuild.lock"


def _scan_pending(force: bool = False) -> list[Path]:
    """Return raw files that need processing."""
    if not RAW_DIR.exists():
        return []
    pending = []
    for path in sorted(RAW_DIR.glob("*.txt"), key=lambda p: p.name.casefold()):
        try:
            doc = load_raw(path)
            file_id = doc.file_id or path.stem
            entity = ensure_entity_dir(file_id)
            # Both signals during the file_state migration's transition
            # window -- see the matching comment in
            # scripts/rebuild_library.py's own skip check.
            from core.file_state import is_absorbing_canonical
            if (entity.root / "consolidated.flag").exists() or is_absorbing_canonical(entity.id):
                continue
            lib_meta = load_library_meta(entity.id)
            if force or not book_text.exists(entity.output_path) or needs_reprocess(doc.meta, lib_meta):
                pending.append(path)
        except Exception as exc:
            print(f"[ERROR] {path.name}: {exc}")
            continue
    return pending


def process_once(force: bool = False, max_files: int = 20) -> int:
    if REBUILD_LOCK.exists():
        print("[SKIP] rebuild lock active; watcher paused")
        return 0
    from db import process_library_file
    from core.library_index import write_library_index
    from core.library_search import upsert_search_document

    pending = _scan_pending(force=force)[:max_files]
    if not pending:
        return 0
    changed = 0
    for raw_path in pending:
        try:
            doc = load_raw(raw_path)
            file_id = doc.file_id or raw_path.stem
            print(f"[WATCH] processing: {file_id}")
            if process_library_file(file_id, update_index=False):
                changed += 1
        except Exception as exc:
            print(f"[ERROR] {raw_path.name}: {exc}")
    if changed:
        items = write_library_index()
        for item in items:
            try:
                upsert_search_document(item)
            except Exception:
                pass
    return changed


def _retry_one(file_id: str) -> None:
    """Mark one file dirty by touching the raw file mtime so needs_reprocess triggers."""
    raw_path = RAW_DIR / f"{file_id}.txt"
    if raw_path.exists():
        raw_path.touch()
        print(f"[WATCH] marked for reprocess: {file_id}")
    else:
        print(f"[WARN] raw file not found: {file_id}")


def _retry_errors() -> int:
    """Find all library entities with no output.txt and touch their raw files."""
    if not RAW_DIR.exists():
        return 0
    count = 0
    for path in sorted(RAW_DIR.glob("*.txt"), key=lambda p: p.name.casefold()):
        try:
            doc = load_raw(path)
            file_id = doc.file_id or path.stem
            entity = ensure_entity_dir(file_id)
            if not book_text.exists(entity.output_path):
                path.touch()
                count += 1
        except Exception as exc:
            print(f"[ERROR] {path.name}: {exc}")
            continue
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description="Watch raw/ and process pending files into library/")
    parser.add_argument("--retry", metavar="FILE_ID", help="force reprocess one file_id")
    parser.add_argument("--retry-errors", action="store_true", help="force reprocess all files missing output")
    parser.add_argument("--force", action="store_true", help="process all raw files regardless of version")
    parser.add_argument("--max-files", type=int, default=20, help="max files per run")
    args = parser.parse_args()

    if args.retry:
        _retry_one(args.retry)
    if args.retry_errors:
        count = _retry_errors()
        print(f"[WATCH] {count} file(s) marked for reprocess")

    changed = process_once(force=args.force, max_files=max(1, args.max_files))
    print(f"[DONE] processed: {changed}")


if __name__ == "__main__":
    main()
