"""
SCRIPT_CLASS: read-only report
DESTRUCTIVE: no -- never writes, moves, or deletes anything
MANAGE_REGISTERED: yes -- manage.py audit-raw-mismatch

devlogs/TODO.md [Bug]: library/<id> 폴더명이 raw/의 실제 파일명과 다른 항목이
더 있을 수 있음 -- discovered via library/1000006_fffffffff0 (real content
was raw/postype_1000006_ffffffff.txt, a different name from an older ID
scheme), which made every reprocessing path that looks up raw/<id>.txt (or
.thread.txt) silently fail with no visible error.

This only reports entries where raw/<id>.txt (or .thread.txt) is missing --
it never guesses which renamed raw file might be the real source, since that
requires per-case human judgment (see the 1000006 recovery, which needed a
manual title/content cross-check against library/index.json). Whether each
reported entry is a genuine ID-scheme drift (like 1000006) or content whose
raw/ was legitimately never kept is for a human to decide case by case.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import book_meta_store  # noqa: E402
from core.settings import LIBRARY_DIR, RAW_DIR  # noqa: E402


@dataclass
class MismatchEntry:
    file_id: str
    chapter_count: int
    title: str
    consolidated: bool


def _has_raw(file_id: str) -> bool:
    return any((RAW_DIR / f"{file_id}{ext}").exists() for ext in (".txt", ".thread.txt"))


def _read_metadata(entity_dir: Path) -> dict | None:
    return book_meta_store.read(entity_dir.name)


def audit_raw_mismatch(limit: int = 0) -> list[MismatchEntry]:
    if not LIBRARY_DIR.exists():
        return []
    entries = sorted((p for p in LIBRARY_DIR.iterdir() if p.is_dir()), key=lambda p: p.name.casefold())
    if limit:
        entries = entries[:limit]

    results: list[MismatchEntry] = []
    for entity_dir in entries:
        file_id = entity_dir.name
        if _has_raw(file_id):
            continue
        meta = _read_metadata(entity_dir)
        chapter_count = 0
        title = ""
        if meta:
            chapters = meta.get("chapters") or []
            chapter_count = len(chapters)
            book = meta.get("book") or {}
            title = str(book.get("title") or "")
        consolidated = (entity_dir / "consolidated.flag").exists()
        results.append(MismatchEntry(
            file_id=file_id, chapter_count=chapter_count, title=title, consolidated=consolidated,
        ))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Read-only audit: library/<id> entries with no matching raw/<id>.txt or .thread.txt"
    )
    parser.add_argument("--limit", type=int, default=0, help="only scan the first N library entries")
    parser.add_argument("--out", default="", help="write JSON report to this path")
    args = parser.parse_args()

    results = audit_raw_mismatch(limit=args.limit)
    print(f"[audit-raw-mismatch] scanned library/, {len(results)} entries have no matching raw/<id> file")
    consolidated_n = sum(1 for r in results if r.consolidated)
    print(f"  of those, {consolidated_n} carry consolidated.flag (expected -- absorbed sources move to dirty/, "
          f"not raw/ renaming drift)")
    print(f"  remaining {len(results) - consolidated_n} are candidates for the 1000006-style ID-scheme drift")

    for r in results:
        if not r.consolidated:
            print(f"  {r.file_id}\t{r.chapter_count} ch\t{r.title}")

    if args.out:
        Path(args.out).write_text(
            json.dumps([r.__dict__ for r in results], ensure_ascii=False, indent=2), encoding="utf-8",
        )
        print(f"wrote report to {args.out}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
