"""
SCRIPT_CLASS: operational command
DESTRUCTIVE: moves library entity dirs to dirty/ (reversible via manage.py dirty restore)
DRY_RUN_DEFAULT: yes (--apply to move)
MANAGE_REGISTERED: yes — manage.py clean-dupes

Move duplicate generated library entities to dirty/ deterministically."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import book_text  # noqa: E402
from core.pipeline import normalize_title_for_pipeline  # noqa: E402
from core.settings import DIRTY_DIR, ensure_dirs  # noqa: E402
from core import book_meta_store, entity_data  # noqa: E402
from core.library_store import scan_library_entities  # noqa: E402


def _entity_info(entity) -> dict:
    meta = book_meta_store.read(entity.id) or {}
    book = meta.get("book") if isinstance(meta.get("book"), dict) else {}
    title = book.get("title") or entity.id
    author = book.get("author") or ""
    chapters = meta.get("chapters") if isinstance(meta.get("chapters"), list) else []
    try:
        text_len = book_text.stat(entity.output_path).st_size if book_text.exists(entity.output_path) else 0
    except OSError:
        text_len = 0
    key = f"{str(author).casefold()}::{normalize_title_for_pipeline(title)}"
    return {
        "entity": entity,
        "key": key,
        "title": title,
        "author": author,
        "chapter_count": len(chapters),
        "text_len": text_len,
        "has_episode_meta": any(ch.get("episode_no") or ch.get("order") for ch in chapters if isinstance(ch, dict)),
    }


def _quality_key(info: dict) -> tuple:
    return (
        int(info["chapter_count"]),
        int(info["text_len"]),
        1 if info["has_episode_meta"] else 0,
        str(info["entity"].id),
    )


def _duplicate_item_id(key: str) -> str:
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _duplicate_groups(include_singletons: bool = False) -> list[tuple[str, list[dict], dict]]:
    ensure_dirs()
    groups = defaultdict(list)
    for entity in scan_library_entities():
        if not book_text.exists(entity.output_path):
            continue
        info = _entity_info(entity)
        if not info["key"].endswith("::"):
            groups[info["key"]].append(info)

    result: list[tuple[str, list[dict], dict]] = []
    for key, infos in sorted(groups.items()):
        if len(infos) < 2:
            continue
        if not include_singletons and max(info["chapter_count"] for info in infos) <= 1:
            continue
        keep = max(infos, key=_quality_key)
        result.append((key, infos, keep))
    return result


def build_duplicate_library_plan(include_singletons: bool = False) -> dict:
    items = []
    for key, infos, keep in _duplicate_groups(include_singletons=include_singletons):
        duplicates = [info for info in infos if info["entity"].id != keep["entity"].id]
        items.append({
            "itemId": _duplicate_item_id(key),
            "targetId": keep["entity"].id,
            "title": str(keep["title"] or keep["entity"].id),
            "summary": f"keep {keep['entity'].id}, move {len(duplicates)} duplicate(s) to dirty/",
            "before": {
                "entryIds": [info["entity"].id for info in infos],
                "author": keep["author"],
                "key": key,
            },
            "after": {
                "keepId": keep["entity"].id,
                "moveToDirty": [info["entity"].id for info in duplicates],
            },
            "actions": [f"move library/{info['entity'].id} to dirty/" for info in duplicates],
            "warnings": [],
            "applyArgs": {"key": key},
            "status": "pending",
        })
    return {
        "planId": hashlib.sha1(json.dumps(
            [(it["itemId"], it["after"]["moveToDirty"]) for it in items],
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")).hexdigest()[:16],
        "opId": "clean-dupes",
        "title": "Clean duplicate library entries",
        "summary": f"{len(items)} duplicate group(s) found",
        "risk": "high",
        "items": items,
    }


def clean_duplicate_library(
    apply: bool = False,
    include_singletons: bool = False,
    include_keys: set[str] | None = None,
) -> tuple[int, int]:
    duplicate_groups = 0
    moved = 0
    for key, infos, keep in _duplicate_groups(include_singletons=include_singletons):
        if include_keys is not None and key not in include_keys:
            continue
        duplicate_groups += 1
        print(f"[DUPLICATE] keep {keep['entity'].id} ({keep['chapter_count']} chapters, {keep['text_len']} bytes)")
        for info in infos:
            entity = info["entity"]
            if entity.id == keep["entity"].id:
                continue
            target = DIRTY_DIR / f"{entity.id}.duplicate.{int(time.time())}"
            print(f"  -> dirty {entity.id}")
            if apply:
                if target.exists():
                    target = target.with_name(target.name + f".{moved + 1}")
                shutil.move(str(entity.root), str(target))
                entity_data.stash(entity.id, target)
            moved += 1
    return duplicate_groups, moved


def main() -> None:
    parser = argparse.ArgumentParser(description="Move duplicate generated library entities to dirty/")
    parser.add_argument("--apply", action="store_true", help="actually move duplicate folders")
    parser.add_argument(
        "--include-singletons",
        action="store_true",
        help="also consider groups where every duplicate has only one chapter",
    )
    args = parser.parse_args()
    groups, moved = clean_duplicate_library(apply=args.apply, include_singletons=args.include_singletons)
    mode = "applied" if args.apply else "dry-run"
    print(f"[DONE] {mode}: duplicate_groups={groups}, duplicates_to_dirty={moved}")


if __name__ == "__main__":
    main()
