"""Stable UUID identity management for BookChive books.

Every book gets a UUID that is:
  - Assigned once, on first pipeline processing
  - Written into the raw file's YAML frontmatter (survives DB wipes)
  - Never changed by title edits, re-crawls, platform URL changes, or rebuilds
  - Preserved across consolidation via the absorbed_books table

bookchive.db tables owned by this module:
  books(uuid, file_id, created_at)
  absorbed_books(absorbed_uuid, canonical_uuid, merged_at)

Lookup order for resolve_canonical_uuid(any_id):
  1. absorbed_books   — old IDs from books merged away
  2. books.uuid       — direct UUID hit
  3. books.file_id    — resolve file_id → UUID
  4. fallback         — return any_id unchanged (graceful degradation)
"""

from __future__ import annotations

import sqlite3
import time
import uuid as _uuid_mod
from pathlib import Path

from core.db_paths import connect_lifecycle_db, resolve_bookchive_db_path
from core.raw_metadata import _upsert_front_matter, split_front_matter

_DB_PATH = resolve_bookchive_db_path()


# ── DB connection ──────────────────────────────────────────────────────────────

_schema_ready: set[str] = set()


def _db() -> sqlite3.Connection:
    """The connection, with the identity tables created the first time this process uses the file: nothing else called
    ensure_tables(), so a new install (no bookchive.db yet) silently failed every db_register()."""
    con = connect_lifecycle_db(_DB_PATH)
    if str(_DB_PATH) not in _schema_ready:
        _create_tables(con)
        _schema_ready.add(str(_DB_PATH))
    return con


def ensure_tables() -> None:
    """Create books and absorbed_books tables if they do not yet exist."""
    _db().close()


def _create_tables(con: sqlite3.Connection) -> None:
    con.execute("""
        CREATE TABLE IF NOT EXISTS books (
            uuid       TEXT PRIMARY KEY,
            file_id    TEXT NOT NULL,
            created_at INTEGER NOT NULL
        )
    """)
    con.execute(
        "CREATE INDEX IF NOT EXISTS idx_books_file_id ON books(file_id)"
    )
    con.execute("""
        CREATE TABLE IF NOT EXISTS absorbed_books (
            absorbed_uuid   TEXT PRIMARY KEY,
            canonical_uuid  TEXT NOT NULL,
            merged_at       INTEGER NOT NULL
        )
    """)
    con.commit()


# ── Raw file helpers ───────────────────────────────────────────────────────────

def get_uuid_from_text(text: str) -> str | None:
    """Extract UUID from YAML frontmatter. Returns None if not present."""
    meta, _ = split_front_matter(str(text or ""))
    val = meta.get("uuid")
    return str(val) if val else None


def get_uuid_from_file(path: Path) -> str | None:
    """Read UUID from a raw file's frontmatter. Returns None if absent or file missing."""
    path = Path(path)
    if not path.exists():
        return None
    return get_uuid_from_text(path.read_text(encoding="utf-8", errors="replace"))


def assign_uuid(path: Path) -> str:
    """Ensure path has a UUID in its frontmatter.

    If a UUID is already present, returns it unchanged.
    Otherwise generates a new UUID4, writes it into the frontmatter, and returns it.
    """
    path = Path(path)
    text = path.read_text(encoding="utf-8", errors="replace")
    existing = get_uuid_from_text(text)
    if existing:
        return existing
    new_uuid = str(_uuid_mod.uuid4())
    updated = _upsert_front_matter(text, {"uuid": new_uuid})
    path.write_text(updated, encoding="utf-8")
    return new_uuid


# ── Database operations ────────────────────────────────────────────────────────

