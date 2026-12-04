"""
SCRIPT_CLASS: operational command
DESTRUCTIVE: rewrites library output .txt files (removes duplicate chapters); raw files untouched
DRY_RUN_DEFAULT: yes (--apply to write)
MANAGE_REGISTERED: yes — manage.py cleanup-chapters

Structured duplicate-chapter cleanup plan for Admin preview/apply."""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import book_text  # noqa: E402
from core.cluster import deduplicate_chunks  # noqa: E402
from core.merge import cleanup_duplicate_chapters, parse_existing_output  # noqa: E402
from core.settings import LIBRARY_DIR  # noqa: E402


def _dry_check_chapters(out_path: Path) -> tuple[bool, int, str | None]:
    chunks = parse_existing_output(out_path)
    if not chunks:
        return False, 0, None
    deduped = deduplicate_chunks(chunks)
    n_removed = len(chunks) - len(deduped)
    return n_removed > 0, n_removed, None


def _targets(book_id: str | None = None, *, limit: int = 0) -> Iterator[Path]:
    if book_id:
        p = LIBRARY_DIR / book_id / "output.txt"
        if book_text.exists(p):
            yield p
        return
    seen = 0
    for bid in sorted(book_text.library_ids()):
        if limit and seen >= limit:
            break
        seen += 1
        yield LIBRARY_DIR / bid / "output.txt"


from scripts._plan_common import plan_item_id as _item_id


def build_cleanup_chapters_plan(book_id: str | None = None, *, limit: int = 0) -> dict:
    items: list[dict] = []
    warnings: list[str] = []
    if book_id and not book_text.exists(LIBRARY_DIR / book_id / "output.txt"):
        warnings.append(f"not found: {book_id}")

    scanned = 0
    for out_path in _targets(book_id, limit=limit):
        scanned += 1
        changed, n_removed, err = _dry_check_chapters(out_path)
        if err:
            warnings.append(f"{out_path.parent.name}: {err}")
            continue
        if not changed and not n_removed:
            continue
        bid = out_path.parent.name
        items.append({
            "itemId": _item_id(bid),
            "targetId": bid,
            "title": bid,
            "summary": f"remove {n_removed} duplicate chapter(s)",
            "before": {"bookId": bid, "path": str(out_path), "duplicates": n_removed},
            "after": {"bookId": bid, "removed": n_removed},
            "actions": [f"rewrite library/{bid}/output.txt without duplicate chapters"],
            "warnings": [],
            "applyArgs": {"bookId": bid},
            "status": "pending",
        })
    if limit and not book_id:
        warnings.append(f"preview limited to first {limit} output file(s)")

    return {
        "planId": hashlib.sha1(json.dumps(
            [(it["itemId"], it["after"]["removed"]) for it in items],
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")).hexdigest()[:16],
        "opId": "cleanup-chapters",
        "title": "Clean duplicate chapters",
        "summary": f"{len(items)} file(s) with duplicate chapters from {scanned} scanned",
        "risk": "high",
        "items": items,
        "warnings": warnings,
    }


def apply_cleanup_chapters(book_ids: set[str] | None = None, *, limit: int = 0) -> tuple[int, int]:
    total_removed = 0
    changed_files = 0
    for out_path in _targets(None, limit=limit if book_ids is None else 0):
        bid = out_path.parent.name
        if book_ids is not None and bid not in book_ids:
            continue
        changed, n_removed, err = cleanup_duplicate_chapters(out_path)
        if err:
            print(f"[WARN] {bid}: {err}")
        elif changed or n_removed:
            print(f"[FIXED] {bid}  removed={n_removed}")
            total_removed += n_removed
            changed_files += 1
    return changed_files, total_removed
