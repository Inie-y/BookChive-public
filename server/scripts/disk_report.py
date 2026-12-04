"""
SCRIPT_CLASS: report
DESTRUCTIVE: no (read-only; prints a report, exits 0 whatever it finds)
DRY_RUN_DEFAULT: n/a
MANAGE_REGISTERED: no (standard library only: python server/scripts/disk_report.py, or npm run lint:disk)

Where does the disk go, and is derived data piling up? Sizes of the folders of data/, and ratios to the source text (raw/*.txt) that
show a derived layer carrying the text again:

  - var/book_meta.db (the facts about every book) against the raw text: facts about a book, never the body (2026-11: every chapter's
    `blocks` were stored there, as much as 97% of the old per-book metadata.json)
  - var/book_body.db (the processed text of every book, compressed) against the raw text: a second copy must stay a fraction of it
  - var/library.db against the raw text: a search index is a fraction of the text times a small constant (2026-11: the index
    swap kept the old text of every rebuild, 7.6x the text)
  - backup/ against a budget, and *.building.* files that a dead index build left behind

--deep also runs FTS5 integrity-check on the search index (a minute: it reads the whole index).
Run it before and after anything that stores a new field, a derived file, an index or a backup.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path

METADATA_MAX_SHARE = 0.10            # var/book_meta.db bytes / raw text bytes (about 0.02 today)
BODY_DB_MAX_SHARE = 0.50             # var/book_body.db (the processed text, compressed) / raw text bytes (about 0.34 today)
SEARCH_DB_MAX_TIMES_TEXT = 2.5       # library.db bytes / raw text bytes (a fresh index is about 1.7)
BACKUP_BUDGET = 1024 ** 3
CACHE_BUDGET = 1024 ** 3
FOLDERS = ("raw", "library", "dirty", "overrides", "series", "translations", "trash", "backup", "var", "cache", "cache_pages", "chrome_profile", "sync")


@dataclass
class Report:
    folders: dict[str, int] = field(default_factory=dict)
    ratios: dict[str, float] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def tree_size(path: Path) -> int:
    total = 0
    for current, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(current, name))
            except OSError:
                pass
    return total


def _txt_bytes(folder: Path) -> int:
    return sum(p.stat().st_size for p in folder.glob("*.txt") if p.is_file()) if folder.is_dir() else 0


def _fts_integrity_problems(db_path: Path) -> list[str]:
    problems: list[str] = []
    conn = sqlite3.connect(str(db_path))          # not mode=ro: SQLite runs the check as an INSERT command, which a read-only connection refuses; nothing is written
    try:
        tables = [r[0] for r in conn.execute("select name from sqlite_master where type='table' and sql like '%fts5%'")]
        for table in tables:
            try:
                conn.execute(f"insert into {table}({table}, rank) values('integrity-check', 1)")
            except sqlite3.DatabaseError as exc:
                problems.append(f"{table}: {exc}")
    finally:
        conn.close()
    return problems


def analyze(data: Path, *, deep: bool = False, backup_budget: int = BACKUP_BUDGET) -> Report:
    data = Path(data)
    report = Report()
    for name in FOLDERS:
        if (data / name).is_dir():
            report.folders[name] = tree_size(data / name)
    raw_text = _txt_bytes(data / "raw")
    meta_db = data / "var" / "book_meta.db"
    if raw_text and meta_db.is_file():
        share = meta_db.stat().st_size / raw_text
        report.ratios["book_meta.db / raw text"] = share
        if share > METADATA_MAX_SHARE:
            report.warnings.append(f"var/book_meta.db is {100 * share:.0f}% of the raw text (limit {METADATA_MAX_SHARE:.0%}): "
                                   "something stores the body, or a structured copy of it, in the book facts again")
    body_db = data / "var" / "book_body.db"
    if raw_text and body_db.is_file():
        share = body_db.stat().st_size / raw_text
        report.ratios["book_body.db / raw text"] = share
        if share > BODY_DB_MAX_SHARE:
            report.warnings.append(f"var/book_body.db is {100 * share:.0f}% of the raw text (limit {BODY_DB_MAX_SHARE:.0%}): "
                                   "the processed text should be compressed and stored once per book")
    search_db = data / "var" / "library.db"
    if raw_text and search_db.is_file():
        times = search_db.stat().st_size / raw_text
        report.ratios["library.db / raw text"] = times
        if times > SEARCH_DB_MAX_TIMES_TEXT:
            report.warnings.append(f"var/library.db is {times:.1f}x the raw text (limit {SEARCH_DB_MAX_TIMES_TEXT}x): stale index entries? run --deep")
    if report.folders.get("backup", 0) > backup_budget:
        report.warnings.append(f"backup/ is {report.folders['backup'] / 1024 ** 2:.0f} MB (budget {backup_budget / 1024 ** 2:.0f} MB): archive or delete old backups")
    caches = sum(report.folders.get(n, 0) for n in ("cache", "cache_pages", "chrome_profile"))
    if caches > CACHE_BUDGET:
        report.warnings.append(f"caches are {caches / 1024 ** 2:.0f} MB (budget {CACHE_BUDGET / 1024 ** 2:.0f} MB)")
    for dead in sorted((data / "var").glob("*.building.*")) if (data / "var").is_dir() else []:
        report.warnings.append(f"a dead index build file is left: {dead.name} ({dead.stat().st_size / 1024 ** 2:.0f} MB)")
    if deep and search_db.is_file():
        report.warnings += [f"search index integrity: {p}" for p in _fts_integrity_problems(search_db)]
    return report


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Sizes of data/ and the ratios that show derived data piling up.")
    parser.add_argument("--data", type=Path, default=Path(__file__).resolve().parents[2] / "data")
    parser.add_argument("--deep", action="store_true", help="also run FTS5 integrity-check on var/library.db (about a minute)")
    args = parser.parse_args(argv)
    report = analyze(args.data, deep=args.deep)
    for name, size in sorted(report.folders.items(), key=lambda kv: -kv[1]):
        print(f"{name:16s} {size / 1024 ** 2:9.1f} MB")
    print(f"{'total':16s} {sum(report.folders.values()) / 1024 ** 2:9.1f} MB")
    for name, value in report.ratios.items():
        print(f"{name:28s} {value:6.2f}")
    for warning in report.warnings:
        print("WARN:", warning)
    print("OK: nothing to warn about" if not report.warnings else f"{len(report.warnings)} warning(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
