"""
SCRIPT_CLASS: operational command
DESTRUCTIVE: regenerates library output .txt and metadata files; raw files untouched
DRY_RUN_DEFAULT: no (applies by default; use --file-id to limit scope)
MANAGE_REGISTERED: no (called internally by manage.py rebuild / rebuild-all pipeline)

Rebuild library entities from raw/ using version-based invalidation."""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Windows cp949 콘솔에서 emoji 포함 파일명 print 시 UnicodeEncodeError 방지
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

from core.library_store import ensure_entity_dir, write_text_atomic  # noqa: E402
from core.raw_metadata import ensure_raw_metadata, load_library_meta, load_raw, needs_reprocess  # noqa: E402
from core.settings import LOG_DIR, RAW_DIR, ensure_dirs  # noqa: E402
from core.versions import CRAWL_VERSION, PIPELINE_VERSION  # noqa: E402

REBUILD_LOCK = LOG_DIR / "rebuild.lock"


_SPLIT_ORIGIN_RE = re.compile(r'split from ([\w가-힣]+)')
_SPLIT_ORIGIN_HEADER_SCAN_BYTES = 4096


def _find_split_origin_ids(raw_dir: Path) -> set[str]:
    """file_ids that other raw files declare themselves split from.

    A manually-split raw file carries a 'source: "... split from
    <origin_id> ..."' lineage marker in its YAML header. The origin file's
    content now lives entirely in its split children, so its own library
    entry is a redundant (and sometimes stale-titled) duplicate -- see
    DEVLOG [Cleaning P13]. Only the header is scanned, not the whole file,
    since raw/ can be hundreds of MB and the marker always appears there.
    """
    origins: set[str] = set()
    for path in raw_dir.glob("*.txt"):
        try:
            with path.open("r", encoding="utf-8", errors="replace") as f:
                head = f.read(_SPLIT_ORIGIN_HEADER_SCAN_BYTES)
        except OSError:
            continue
        m = _SPLIT_ORIGIN_RE.search(head)
        if m:
            origins.add(m.group(1))
    return origins


def _raw_paths(file_id: str = "") -> list[Path]:
    if file_id:
        for ext in (".txt", ".thread.txt"):
            path = RAW_DIR / f"{file_id}{ext}"
            if path.exists():
                return [path]
        return []
    if not RAW_DIR.exists():
        return []
    # glob("*.txt") already includes "<id>.thread.txt" (it ends in .txt).
    all_paths = sorted(RAW_DIR.glob("*.txt"), key=lambda p: p.name.casefold())
    split_origin_ids = _find_split_origin_ids(RAW_DIR)
    if split_origin_ids:
        all_paths = [p for p in all_paths if p.stem not in split_origin_ids]
    return all_paths


def _sync_raw_to_library(raw_path: Path):
    doc = load_raw(raw_path)
    file_id = doc.file_id or raw_path.stem
    crawl_version = doc.meta.get("crawl_version")
    if crawl_version in (None, ""):
        crawl_version = 0
    text = ensure_raw_metadata(doc.text, file_id, source=doc.meta.get("source") or "", crawl_version=crawl_version)
    if text != doc.text:
        write_text_atomic(raw_path, text)
        doc = load_raw(raw_path)
    entity = ensure_entity_dir(file_id)
    return doc, entity


def rebuild_all(
    *,
    force: bool = False,
    only_changed: bool = False,
    file_id: str = "",
    ids: list | None = None,
    limit: int = 0,
    progress_callback=None,
    update_index: bool = True,
) -> int:
    ensure_dirs()
    from db import process_library_file
    from core.index_ops import sync_library_index

    REBUILD_LOCK.write_text(str(int(time.time())), encoding="utf-8")
    changed = 0
    changed_ids: list[str] = []
    try:
        if ids:
            paths = [p for fid in ids for p in _raw_paths(fid.strip())]
        else:
            paths = _raw_paths(file_id)
        total = len(paths)
        for idx, raw_path in enumerate(paths):
            if progress_callback:
                progress_callback(idx, total, raw_path.stem)
            if not raw_path.exists():
                print(f"[SKIP] {raw_path.name} — file disappeared, skipping")
                continue
            doc, entity = _sync_raw_to_library(raw_path)
            lib_meta = load_library_meta(entity.id)
            # Checks both signals during the file_state migration's transition
            # window (2026-08-28): consolidated.flag for entries not yet
            # backfilled, core.file_state for everything going forward --
            # never just one, so a not-yet-backfilled legacy entry can't
            # silently regress to "looks fine, rebuild proceeds" and clobber
            # merged content.
            from core.file_state import is_absorbing_canonical
            if (entity.root / "consolidated.flag").exists() or is_absorbing_canonical(entity.id):
                # Merged into another canonical entry -- rebuild can't fix this
                # entry's own data (see DEVLOG [Postype Extract P2] Part①: this
                # used to be a silent no-op that still looked like success).
                print(f"[SKIP] {entity.id} — consolidated.flag (merged elsewhere); use recrawl instead")
                continue
            should_process = force or not only_changed or needs_reprocess(doc.meta, lib_meta)
            if not should_process:
                continue
            print(f"[REBUILD] {entity.id} crawl={doc.meta.get('crawl_version')} pipeline={lib_meta.get('pipeline_version', 0)}")
            if process_library_file(entity.id, update_index=False):
                changed += 1
                changed_ids.append(entity.id)
            if limit and changed >= limit:
                break
        if update_index:
            # Scoped rebuilds (ids= given) sync only what actually changed --
            # a rebuild of a handful of books must not pay full-library
            # reindex cost. Unscoped sweeps (--force/--rebuild-all) still do
            # the full rescan. See DEVLOG [Cleaning P16].
            result = sync_library_index(ids=changed_ids if ids else None)
            print(f"[INDEX] library/index.json + library.db refreshed ({result.documents} documents)")
        return changed
    finally:
        try:
            REBUILD_LOCK.unlink()
        except OSError:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Rebuild library/ from raw/ with version invalidation")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rebuild", action="store_true", help="rebuild all raw files")
    mode.add_argument("--force", action="store_true", help="ignore versions and rebuild all raw files")
    mode.add_argument("--only-changed", action="store_true", help="rebuild only outdated raw/library pairs")
    parser.add_argument("--file", dest="file_id", default="", help="rebuild one file_id")
    parser.add_argument("--ids", default="", help="comma-separated file_ids to rebuild (overrides --file)")
    parser.add_argument("--limit", type=int, default=0, help="maximum processed files")
    args = parser.parse_args()

    ids = [x.strip() for x in args.ids.split(",") if x.strip()] if args.ids else []
    if not (args.rebuild or args.force or args.only_changed or args.file_id or ids):
        parser.error("choose --rebuild, --force, --only-changed, --file, or --ids")

    changed = rebuild_all(
        force=args.force,
        only_changed=args.only_changed and not args.force,
        file_id=args.file_id,
        ids=ids or None,
        limit=max(0, args.limit),
    )
    print(f"[DONE] rebuilt: {changed} (crawl_version={CRAWL_VERSION}, pipeline_version={PIPELINE_VERSION})")


if __name__ == "__main__":
    main()
