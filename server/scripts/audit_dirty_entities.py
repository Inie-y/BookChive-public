"""
SCRIPT_CLASS: read-only report
DESTRUCTIVE: no -- never writes, moves, or deletes anything
MANAGE_REGISTERED: yes -- manage.py audit-dirty

Classify every dirty/<file_id> directory by whether raw/<file_id>.txt (or
.thread.txt) still exists and whether the dirty/ copy itself carries parsed
content, to distinguish content genuinely at risk of loss from safely
isolated duplicates.

DEVLOG [Bug P2]: dirty/ has accumulated 1,000+ entries with no way to tell
apart "mistakenly isolated valid content" (raw/ source is gone, so the
dirty/ copy IS the only surviving version -- this happened once already,
see the samplegall incident) from "correctly isolated" (raw/ still exists,
nothing is at risk). This script only reports; it never recovers anything
-- any bulk restoration must be a separate, explicitly user-approved step.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.settings import DIRTY_DIR, RAW_DIR  # noqa: E402


@dataclass
class DirtyEntry:
    file_id: str
    category: str
    chapter_count: int
    title: str
    reason: str
    author: str = ""
    # Filled in only by cross_check_against_library() (a separate, optional
    # second pass over orphan_valid_content entries) -- see devlogs/TODO.md
    # [Bug P2] dirty/: raw/ presence alone can't tell "content already safely
    # merged into a different library id" (the samplegall pattern) from a
    # truly unique surviving copy.
    already_in_library: bool = False
    library_match_ids: list[str] = field(default_factory=list)
    # Author-blank/"Unknown" entries can never satisfy the author+title key
    # above, so cross_check_against_library() also tries a title-only
    # lookup for them -- kept in a separate, lower-confidence field rather
    # than folded into already_in_library/library_match_ids, since a title
    # collision between two unrelated works is a real (if rare) risk and
    # this script's whole job is to flag "needs a human look", not to
    # silently mark something safe. See devlogs/TODO.md [Bug P2] dirty/.
    title_only_candidate_ids: list[str] = field(default_factory=list)


from scripts._console import safe_print as _safe_print


def _has_raw(file_id: str) -> bool:
    return any((RAW_DIR / f"{file_id}{ext}").exists() for ext in (".txt", ".thread.txt"))


def _read_metadata(entity_dir: Path) -> dict | None:
    meta_path = entity_dir / "metadata.json"
    if not meta_path.exists():
        return None
    try:
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return None


def classify_entry(entity_dir: Path) -> DirtyEntry:
    file_id = entity_dir.name
    has_raw = _has_raw(file_id)
    meta = _read_metadata(entity_dir)
    chapter_count = 0
    title = ""
    author = ""
    if meta:
        chapters = meta.get("chapters") or []
        chapter_count = len(chapters)
        book = meta.get("book") or {}
        title = str(book.get("title") or "")
        author = str(book.get("author") or "")
    has_own_raw_copy = (entity_dir / "raw.txt").exists()

    if has_raw:
        category = "raw_exists"
        reason = "source raw/ still present -- not at risk of loss"
    elif chapter_count > 0:
        category = "orphan_valid_content"
        reason = f"raw/ missing but dirty/ copy has {chapter_count} chapter(s) -- matches the samplegall pattern"
    elif has_own_raw_copy:
        category = "orphan_raw_only"
        reason = "raw/ missing, no parsed metadata, but a raw.txt copy exists in dirty/"
    else:
        category = "no_content"
        reason = "raw/ missing and no usable content found in dirty/ copy"

    return DirtyEntry(
        file_id=file_id, category=category, chapter_count=chapter_count,
        title=title, reason=reason, author=author,
    )


def _library_title_index(library_items: list[dict]) -> dict[tuple[str, str], list[str]]:
    """Map (casefolded author, cluster_base title) -> matching library ids,
    reusing core.cluster.cluster_base() -- the same title-normalization
    already trusted for the Admin merge-suggestion fuzzy matching -- instead
    of a second, independently-drifting title-similarity rule."""
    from core.cluster import cluster_base

    index: dict[tuple[str, str], list[str]] = {}
    for item in library_items:
        author = str(item.get("author") or "").strip().casefold()
        title = str(item.get("title") or "").strip()
        if not author or not title:
            continue
        base, _ = cluster_base(title)
        key = (author, (base or title).casefold())
        index.setdefault(key, []).append(str(item.get("id") or item.get("file_id") or ""))
    return index


def _library_title_only_index(library_items: list[dict]) -> dict[str, list[str]]:
    """Same normalization as _library_title_index(), but keyed by title
    alone -- used only as a fallback for entries whose own author is
    blank/"Unknown", where the author+title key can never match."""
    from core.cluster import cluster_base

    index: dict[str, list[str]] = {}
    for item in library_items:
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        base, _ = cluster_base(title)
        key = (base or title).casefold()
        index.setdefault(key, []).append(str(item.get("id") or item.get("file_id") or ""))
    return index


def cross_check_against_library(entries: list[DirtyEntry], library_items: list[dict] | None = None) -> None:
    """Second pass, read-only: for orphan_valid_content entries only, check
    whether a library item with the same author + fuzzy-matched title
    already exists -- fills in already_in_library/library_match_ids in
    place. A dirty/ copy that matches an existing library entry is very
    likely the samplegall pattern (already safely recovered elsewhere, this
    copy is just an un-swept trace), not a unique surviving copy that needs
    manual recovery.

    Entries with a blank/"Unknown" author can never hit that key, so they
    also get a title-only lookup into title_only_candidate_ids -- a
    lower-confidence signal (single-word/short titles can collide between
    unrelated works) that a human should eyeball, not an automatic
    reclassification to already_in_library.
    """
    from core.cluster import cluster_base

    if library_items is None:
        from core.library_index import load_library_index
        library_items = load_library_index()
    title_index = _library_title_index(library_items)
    title_only_index = _library_title_only_index(library_items)

    for entry in entries:
        if entry.category != "orphan_valid_content" or not entry.title:
            continue
        base, _ = cluster_base(entry.title)
        norm_title = (base or entry.title).casefold()
        author = entry.author.strip()
        if author and author.casefold() != "unknown":
            matches = title_index.get((author.casefold(), norm_title)) or []
            if matches:
                entry.already_in_library = True
                entry.library_match_ids = matches
                continue
        else:
            candidates = title_only_index.get(norm_title) or []
            if candidates:
                entry.title_only_candidate_ids = candidates


def audit_dirty(limit: int = 0) -> list[DirtyEntry]:
    if not DIRTY_DIR.exists():
        return []
    entries = sorted((p for p in DIRTY_DIR.iterdir() if p.is_dir()), key=lambda p: p.name.casefold())
    if limit:
        entries = entries[:limit]
    return [classify_entry(p) for p in entries]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Read-only audit of dirty/ entities -- classify by raw/ presence and content"
    )
    parser.add_argument("--limit", type=int, default=0, help="only scan the first N entries")
    parser.add_argument("--category", default="", help="print file_ids for this category only")
    parser.add_argument(
        "--cross-check-library", action="store_true",
        help="second pass (read-only): for orphan_valid_content, check whether a fuzzy-matched "
             "title+author already exists in library/index.json (the samplegall pattern)",
    )
    parser.add_argument("--out", default="", help="write JSON report to this path")
    args = parser.parse_args()

    results = audit_dirty(limit=args.limit)
    if args.cross_check_library:
        cross_check_against_library(results)

    if args.out:
        Path(args.out).write_text(
            json.dumps([r.__dict__ for r in results], ensure_ascii=False, indent=2), encoding="utf-8",
        )

    by_category: dict[str, list[DirtyEntry]] = {}
    for r in results:
        by_category.setdefault(r.category, []).append(r)

    print(f"[audit-dirty] scanned {len(results)} dirty/ directories")
    for category, items in sorted(by_category.items(), key=lambda kv: -len(kv[1])):
        print(f"  {category}: {len(items)}")

    if args.cross_check_library:
        orphans = by_category.get("orphan_valid_content", [])
        already = sum(1 for r in orphans if r.already_in_library)
        title_only = [r for r in orphans if not r.already_in_library and r.title_only_candidate_ids]
        still_unique = len(orphans) - already - len(title_only)
        print(f"  orphan_valid_content cross-check: {already} already appear in library/index.json "
              f"(likely samplegall pattern), {still_unique} genuinely unique -- need review")
        if title_only:
            print(f"  + {len(title_only)} more have a blank/Unknown author but a title-only candidate "
                  f"match -- lower confidence, review manually (see title_only_candidate_ids in --out JSON):")
            for r in title_only:
                _safe_print(f"    {r.file_id}\t{r.title!r}\t-> {r.title_only_candidate_ids}")

    if args.out:
        print(f"wrote report to {args.out}")

    if args.category:
        print(f"\n--- {args.category} ---")
        for r in by_category.get(args.category, []):
            _safe_print(f"{r.file_id}\t{r.chapter_count} ch\t{r.title}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