def db_register(uuid_val: str, file_id: str) -> None:
    """Register or update uuid → file_id in the books table.

    Safe to call repeatedly: uses ON CONFLICT to update file_id if it changed
    (e.g. after re-consolidation into a different canonical entry).

    Refuses (loudly, no write) a file_id that isn't a plausible id token --
    a raw title or ``[author] title`` display string. Both shapes leaked
    into books.file_id via old/broken caller paths and had to be cleaned
    out by hand (devlogs/DEVLOG-2026-09.md); this guard stops a garbage
    identity row from being created in the first place. Uses
    ``core.library_constants.is_wellformed_file_id`` (the shape gate, not
    the stricter ``is_stable_file_id`` prefix allowlist).
    """
    from core.library_constants import is_wellformed_file_id

    if not is_wellformed_file_id(file_id):
        import sys
        print(
            f"[identity] REFUSED db_register: malformed file_id {file_id!r} "
            f"(uuid {uuid_val}) -- would be a garbage identity row, skipping",
            file=sys.stderr,
        )
        return
    try:
        con = _db()
        con.execute(
            "INSERT INTO books (uuid, file_id, created_at) VALUES (?, ?, ?)"
            " ON CONFLICT(uuid) DO UPDATE SET file_id = excluded.file_id",
            (uuid_val, file_id, int(time.time())),
        )
        con.commit()
        con.close()
    except Exception as exc:
        import sys
        print(f"[identity] db_register failed ({uuid_val} -> {file_id}): {exc}", file=sys.stderr)


def db_record_absorption(absorbed_uuid: str, canonical_uuid: str) -> None:
    """Record that absorbed_uuid was merged into canonical_uuid.

    Idempotent: subsequent calls with the same absorbed_uuid update the target.
    """
    try:
        con = _db()
        con.execute(
            "INSERT OR REPLACE INTO absorbed_books"
            " (absorbed_uuid, canonical_uuid, merged_at) VALUES (?, ?, ?)",
            (absorbed_uuid, canonical_uuid, int(time.time())),
        )
        con.commit()
        con.close()
    except Exception as exc:
        import sys
        print(f"[identity] db_record_absorption failed: {exc}", file=sys.stderr)


def first_registered_at(file_ids: list[str]) -> int | None:
    """The earliest time (epoch seconds) any of these file_ids was registered, or None."""
    if not file_ids:
        return None
    try:
        con = _db()
        marks = ",".join("?" * len(file_ids))
        row = con.execute(f"SELECT MIN(created_at) FROM books WHERE file_id IN ({marks})", file_ids).fetchone()
        con.close()
        return row[0] if row else None
    except Exception as exc:
        import sys
        print(f"[identity] first_registered_at failed ({file_ids[0]}): {exc}", file=sys.stderr)
        return None


def get_uuid_for_file_id(file_id: str) -> str | None:
    """Look up the UUID registered for a file_id. Returns None if not found.

    books.file_id has no UNIQUE constraint (db_register()'s ON CONFLICT only
    dedupes on uuid) -- a file_id re-registered under a new uuid (e.g. after
    a uuid-less recrawl) can end up with two rows. ORDER BY created_at DESC
    makes the newest registration win deterministically instead of whichever
    row SQLite happens to return first.
    """
    try:
        con = _db()
        row = con.execute(
            "SELECT uuid FROM books WHERE file_id = ? ORDER BY created_at DESC LIMIT 1",
            (file_id,),
        ).fetchone()
        con.close()
        return row[0] if row else None
    except Exception:
        return None


def _follow_absorption_chain(con: sqlite3.Connection, start_uuid: str) -> str:
    """Follow absorbed_books forward from start_uuid until reaching a uuid
    with no further absorption record -- the true current canonical uuid.

    A single absorbed_books lookup only reaches the uuid start_uuid was
    FIRST merged into; if that uuid was itself later absorbed into another
    uuid (a multi-generation merge chain), resolve_canonical_uuid() used to
    stop one hop too early and return a stale intermediate uuid. Cycle-guarded
    against corrupt data (e.g. A absorbed into B, B absorbed into A).
    """
    current = start_uuid
    seen = {current}
    while True:
        row = con.execute(
            "SELECT canonical_uuid FROM absorbed_books WHERE absorbed_uuid = ?",
            (current,),
        ).fetchone()
        if not row or row[0] in seen:
            return current
        current = row[0]
        seen.add(current)


