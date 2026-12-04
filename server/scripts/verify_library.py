"""
SCRIPT_CLASS: validation/audit
DESTRUCTIVE: no (read-only; reports coverage gaps and inconsistencies)
DRY_RUN_DEFAULT: n/a (report-only)
MANAGE_REGISTERED: yes — manage.py verify [--sort] [--tags] [--links]

Library verification script.

Covers three data quality checks:
  1. raw → output coverage: every raw file should have a library entry
  2. Series grouping sanity: groups with multiple authors flagged as potential over-merge
  3. Chapter sort order: episodes should be monotonically increasing

Usage:
  python scripts/verify_library.py           # all checks
  python scripts/verify_library.py --raw     # raw → output only
  python scripts/verify_library.py --groups  # series grouping only
  python scripts/verify_library.py --sort    # chapter sort only
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import book_text  # noqa: E402
from core import book_meta_store
from core.settings import LIBRARY_DIR, RAW_DIR, SERIES_DIR
from core.raw_metadata import split_front_matter


# ── helpers ──────────────────────────────────────────────────────────────────

def _load_meta(entity_dir: Path) -> dict:
    stored = book_meta_store.read(entity_dir.name)
    if stored is not None:
        return stored
    out_path = entity_dir / "output.txt"
    if book_text.exists(out_path):
        try:
            meta, _ = split_front_matter(book_text.read(out_path))
            return meta
        except Exception:
            pass
    return {}


def _episode_key(title: str) -> float:
    t = str(title or "").lstrip()
    # Skip footnotes/purchase notes (lines starting with * or #)
    if t.startswith(("*", "#")):
        return float("inf")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:화|편|장|회|$)", t)
    if m:
        return float(m.group(1))
    m = re.search(r"(\d+(?:\.\d+)?)", t)
    if m:
        return float(m.group(1))
    return float("inf")


# ── check 1: raw → output coverage ───────────────────────────────────────────

def _series_covered_file_ids() -> set[str]:
    """Return raw file_ids that are covered by a series-merged library entry.

    A file_id is "covered" when its series registry entry exists AND that series
    has at least one canonical library entity (i.e. a lib dir whose file_id appears
    in the series sources).
    """
    series_dir = SERIES_DIR
    if not series_dir.exists():
        return set()
    lib_ids = {p.name for p in LIBRARY_DIR.iterdir() if p.is_dir()} if LIBRARY_DIR.exists() else set()
    covered: set[str] = set()
    for sr_file in series_dir.glob("*.json"):
        try:
            data = json.loads(sr_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        sources = data.get("sources") or []
        fids_in_series = {str(s.get("file_id") or "") for s in sources if s.get("file_id")}
        # Covered if: any file_id has its own lib entry (CASE B)
        # OR the series has a canonical_lib_id pointing to a lib entry (CASE A)
        canonical = str(data.get("canonical_lib_id") or "")
        if (fids_in_series & lib_ids) or (canonical and canonical in lib_ids):
            covered |= fids_in_series
    return covered


def check_raw_coverage(verbose: bool = False) -> int:
    issues = 0
    if not RAW_DIR.exists():
        print("[raw-coverage] raw/ does not exist — skip")
        return 0

    # Use frontmatter file_id when available (handles .thread.txt → no .thread in lib dir)
    raw_ids: set[str] = set()
    for p in RAW_DIR.glob("*.txt"):
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
            meta, _ = split_front_matter(text)
            fid = str(meta.get("file_id") or "").strip()
        except Exception:
            fid = ""
        raw_ids.add(fid or p.stem)

    lib_ids = {p.name for p in LIBRARY_DIR.iterdir() if p.is_dir()} if LIBRARY_DIR.exists() else set()
    # Raw files absorbed into a series-merged entry are covered even without own lib dir
    series_covered = _series_covered_file_ids()

    missing_output = []
    pending_thread = []  # tw_ files with no output (thread display format pending)
    for fid in sorted(raw_ids):
        if fid in lib_ids:
            out = LIBRARY_DIR / fid / "output.txt"
            if not book_text.exists(out):
                if fid.startswith("tw_"):
                    pending_thread.append(fid)
                else:
                    missing_output.append(f"{fid} (dir exists, no output.txt)")
        elif fid not in series_covered:
            missing_output.append(fid)

    if pending_thread:
        print(f"[raw-coverage] {len(pending_thread)} Twitter thread file(s) pending display format decision (DEVLOG)")
    if missing_output:
        print(f"[raw-coverage] {len(missing_output)} raw file(s) missing library output:")
        for f in missing_output[:20]:
            print(f"  ✗ {f}")
        if len(missing_output) > 20:
            print(f"  ... and {len(missing_output) - 20} more")
        issues += len(missing_output)
    else:
        series_count = len(series_covered & raw_ids)
        print(f"[raw-coverage] OK — all {len(raw_ids)} raw files have output "
              f"(series-merged: {series_count}, thread-pending: {len(pending_thread)})")

    return issues


# ── check 2: series grouping sanity ──────────────────────────────────────────

def check_grouping(verbose: bool = False) -> int:
    if not LIBRARY_DIR.exists():
        print("[grouping] library/ does not exist — skip")
        return 0

    # Group entities by normalized series key (title without episode suffix)
    from core.pipeline import normalize_title_for_pipeline

    groups: dict[str, list[dict]] = {}
    for entity_dir in sorted(LIBRARY_DIR.iterdir()):
        if not entity_dir.is_dir():
            continue
        meta = _load_meta(entity_dir)
        title = str(meta.get("title") or entity_dir.name)
        author = str(meta.get("author") or "")
        key = normalize_title_for_pipeline(title)
        if not key:
            key = title.casefold()
        groups.setdefault(key, []).append({"id": entity_dir.name, "title": title, "author": author})

    issues = 0
    for key, items in sorted(groups.items()):
        authors = {i["author"] for i in items if i["author"]}
        if len(authors) > 1:
            print(f"[grouping] WARN multi-author group '{key}':")
            for it in items:
                print(f"  {it['id']}  author={it['author']!r}  title={it['title']!r}")
            issues += 1
        elif verbose and len(items) > 1:
            print(f"[grouping] group '{key}' — {len(items)} entries, author={next(iter(authors), '?')!r}")

    if issues == 0:
        print(f"[grouping] OK — {len(groups)} series groups, no cross-author merges detected")
    else:
        print(f"[grouping] {issues} suspicious group(s) found")

    return issues


# ── check 3: chapter sort order ──────────────────────────────────────────────

def _distinct_series_bases(titles: list[str]) -> int:
    """Count distinct base-title patterns (strip trailing numbers) — detects multi-series entries."""
    bases: set[str] = set()
    for t in titles:
        base = re.sub(r"[\s_-]*\d+.*$", "", t).strip()
        if base:
            bases.add(base.casefold())
    return len(bases)


def check_sort_order(verbose: bool = False) -> int:
    if not LIBRARY_DIR.exists():
        print("[sort-order] library/ does not exist — skip")
        return 0

    issues = 0
    for entity_dir in sorted(LIBRARY_DIR.iterdir()):
        if not entity_dir.is_dir():
            continue
        meta = _load_meta(entity_dir)
        chapters = meta.get("chapters") or []
        if not chapters:
            continue
        titles = [str(c.get("title") or c) if isinstance(c, dict) else str(c) for c in chapters]

        # Skip multi-series entries: episode numbers restart by design
        if _distinct_series_bases(titles) >= 3:
            continue

        keys = [_episode_key(t) for t in titles]
        has_numeric = any(k < float("inf") for k in keys)
        if not has_numeric:
            continue
        numeric_keys = [k for k in keys if k < float("inf")]
        for i in range(1, len(numeric_keys)):
            if numeric_keys[i] < numeric_keys[i - 1]:
                print(f"[sort-order] WARN {entity_dir.name}: ep {numeric_keys[i-1]} before {numeric_keys[i]}")
                issues += 1
                break

    if issues == 0:
        print(f"[sort-order] OK — no ordering anomalies detected")
    else:
        print(f"[sort-order] {issues} entity/entities with out-of-order chapters")

    return issues


# ── main ─────────────────────────────────────────────────────────────────────

def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    except Exception:
        pass

    parser = argparse.ArgumentParser(description="Verify BookChive library integrity")
    parser.add_argument("--raw",    action="store_true", help="raw → output coverage only")
    parser.add_argument("--groups", action="store_true", help="series grouping check only")
    parser.add_argument("--sort",   action="store_true", help="chapter sort order only")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    run_all = not (args.raw or args.groups or args.sort)
    total_issues = 0

    if run_all or args.raw:
        total_issues += check_raw_coverage(verbose=args.verbose)
    if run_all or args.groups:
        total_issues += check_grouping(verbose=args.verbose)
    if run_all or args.sort:
        total_issues += check_sort_order(verbose=args.verbose)

    if total_issues:
        print(f"\n총 {total_issues}개 이슈 발견.")
        sys.exit(1)
    else:
        print("\n모든 검증 통과.")


if __name__ == "__main__":
    main()
