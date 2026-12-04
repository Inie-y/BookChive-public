"""
SCRIPT_CLASS: operational command
DESTRUCTIVE: writes new raw/ files per split group; originals untouched until --apply
DRY_RUN_DEFAULT: yes (--apply to write)
MANAGE_REGISTERED: yes — manage.py split-all [--apply] [--rebuild]

Scan every raw file and split any that contain chapters from multiple distinct series.
Useful after a consolidate run where short stories (단편/중편) were incorrectly merged.
"""

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.settings import RAW_DIR, LIBRARY_DIR
from scripts.split_series import _load_split_groups, split_series


def _plan_item_id(file_id: str) -> str:
    return hashlib.sha1(file_id.encode("utf-8")).hexdigest()[:12]


def _load_title_index() -> dict[str, str]:
    """Return file_id → display title from library/index.json."""
    idx_path = LIBRARY_DIR / "index.json"
    if not idx_path.exists():
        return {}
    try:
        data = json.loads(idx_path.read_text(encoding="utf-8"))
        items = data if isinstance(data, list) else data.get("items") or data.get("books") or []
        return {
            str(b.get("id") or b.get("file_id") or b.get("fileId") or ""): str(b.get("title") or "")
            for b in items if isinstance(b, dict)
        }
    except Exception:
        return {}


def build_split_all_plan() -> dict:
    """Scan all raw files and return a structured plan for those with >1 series group."""
    title_index = _load_title_index()
    items = []

    for raw_path in sorted(RAW_DIR.glob("*.txt")):
        file_id = raw_path.stem
        _, _, _, _, groups = _load_split_groups(file_id)
        if len(groups) <= 1:
            continue

        total_chapters = sum(len(chs) for chs in groups.values())
        group_summaries = [
            f"{(k[1:] if k.startswith('_') else k)} ({len(chs)}화)"
            for k, chs in sorted(groups.items(), key=lambda x: -len(x[1]))
        ]

        display_title = title_index.get(file_id) or file_id
        items.append({
            "itemId":    _plan_item_id(file_id),
            "targetId":  file_id,
            "title":     display_title,
            "summary":   f"{total_chapters}화 → {len(groups)}개 분리",
            "before": {
                "sourceId":      file_id,
                "sourcePath":    raw_path.name,
                "totalChapters": total_chapters,
                "groupCount":    len(groups),
            },
            "after": {
                "groups": group_summaries,
            },
            "actions": [
                f"split into {len(groups)} raw files",
                "keep original raw unchanged",
            ],
            "warnings":  ["_misc bucket may need manual review"] if "_misc" in groups else [],
            "applyArgs": {"fileId": file_id},
            "status":    "pending",
        })

    plan_seed = json.dumps([it["itemId"] for it in items], sort_keys=True).encode()
    return {
        "planId":   hashlib.sha1(plan_seed).hexdigest()[:16],
        "opId":     "split-all",
        "title":    "Split all mixed series",
        "summary":  f"{len(items)} file(s) to split",
        "risk":     "high",
        "items":    items,
        "warnings": [],
    }


def split_all_mixed(
    dry_run: bool = True,
    selected_ids: set[str] | None = None,
) -> list[str]:
    """Split every raw file that contains multiple series groups.

    Returns list of newly created file IDs (empty when dry_run=True).
    selected_ids: restrict to plan itemIds; None means all candidates.
    """
    plan = build_split_all_plan()
    items = plan.get("items") or []

    if not items:
        print("No mixed-series files found.")
        return []

    print(f"\n[SPLIT-ALL] {len(items)} candidate file(s)\n")

    created_all: list[str] = []
    for item in items:
        if selected_ids is not None and item["itemId"] not in selected_ids:
            continue
        file_id = item["targetId"]
        print(f"\n── {file_id}  ({item['summary']})")
        created = split_series(file_id, dry_run=dry_run)
        created_all.extend(created)

    if dry_run:
        print(f"\n[DRY-RUN] pass --apply to create the files above.")
    else:
        print(f"\n[DONE] {len(created_all)} new raw file(s) created.")

    return created_all


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Split all mixed-series raw files.")
    parser.add_argument("--apply",   action="store_true", help="write files (default: dry-run)")
    parser.add_argument("--rebuild", action="store_true", help="rebuild library after split")
    args = parser.parse_args()

    created = split_all_mixed(dry_run=not args.apply)

    if created and args.rebuild:
        from scripts.rebuild_helpers import rebuild_ids
        rebuild_ids(created)
