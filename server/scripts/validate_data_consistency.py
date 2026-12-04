"""
SCRIPT_CLASS: read-only diagnostic
DESTRUCTIVE: no -- prints a report only, never writes to bookchive.db or disk.
DRY_RUN_DEFAULT: n/a (no apply mode; this script never mutates anything)
MANAGE_REGISTERED: no (maintenance/audit aid, not a routine command)

A periodic shape / orphan check of books, absorbed_books, output_files and data/library. Each check returns
a list of human-readable problem strings, empty list = clean. Not wired into
any CI/test gate (like this project's other diagnostics: run by hand when
auditing, not part of the automated suite) but real database data is dynamic, so
result *counts* will drift over time; only the *shape* of what each check
looks for is asserted in tests/test_validate_data_consistency.py.

Checks (each returns its own list, `run_all()` concatenates):
  - dangling_absorbed_books(): absorbed_books rows where canonical_uuid or
    absorbed_uuid has no matching books row.
  - books_without_output_files(): books rows with no output_files row AND
    no data/library/<file_id>/ folder either -- i.e. the file_id is fully
    gone from both the operational-status table and the generated library,
    not just mid-pipeline. (A books row with a library folder but no
    output_files row is the more common "needs a rebuild" case, not a
    hard orphan -- see books_missing_output_files_but_has_library() below,
    listed separately since the fix differs: rebuild vs remove.)
  - books_missing_output_files_but_has_library(): the "needs rebuild"
    variant of the above -- library folder exists (so the work is live)
    but its output_files row is missing.
  - canonical_chapter_count_below_absorbed(): a canonical whose
    metadata.json chapter count is <= its own absorbed-member count --
    i.e. the merge's content write silently didn't happen (or got
    reverted later), even though absorbed_books/dirty/ bookkeeping is
    intact. Found live 2026-09-02/09-03 (see devlogs/TODO.md's CRITICAL
    entry): 8 canonicals across postype and dc_mgall showing exactly 1
    chapter despite 16-181 absorbed members each -- hundreds of real,
    already-crawled chapters invisible to readers. This check is what
    that entry's own Fix approach ④ (full audit) asked for.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import book_text  # noqa: E402
from core import book_meta_store  # noqa: E402
from core.db_paths import output_files_id_variants, resolve_bookchive_db_path  # noqa: E402
from core.dirty_store import base_member_id  # noqa: E402
from core.settings import DIRTY_DIR, LIBRARY_DIR  # noqa: E402


def _db(db_path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    return con


def dangling_absorbed_books(con: sqlite3.Connection) -> list[str]:
    """Both directions: a canonical_uuid or absorbed_uuid with no matching
    books row. Real known cause found 2026-09-02: a books row got deleted
    (tombstone cleanup of a bad file_id) without also cleaning up the
    absorbed_books rows that referenced it -- see devlogs/TODO.md."""
    problems = []
    rows = con.execute(
        """
        SELECT * FROM absorbed_books ab
        WHERE NOT EXISTS(SELECT 1 FROM books WHERE uuid=ab.canonical_uuid)
           OR NOT EXISTS(SELECT 1 FROM books WHERE uuid=ab.absorbed_uuid)
        """
    ).fetchall()
    for r in rows:
        canonical_missing = con.execute(
            "SELECT 1 FROM books WHERE uuid=?", (r["canonical_uuid"],)
        ).fetchone() is None
        absorbed_missing = con.execute(
            "SELECT 1 FROM books WHERE uuid=?", (r["absorbed_uuid"],)
        ).fetchone() is None
        sides = []
        if canonical_missing:
            sides.append(f"canonical_uuid={r['canonical_uuid']!r}")
        if absorbed_missing:
            sides.append(f"absorbed_uuid={r['absorbed_uuid']!r}")
        problems.append(
            f"absorbed_books row (merged_at={r['merged_at']}) has no books "
            f"row for: {', '.join(sides)}"
        )
    return problems


def books_missing_output_files_but_has_library(con: sqlite3.Connection) -> list[str]:
    """The 'needs a rebuild' case: books row exists, no output_files row,
    but data/library/<file_id>/output.txt DOES have real content -- the
    work is live, just missing its operational-status row. Fix: `python
    manage.py rebuild --ids=<file_id>` (or, if rebuild skips it for a
    stale consolidated.flag, dry-run `manage.py consolidate` first --
    never delete the flag blind, see .claude/CLAUDE.md)."""
    problems = []
    file_ids = {r["file_id"] for r in con.execute("SELECT DISTINCT file_id FROM books").fetchall()}
    for file_id in sorted(file_ids):
        variants = output_files_id_variants(file_id)
        placeholders = ",".join("?" for _ in variants)
        has_row = con.execute(
            f"SELECT 1 FROM output_files WHERE id IN ({placeholders})", variants
        ).fetchone() is not None
        if has_row:
            continue
        output_txt = LIBRARY_DIR / file_id / "output.txt"
        if book_text.exists(output_txt) and book_text.stat(output_txt).st_size > 0:
            problems.append(
                f"{file_id}: books row + non-empty data/library/{file_id}/output.txt "
                f"but no output_files row -- needs `manage.py rebuild --ids={file_id}`"
            )
    return problems


def books_without_output_files_or_library(con: sqlite3.Connection) -> list[str]:
    """The 'fully orphaned' case: books row exists, no output_files row,
    no (or empty) data/library/<file_id>/output.txt, AND the uuid is not
    explained by a valid absorption record.

    A books row with none of the above is *usually* just a normally-
    retired absorbed chapter (see _retire_absorbed_entry() in
    scripts/consolidate_series.py -- absorbing an entry deletes its
    output_files row and moves its library dir to dirty/ *by design*, but
    leaves the books row alone). That is healthy, not an orphan -- first
    cut of this function flagged all 200 dc_mgall_samplegall_* chapters of
    one already-merged gallery as "orphaned" for exactly this reason
    (found running against live data, not by inspection; see
    devlogs/DEVLOG-2026-09.md). Only flag a books row here if EITHER it
    has no absorbed_books record at all (registered, never explained), OR
    it has one but the canonical_uuid it points to has no books row of its
    own (a broken chain -- e.g. the canonical was itself later deleted, the
    exact shape of the 5 named orphans this script's other checks were
    built for)."""
    problems = []
    rows = con.execute("SELECT DISTINCT file_id, uuid FROM books").fetchall()
    for file_id, uuid in sorted((r["file_id"], r["uuid"]) for r in rows):
        variants = output_files_id_variants(file_id)
        placeholders = ",".join("?" for _ in variants)
        has_row = con.execute(
            f"SELECT 1 FROM output_files WHERE id IN ({placeholders})", variants
        ).fetchone() is not None
        if has_row:
            continue
        output_txt = LIBRARY_DIR / file_id / "output.txt"
        if book_text.exists(output_txt) and book_text.stat(output_txt).st_size > 0:
            continue  # handled by books_missing_output_files_but_has_library()

        absorption = con.execute(
            "SELECT canonical_uuid FROM absorbed_books WHERE absorbed_uuid=?", (uuid,)
        ).fetchone()
        if absorption is not None:
            canonical_ok = con.execute(
                "SELECT 1 FROM books WHERE uuid=?", (absorption["canonical_uuid"],)
            ).fetchone() is not None
            if canonical_ok:
                continue  # normally-retired absorbed chapter -- not an orphan

        problems.append(
            f"{file_id}: books row but no output_files row, no non-empty "
            f"data/library/{file_id}/output.txt, and no absorption record "
            f"pointing to a live canonical -- check data/dirty/{file_id}.raw.txt "
            f"before treating as a dead tombstone"
        )
    return problems


def canonical_chapter_count_below_absorbed(con: sqlite3.Connection) -> list[str]:
    """A canonical's own metadata.json chapter count should be at least
    absorbed_count + 1 (its own original chapter, plus one per absorbed
    member) once a merge has actually landed on disk. <= absorbed_count
    means the merge write silently never happened or was later reverted
    -- see devlogs/TODO.md's CRITICAL content-loss entry for the full
    investigation (byte-for-byte pre-consolidate-backup comparisons
    confirmed this for 2 of the first 8 found this way).

    Skips a canonical with no metadata.json at all -- that shape (books
    row but nothing live) is already covered by
    books_without_output_files_or_library()/dangling_absorbed_books(),
    reporting it again here would just be a duplicate, more confusing
    message for the same underlying fact.

    Uses strict `<` (not `<=`) deliberately: `_consolidate_entries()`
    calls `deduplicate_chunks()` on the merged item list before writing,
    so a canonical whose own original chapter happens to be a
    content-duplicate of one absorbed member can legitimately end up with
    chapter_count == absorbed_count (the dup collapses away) -- that is
    healthy, not a dropped merge. First live run of this check (2026-09-03)
    used `<=` and returned 133 hits; 60 of those were exactly the
    chapter_count == absorbed_count boundary (ambiguous -- could be
    legitimate dedup) and 73 were strictly below (much less ambiguous).
    Switched to `<` to cut the ambiguous 60 rather than report them as
    confirmed drops they might not be -- see devlogs/TODO.md's CRITICAL
    entry for the full calibration writeup.

    2026-10-01 refinement: counts only members whose content is NOT readable
    elsewhere -- a member that is a live library entry again (split/un-merged
    group, stale absorbed_books row) is skipped, and a member re-registered
    under several uuids counts once. A dangling absorbed_uuid (no books row)
    still counts, since nothing proves its content survives. Before this,
    ~30 of 36 "unexplained" hits were exactly these two false positives."""
    problems = []
    members: dict[str, set[str]] = {}
    for r in con.execute(
        "SELECT a.canonical_uuid, a.absorbed_uuid, b.file_id FROM absorbed_books a "
        "LEFT JOIN books b ON b.uuid = a.absorbed_uuid"
    ).fetchall():
        member = r["file_id"] or f"uuid:{r['absorbed_uuid']}"
        if r["file_id"] and (LIBRARY_DIR / r["file_id"]).is_dir():
            members.setdefault(r["canonical_uuid"], set())
            continue
        members.setdefault(r["canonical_uuid"], set()).add(member)
    for canonical_uuid, missing in members.items():
        absorbed_count = len(missing)
        canon = con.execute(
            "SELECT file_id FROM books WHERE uuid=?", (canonical_uuid,)
        ).fetchone()
        if canon is None:
            continue  # dangling_absorbed_books() already reports this
        file_id = canon["file_id"]
        meta = book_meta_store.read(file_id)
        if meta is None:
            continue
        chapter_count = len(meta.get("chapters") or [])
        if chapter_count < absorbed_count:
            problems.append(
                f"{file_id}: stored facts show {chapter_count} chapter(s) but "
                f"{absorbed_count} member(s) were absorbed into it -- the merge "
                f"content write likely never landed or was later reverted, real "
                f"content may still be recoverable from each absorbed member's "
                f"data/dirty/<id>.raw.txt"
            )
    return problems


def dirty_members_with_extra_copies(dirty_dir: Path | None = None) -> list[str]:
    """dirty/ member ids that hold more than one copy (`<id>` plus `<id>.<stamp>` ...).

    Informational, not damage: every copy counts as the SAME member (core.dirty_store) and
    nothing deletes an extra copy. Listed so a re-archived episode (e.g. 환불불가 여행 ep 3,
    2026-09-27) is visible instead of only surfacing later as a chapter-count mismatch."""
    root = dirty_dir or DIRTY_DIR
    if not root.is_dir():
        return []
    copies: dict[str, list[str]] = {}
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if entry.is_dir():
            copies.setdefault(base_member_id(entry.name), []).append(entry.name)
    return [
        f"dirty/{base}: {len(names)} copies ({', '.join(names)}) -- read as ONE member; extra copies are history, never auto-deleted"
        for base, names in sorted(copies.items())
        if len(names) > 1
    ]


def run_all(db_path: Path | None = None) -> list[str]:
    con = _db(db_path or resolve_bookchive_db_path())
    try:
        return (
            dangling_absorbed_books(con)
            + books_missing_output_files_but_has_library(con)
            + books_without_output_files_or_library(con)
            + canonical_chapter_count_below_absorbed(con)
            + dirty_members_with_extra_copies()
        )
    finally:
        con.close()


if __name__ == "__main__":
    problems = run_all()
    if not problems:
        print("clean -- no problems found")
    else:
        print(f"{len(problems)} problem(s):")
        for p in problems:
            print(f"  - {p}")
