"""
SCRIPT_CLASS: one-time migration
DESTRUCTIVE: writes metadata.json (cover/images fields only); raw files untouched
DRY_RUN_DEFAULT: yes (--apply to write)
MANAGE_REGISTERED: yes — manage.py backfill-covers

Backfill missing book cover metadata from existing library image refs.

Default mode is dry-run. This script does not download external images; it only
uses image references already present in metadata.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import book_meta_store  # noqa: E402
from core.library_index import write_library_index  # noqa: E402
from core.library_store import scan_library_entities, write_text_atomic  # noqa: E402
from core.raw_metadata import _upsert_front_matter  # noqa: E402
from core.settings import RAW_DIR  # noqa: E402


def _candidate_cover(meta: dict[str, Any]) -> str:
    book = meta.get("book") if isinstance(meta.get("book"), dict) else {}
    images = book.get("images") or meta.get("images") or []
    if not isinstance(images, list):
        return ""
    for value in images:
        cover = str(value or "").strip()
        if cover:
            return cover
    return ""


from scripts._plan_common import plan_item_id as _item_id


def build_backfill_covers_plan(limit: int = 200) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    scanned = 0
    for entity in scan_library_entities():
        if limit and scanned >= limit:
            break
        scanned += 1
        meta = book_meta_store.read(entity.id) or {}
        book = meta.get("book") if isinstance(meta.get("book"), dict) else {}
        if str(book.get("cover") or meta.get("cover") or "").strip():
            continue
        cover = _candidate_cover(meta)
        if not cover:
            continue
        items.append({
            "itemId": _item_id(entity.id, cover),
            "targetId": entity.id,
            "title": str(book.get("title") or entity.id),
            "summary": f"set cover -> {cover}",
            "before": {"fileId": entity.id, "cover": ""},
            "after": {"cover": cover},
            "actions": [
                "write book.cover in the stored facts",
                "upsert cover in raw frontmatter when raw exists",
                "rebuild library index after apply",
            ],
            "warnings": [],
            "applyArgs": {"fileId": entity.id, "cover": cover},
            "status": "pending",
        })
    return {
        "planId": hashlib.sha1(json.dumps(
            [(it["targetId"], it["after"]["cover"]) for it in items],
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")).hexdigest()[:16],
        "opId": "backfill-covers",
        "title": "Backfill covers",
        "summary": f"{len(items)} cover candidate(s)",
        "risk": "medium",
        "items": items,
        "warnings": [f"preview limited to first {limit} library item(s)"] if limit and scanned >= limit else [],
    }


def apply_backfill_covers(file_ids: set[str] | None = None, *, limit: int = 0) -> int:
    updated = 0
    scanned = 0
    for entity in scan_library_entities():
        if limit and scanned >= limit:
            break
        scanned += 1
        if file_ids is not None and entity.id not in file_ids:
            continue
        meta = book_meta_store.read(entity.id) or {}
        book = meta.get("book")
        if not isinstance(book, dict):
            continue
        if str(book.get("cover") or meta.get("cover") or "").strip():
            continue
        cover = _candidate_cover(meta)
        if not cover:
            continue
        book["cover"] = cover
        book_meta_store.write(entity.id, meta)

        raw_path = RAW_DIR / f"{entity.id}.txt"
        if not raw_path.exists():
            raw_path = RAW_DIR / f"{entity.id}.thread.txt"
        if raw_path.exists():
            raw_text = raw_path.read_text(encoding="utf-8", errors="replace")
            patched = _upsert_front_matter(raw_text, {"cover": cover})
            if patched != raw_text:
                write_text_atomic(raw_path, patched)

        updated += 1
        print(f"[COVER] {entity.id}: {cover}")

    if updated:
        write_library_index()
    return updated


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill missing book covers from existing image refs")
    parser.add_argument("--apply", action="store_true", help="write metadata/raw changes")
    parser.add_argument("--dry-run", action="store_true", help="preview only")
    parser.add_argument("--limit", type=int, default=200, help="max library entities to scan in preview/apply")
    parser.add_argument("file_ids", nargs="*", help="optional library ids to apply")
    args = parser.parse_args()

    if args.apply:
        updated = apply_backfill_covers(set(args.file_ids) if args.file_ids else None, limit=max(0, args.limit))
        print(f"[APPLIED] covers updated={updated}")
        return

    plan = build_backfill_covers_plan(limit=max(0, args.limit))
    for item in plan["items"]:
        print(f"[COVER] {item['targetId']}: {item['after']['cover']}")
    print(f"[DRY-RUN] {plan['summary']}")
    if plan.get("warnings"):
        for warning in plan["warnings"]:
            print(f"[WARN] {warning}")
    print("Run with --apply to write changes.")


if __name__ == "__main__":
    main()