def resolve_canonical_uuid(any_id: str) -> str:
    """Resolve any ID (UUID, file_id, or absorbed UUID) → current canonical UUID.

    Returns any_id unchanged if no mapping is found (graceful degradation —
    callers that only have a file_id still work correctly without crashing).
    Whichever lookup path finds the starting uuid, the result is always
    walked forward through _follow_absorption_chain() in case it was itself
    absorbed further since (multi-generation merge chain).
    """
    if not any_id:
        return any_id
    try:
        con = _db()
        row = con.execute(
            "SELECT canonical_uuid FROM absorbed_books WHERE absorbed_uuid = ?",
            (any_id,),
        ).fetchone()
        if row:
            result = _follow_absorption_chain(con, row[0])
            con.close()
            return result
        row = con.execute(
            "SELECT uuid FROM books WHERE uuid = ?", (any_id,)
        ).fetchone()
        if row:
            result = _follow_absorption_chain(con, row[0])
            con.close()
            return result
        row = con.execute(
            "SELECT uuid FROM books WHERE file_id = ? ORDER BY created_at DESC LIMIT 1",
            (any_id,),
        ).fetchone()
        if row:
            result = _follow_absorption_chain(con, row[0])
            con.close()
            return result
        con.close()
        return any_id
    except Exception:
        return any_id


def resolve_file_id(any_id: str) -> str:
    """Resolve any ID (UUID, file_id, or absorbed UUID) → current file_id.

    Returns any_id unchanged if no mapping is found. Merge-aware (walks the
    absorbed-uuid chain). Not to be confused with
    core.library_resolver.resolve_file_id_from_library_path(), which is a
    plain libraryPath→file_id index scan with no merge resolution.
    """
    if not any_id:
        return any_id
    try:
        canonical = resolve_canonical_uuid(any_id)
        con = _db()
        row = con.execute(
            "SELECT file_id FROM books WHERE uuid = ?", (canonical,)
        ).fetchone()
        con.close()
        return row[0] if row else any_id
    except Exception:
        return any_id


def absorbed_members(file_id: str) -> tuple[list[str], list[str]]:
    """(member file_ids, dangling absorbed_uuids) recorded as absorbed into
    `file_id`, across EVERY books row of that file_id -- a re-registered
    canonical can carry absorbed_books rows on any of its uuids (2026-10-01:
    samplegall's 181 rows hung off its 2nd uuid). A dangling uuid has no
    books row left. Members are deduped, order kept."""
    members: list[str] = []
    dangling: list[str] = []
    con = _db()
    try:
        for (canon_uuid,) in con.execute("SELECT uuid FROM books WHERE file_id = ?", (file_id,)).fetchall():
            for (absorbed_uuid,) in con.execute(
                "SELECT absorbed_uuid FROM absorbed_books WHERE canonical_uuid = ?", (canon_uuid,)
            ).fetchall():
                row = con.execute("SELECT file_id FROM books WHERE uuid = ?", (absorbed_uuid,)).fetchone()
                if row is None:
                    if absorbed_uuid not in dangling:
                        dangling.append(absorbed_uuid)
                elif row[0] not in members:
                    members.append(row[0])
    finally:
        con.close()
    return members, dangling


def absorbed_into(file_id: str) -> str | None:
    """The canonical file_id `file_id` was merged into, or None when it is not a known
    absorbed member -- either it has no absorption record at all, or it IS the canonical.

    Used by crawl_helpers.raw_store.save_raw() to refuse re-creating a standalone
    library/<id>/ entry for a chapter that already lives merged inside another entry's
    output.txt (2026-09-27: a re-crawled episode duplicated this way under the retired
    physical-merge code -- see devlogs/DEVLOG-2026-09.md that date)."""
    canonical = resolve_file_id(file_id)
    return canonical if canonical and canonical != file_id else None
