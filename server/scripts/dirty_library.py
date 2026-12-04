"""
SCRIPT_CLASS: operational command
DESTRUCTIVE: moves library entity dir to dirty/; raw file untouched; entity regenerates on next rebuild
DRY_RUN_DEFAULT: no (always applies; safe to re-run)
MANAGE_REGISTERED: yes — manage.py dirty <file_id>

Move a generated library entity aside and queue it for regeneration.

raw/<file_id>.txt is treated as the source of truth and is never deleted.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import entity_data  # noqa: E402
from core.library_store import ensure_entity_dir, write_text_atomic  # noqa: E402
from core.dirty_store import unique_dirty_path  # noqa: E402
from core.settings import DIRTY_DIR, LIBRARY_DIR, RAW_DIR, ensure_dirs  # noqa: E402


def mark_library_dirty(file_id: str, *, queue: bool = True) -> Path:
    ensure_dirs()
    file_id = str(file_id or "").strip()
    if not file_id:
        raise ValueError("file_id is required")

    source = LIBRARY_DIR / file_id
    if not source.exists():
        raise FileNotFoundError(f"library entity not found: {source}")

    target = unique_dirty_path(file_id, dirty_dir=DIRTY_DIR)
    DIRTY_DIR.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(target))
    entity_data.stash(file_id, target)

    raw_source = RAW_DIR / f"{file_id}.txt"
    if not raw_source.exists():
        raw_source = target / "raw.txt"
    if raw_source.exists():
        entity = ensure_entity_dir(file_id)
        write_text_atomic(entity.raw_path, raw_source.read_text(encoding="utf-8", errors="replace"))

    if queue:
        try:
            from db import mark_pending_for_file

            mark_pending_for_file(file_id)
        except Exception as exc:
            print(f"[dirty] DB queue skipped: {file_id} ({exc})")

    # Moving to dirty/ takes the entity out of library/ just like trash_book()
    # does, but unlike trash_book() (which calls purge_book_from_indexes(),
    # see core/trash_ops.py) this never removed the FTS search document --
    # the book kept showing up in search results and 404ing when clicked.
    try:
        from core.library_search import delete_search_document

        delete_search_document(file_id)
    except Exception as exc:
        print(f"[dirty] search index purge skipped: {file_id} ({exc})")

    print(f"[dirty] moved {file_id} -> {target}")
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description="Move library/<file_id> to dirty/ and queue regeneration")
    parser.add_argument("file_id")
    parser.add_argument("--no-queue", action="store_true", help="do not mark the file pending in DB")
    args = parser.parse_args()
    mark_library_dirty(args.file_id, queue=not args.no_queue)


if __name__ == "__main__":
    main()
