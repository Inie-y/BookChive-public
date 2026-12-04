"""SQLite search index for the generated library."""

from __future__ import annotations

import html
import json
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Generator

from core import book_text
from core.library_index import load_library_index
from core.settings import VAR_DIR, LIBRARY_DIR
from mobile_reader import parse_book


SEARCH_DB_PATH = VAR_DIR / "library.db"
SEARCH_DB_LOCK_PATH = VAR_DIR / "library.db.write.lock"
SQLITE_TIMEOUT_SECONDS = 120
SQLITE_BUSY_TIMEOUT_MS = SQLITE_TIMEOUT_SECONDS * 1000


def _connect(*, ensure_wal: bool = True) -> sqlite3.Connection:
    conn = sqlite3.connect(str(SEARCH_DB_PATH), timeout=SQLITE_TIMEOUT_SECONDS)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
    if ensure_wal:
        conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


@contextmanager
def _search_write_lock(timeout: float = SQLITE_TIMEOUT_SECONDS, stale_after: float = 1800) -> Generator[None, None, None]:
    """Serialize library.db writers across app/server/script processes."""
    deadline = time.monotonic() + timeout
    SEARCH_DB_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = f"pid={os.getpid()} started={int(time.time())}\n"
    while True:
        try:
            fd = os.open(str(SEARCH_DB_LOCK_PATH), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
            break
        except FileExistsError:
            try:
                age = time.time() - SEARCH_DB_LOCK_PATH.stat().st_mtime
                if age > stale_after:
                    SEARCH_DB_LOCK_PATH.unlink()
                    continue
            except OSError:
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for SQLite writer lock: {SEARCH_DB_LOCK_PATH}")
            time.sleep(0.2)
    try:
        yield
    finally:
        try:
            SEARCH_DB_LOCK_PATH.unlink()
        except OSError:
            pass


def _init_schema(conn: sqlite3.Connection) -> tuple[bool, bool]:
    """Returns (fts_enabled, trigram_enabled). trigram_enabled is tracked
    separately because chapters_body_trigram is a distinct virtual table from
    documents_fts/chapters_fts -- if the trigram tokenizer is unavailable in
    a given SQLite build, the plain unicode61 FTS setup must still succeed."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS documents (
            file_id TEXT PRIMARY KEY,
            title TEXT,
            author TEXT,
            tags TEXT,
            rating REAL,
            updated_at INTEGER,
            path TEXT,
            chapter_count INTEGER
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chapters (
            id TEXT PRIMARY KEY,
            file_id TEXT,
            chapter_index INTEGER,
            book_title TEXT,
            author TEXT,
            chapter_title TEXT,
            body TEXT,
            tags TEXT
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_chapters_file ON chapters(file_id)")
    try:
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
                file_id UNINDEXED,
                title,
                author,
                tokenize='unicode61'
            )
            """
        )
        # chapters_fts: content="chapters" — FTS 인덱스만 저장, 본문은 chapters 테이블에서 조회.
        # chapters_fts_content 그림자 테이블에 body 복제를 제거해 DB 크기를 대폭 줄인다.
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS chapters_fts USING fts5(
                id UNINDEXED,
                file_id UNINDEXED,
                chapter_index UNINDEXED,
                book_title,
                author,
                chapter_title,
                body,
                tags,
                content="chapters",
                tokenize='unicode61'
            )
            """
        )
        fts_enabled = True
    except sqlite3.DatabaseError:
        return False, False

    # chapters_body_trigram: separate FTS5 index over `body` only, using
    # SQLite's trigram tokenizer (3-char n-grams). `body` is the specific
    # column whose `lower(body) LIKE '%...%'` full scan is the actual perf
    # bottleneck (66M chars across 4543 chapters in the real library) --
    # title/author/tags are tiny by comparison and don't need this. Kept as
    # its own try/except so a build without the trigram tokenizer still gets
    # the normal unicode61 FTS above; search_library() checks trigram_enabled
    # separately and falls back to a full LIKE scan when it's unavailable.
    # detail=none keeps no token positions: the index only has to serve LIKE,
    # and without them library.db fell from 892 MB to 567 MB with the same
    # results and speed (measured on a copy, 2026-11-29).
    trigram_enabled = False
    try:
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS chapters_body_trigram USING fts5(
                body,
                content="chapters",
                tokenize='trigram',
                detail=none
            )
            """
        )
        trigram_enabled = True
    except sqlite3.DatabaseError:
        pass
    return fts_enabled, trigram_enabled


def _output_path_for(item: dict) -> Path:
    path = Path(str(item.get("path") or ""))
    if book_text.exists(path):
        return path
    file_id = str(item.get("file_id") or item.get("id") or "")
    return LIBRARY_DIR / file_id / "output.txt"


def _safe_tags(item: dict) -> str:
    try:
        return json.dumps(list(item.get("tags") or []), ensure_ascii=False)
    except Exception:
        return "[]"


def _tags_text(item: dict) -> str:
    """Space-joined plain text of an item's tags, for FTS tokenization -- a JSON
    string (as stored on `documents.tags`) would tokenize as punctuation-mangled
    noise instead of searchable words."""
    try:
        return " ".join(str(t) for t in (item.get("tags") or []) if t)
    except Exception:
        return ""


def _delete_document(
    conn: sqlite3.Connection,
    file_id: str,
    fts_enabled: bool | None = None,
    trigram_enabled: bool | None = None,
) -> None:
    file_id = str(file_id or "").strip()
    if not file_id:
        return
    if fts_enabled is None or trigram_enabled is None:
        computed_fts, computed_trigram = _init_schema(conn)
        fts_enabled = computed_fts if fts_enabled is None else fts_enabled
        trigram_enabled = computed_trigram if trigram_enabled is None else trigram_enabled
    if fts_enabled:
        try:
            conn.execute("DELETE FROM documents_fts WHERE file_id=?", (file_id,))
        except sqlite3.DatabaseError:
            pass
        try:
            rows = conn.execute("SELECT rowid FROM chapters WHERE file_id=?", (file_id,)).fetchall()
            for row in rows:
                conn.execute("DELETE FROM chapters_fts WHERE rowid=?", (row[0],))
                if trigram_enabled:
                    conn.execute("DELETE FROM chapters_body_trigram WHERE rowid=?", (row[0],))
        except sqlite3.DatabaseError:
            pass
    conn.execute("DELETE FROM chapters WHERE file_id=?", (file_id,))
    conn.execute("DELETE FROM documents WHERE file_id=?", (file_id,))


def _index_item(
    conn: sqlite3.Connection,
    item: dict,
    fts_enabled: bool | None = None,
    trigram_enabled: bool | None = None,
) -> bool:
    if fts_enabled is None or trigram_enabled is None:
        computed_fts, computed_trigram = _init_schema(conn)
        fts_enabled = computed_fts if fts_enabled is None else fts_enabled
        trigram_enabled = computed_trigram if trigram_enabled is None else trigram_enabled
    file_id = str(item.get("file_id") or item.get("id") or "").strip()
    if not file_id:
        return False
    path = _output_path_for(item)
    # Thread groups pass their already-merged chapters here (see
    # _rebuild_search_db_locked) instead of a single path -- a thread's
    # tweets can be split across 2+ overlapping re-crawl files, and
    # parse_book() below only ever reads ONE file.
    prechapters = item.get("_prechapters")
    if prechapters is None and not book_text.exists(path):
        _delete_document(conn, file_id, fts_enabled, trigram_enabled)
        return False
    title = str(item.get("title") or file_id)
    author = str(item.get("author") or "Unknown")
    if prechapters is not None:
        chapters = prechapters
    else:
        try:
            chapters = parse_book(path)
        except Exception:
            chapters = []

    _delete_document(conn, file_id, fts_enabled, trigram_enabled)
    conn.execute(
        """
        INSERT OR REPLACE INTO documents
        (file_id, title, author, tags, rating, updated_at, path, chapter_count)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            file_id,
            title,
            author,
            _safe_tags(item),
            float(item.get("rating") or 0),
            int(item.get("updated_at") or item.get("modified") or 0),
            str(path),
            int(item.get("chapterCount") or len(chapters)),
        ),
    )
    if fts_enabled:
        conn.execute(
            "INSERT INTO documents_fts (file_id, title, author) VALUES (?, ?, ?)",
            (file_id, title, author),
        )
    tags_text = _tags_text(item)
    for ch in chapters:
        chapter_index = int(getattr(ch, "index", 0))
        chapter_title = str(getattr(ch, "title", "") or f"chapter {chapter_index + 1}")
        body = str(getattr(ch, "body", "") or "")
        chapter_id = f"{file_id}::ch{chapter_index}"
        conn.execute(
            """
            INSERT OR REPLACE INTO chapters
            (id, file_id, chapter_index, book_title, author, chapter_title, body, tags)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (chapter_id, file_id, chapter_index, title, author, chapter_title, body, tags_text),
        )
        if fts_enabled:
            row = conn.execute("SELECT rowid FROM chapters WHERE id=?", (chapter_id,)).fetchone()
            if row:
                conn.execute(
                    """
                    INSERT INTO chapters_fts
                    (rowid, book_title, author, chapter_title, body, tags)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (row[0], title, author, chapter_title, body, tags_text),
                )
                if trigram_enabled:
                    conn.execute(
                        "INSERT INTO chapters_body_trigram (rowid, body) VALUES (?, ?)",
                        (row[0], body),
                    )
    return True


def _build_db(conn: sqlite3.Connection, items: list[dict]) -> int:
    """Populate an empty DB with all index items. Returns count of indexed documents."""
    fts_enabled, trigram_enabled = _init_schema(conn)
    indexed = 0
    for item in items:
        if _index_item(conn, item, fts_enabled, trigram_enabled):
            indexed += 1
    conn.commit()
    return indexed


def upsert_search_document(item: dict, lock_timeout: float | None = None) -> bool:
    """Incrementally update one document in library.db.

    lock_timeout overrides how long to wait for _search_write_lock (default
    SQLITE_TIMEOUT_SECONDS=120s) before raising TimeoutError. Interactive
    callers whose caller is itself latency-sensitive (e.g. the browser
    extension's native-messaging capture path, see
    crawl_helpers.processor.save_raw_and_rebuild's search_lock_timeout) pass
    a short value so a lock held by a concurrent app.py write fails fast
    instead of silently blocking for up to two minutes.
    """
    SEARCH_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _search_write_lock(timeout=lock_timeout if lock_timeout is not None else SQLITE_TIMEOUT_SECONDS):
        with _connect() as conn:
            ok = _index_item(conn, item)
            conn.commit()
            return ok


def delete_search_document(file_id: str) -> None:
    """Incrementally remove one document and its chapters from library.db."""
    if not SEARCH_DB_PATH.exists():
        return
    with _search_write_lock():
        with _connect() as conn:
            _delete_document(conn, file_id)
            conn.commit()


def rebuild_search_db(items: list[dict] | None = None) -> int:
    """Rebuild the SQLite/FTS search DB from library/index.json and output.txt files.

    Two-phase strategy to avoid the Windows file-lock problem when app.py is running:
      1. Build the full new index into a PID-stamped temp file (no contention).
      2. Swap content into the live library.db via ATTACH + BEGIN IMMEDIATE
         (no file rename needed, so app.py's open handle is never an issue).
    """
    with _search_write_lock():
        return _rebuild_search_db_locked(items)


def _rebuild_search_db_locked(items: list[dict] | None = None) -> int:
    items = items if items is not None else load_library_index()

    # Inject threads into FTS — one entry per thread (threads:handle:root_id),
    # matching the library ID format so search results open correctly. Uses
    # the same grouping api/library_cache.py uses (mobile_reader.list_thread_groups)
    # instead of an independent by-handle loop — the two used to be able to
    # silently disagree about what a "thread" is.
    from core.settings import RAW_DIR
    thread_items: list[dict] = []
    if RAW_DIR.exists():
        from mobile_reader import list_thread_groups, thread_book_id, parse_front_matter_metadata, read_text_safely, parse_single_thread
        from core.thread_format import clean_thread_display_name, thread_collection_title
        existing_ids = {str(item.get("file_id") or item.get("id") or "") for item in items}
        for group in list_thread_groups():
            book_id = thread_book_id(group.handle, group.root_id)
            if book_id in existing_ids:
                continue
            try:
                newest = group.paths[-1]
                head = read_text_safely(newest)
                front = parse_front_matter_metadata(head)
                display_name = clean_thread_display_name(
                    front.get("display_name") or front.get("author") or group.handle
                )
                title = front.get("title") or thread_collection_title(display_name)
                # Merge the whole group (not just `newest`) so a tweet that
                # only survives in an older re-crawl file still gets FTS-indexed --
                # matches what the reader actually displays (parse_single_thread).
                merged = parse_single_thread(group)
                thread_items.append({
                    "file_id": book_id,
                    "id": book_id,
                    "title": title,
                    "author": display_name,
                    "path": str(newest),
                    "tags": [],
                    "rating": 0,
                    "updated_at": 0,
                    "source_type": "twitter_thread",
                    "content_type": "thread",
                    "_prechapters": [merged] if merged else [],
                })
            except Exception:
                pass
    all_items = list(items) + thread_items

    SEARCH_DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    # ── Phase 1: build into temp (zero contention) ────────────────────────────
    tmp_path = SEARCH_DB_PATH.with_name(f"library.db.building.{os.getpid()}")
    for stale in SEARCH_DB_PATH.parent.glob("library.db.building.*"):
        try:
            stale.unlink()
        except OSError:
            pass

    tmp_conn = sqlite3.connect(str(tmp_path))
    try:
        tmp_conn.execute("PRAGMA journal_mode=DELETE")
        tmp_conn.execute("PRAGMA synchronous=NORMAL")
        indexed = _build_db(tmp_conn, all_items)
    except BaseException:
        tmp_conn.close()
        tmp_path.unlink(missing_ok=True)      # a failed build must not leave a file of hundreds of MB behind
        raise
    finally:
        tmp_conn.close()

    # ── Phase 2: swap into live DB via ATTACH (no file replace) ──────────────
    # isolation_level=None = autocommit → Python never issues implicit BEGIN,
    # so our explicit BEGIN IMMEDIATE is the only active transaction.
    live = sqlite3.connect(str(SEARCH_DB_PATH), timeout=SQLITE_TIMEOUT_SECONDS, isolation_level=None)
    try:
        live.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
        live.execute("PRAGMA journal_mode=WAL")
        live.execute("PRAGMA synchronous=NORMAL")
        _init_schema(live)  # DDL only; autocommit mode means no implicit txn
        live.execute("ATTACH DATABASE ? AS src", (str(tmp_path),))
        live.execute("BEGIN IMMEDIATE")
        # CREATE ... IF NOT EXISTS leaves an index made with older options: make it anew, inside this transaction.
        try:
            live.execute("DROP TABLE IF EXISTS chapters_body_trigram")
            _init_schema(live)
        except sqlite3.DatabaseError:
            pass
        # chapters_fts / chapters_body_trigram are external-content tables: a plain DELETE finds the tokens to drop by reading the
        # OLD rows of `chapters`, which must therefore still exist. Emptying `chapters` first left every old posting in the index for
        # good, and each rebuild added a full new copy on top (the live index grew to 6x the size of a fresh one).
        try:
            live.execute("INSERT INTO chapters_fts(chapters_fts) VALUES('delete-all')")
        except sqlite3.DatabaseError:
            pass
        try:
            live.execute("DELETE FROM documents_fts")
        except sqlite3.DatabaseError:
            pass
        live.execute("DELETE FROM documents")
        live.execute("DELETE FROM chapters")
        live.execute("INSERT INTO documents SELECT * FROM src.documents")
        # chapters: rowid 보존 — chapters_fts의 외부 콘텐츠 참조에 필요
        live.execute(
            "INSERT INTO chapters(rowid, id, file_id, chapter_index, book_title, author, chapter_title, body, tags)"
            " SELECT rowid, id, file_id, chapter_index, book_title, author, chapter_title, body, tags"
            " FROM src.chapters"
        )
        try:
            live.execute(
                "INSERT INTO documents_fts(file_id, title, author)"
                " SELECT file_id, title, author FROM src.documents_fts"
            )
            # chapters_fts: rowid를 복사해야 live.chapters rowid와 일치
            live.execute(
                "INSERT INTO chapters_fts(rowid, book_title, author, chapter_title, body, tags)"
                " SELECT rowid, book_title, author, chapter_title, body, tags FROM src.chapters_fts"
            )
        except sqlite3.DatabaseError:
            pass
        try:
            live.execute(
                "INSERT INTO chapters_body_trigram(rowid, body)"
                " SELECT rowid, body FROM src.chapters_body_trigram"
            )
        except sqlite3.DatabaseError:
            pass
        live.execute("COMMIT")
        live.execute("DETACH DATABASE src")
    finally:
        live.close()
        try:
            tmp_path.unlink()
        except OSError:
            pass

    return indexed


# Which chapters_fts/chapters columns a given search scope is restricted to.
# A mode not in this map (including 'all') searches every column, unrestricted.
_SCOPE_COLUMNS: dict[str, list[str]] = {
    'body': ['body'],
    'title': ['book_title', 'chapter_title'],
    'author': ['author'],
    'tags': ['tags'],
    'title_author': ['book_title', 'chapter_title', 'author'],
}

# Single source of truth for what a caller (api/files.py) may pass as `mode` --
# import this instead of hardcoding a second copy of the mode list, which is
# exactly how title/author/tags/title_author search silently no-op'd before
# (see DEVLOG [Search P0]): api/files.py's whitelist and the frontend's scope
# values had already drifted apart from each other.
VALID_SEARCH_MODES: frozenset[str] = frozenset({'all', *_SCOPE_COLUMNS.keys()})


# FTS5's trigram tokenizer indexes fixed 3-character n-grams -- a shorter query
# has no trigram to look up, so search_library() scans the bodies below this.
_TRIGRAM_MIN_QUERY_CHARS = 3


def _fts_query(query: str, mode: str = 'all') -> str:
    terms = [t for t in re.split(r"\s+", str(query or "").strip()) if t]
    columns = _SCOPE_COLUMNS.get(mode)
    parts = []
    for t in terms:
        escaped = f'"{t.replace(chr(34), chr(34) + chr(34))}"*'
        if columns:
            parts.append('(' + ' OR '.join(f'{col}:{escaped}' for col in columns) + ')')
        else:
            parts.append(escaped)
    # AND spelled out: FTS5 allows a space between two phrases, but not between two parenthesized groups -- a scoped
    # search of two words was a syntax error, so its results lost their relevance order.
    return " AND ".join(parts)


def _preview_match(body: str, query: str, radius: int = 100) -> tuple[str, str]:
    text = re.sub(r"\s+", " ", str(body or "")).strip()
    terms = [t for t in re.split(r"\s+", str(query or "").strip()) if t]
    if not text:
        return "", ""

    # Find earliest matching term position as anchor
    pos = -1
    for t in terms:
        p = text.casefold().find(t.casefold())
        if p >= 0 and (pos < 0 or p < pos):
            pos = p

    start = max(0, pos - radius) if pos >= 0 else 0
    end = min(len(text), start + radius * 3)
    snippet = text[start:end].strip()
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(text) else ""
    plain = f"{prefix}{snippet}{suffix}"

    if not terms:
        return plain, html.escape(plain)

    # Mark ALL matching terms in the snippet
    pattern = re.compile(
        "(" + "|".join(re.escape(t) for t in terms) + ")",
        re.IGNORECASE,
    )
    parts = pattern.split(snippet)
    html_inner = "".join(
        f"<mark>{html.escape(p)}</mark>" if pattern.fullmatch(p) else html.escape(p)
        for p in parts
    )
    return plain, f"{html.escape(prefix)}{html_inner}{html.escape(suffix)}"


def _row_to_result(row: sqlite3.Row, query: str) -> dict:
    preview, preview_html = _preview_match(row["body"] or row["chapter_title"] or "", query)
    chapter_index = int(row["chapter_index"] or 0)
    return {
        "bookId": row["file_id"],
        "id": row["id"],
        "chapterIndex": chapter_index,
        "title": row["book_title"] or row["file_id"],
        "author": row["author"] or "Unknown",
        "chapterTitle": row["chapter_title"] or f"chapter {chapter_index + 1}",
        "preview": preview,
        "previewHtml": preview_html,
        "rank": float(row["rank"]) if "rank" in row.keys() and row["rank"] is not None else None,
    }


def search_library(query: str, limit: int = 50, mode: str = "all") -> list[dict]:
    """The first `limit` results of search_library_page (kept for callers that only want a list)."""
    return search_library_page(query, limit=limit, mode=mode)[0]


def search_library_page(query: str, limit: int = 50, mode: str = "all", offset: int = 0) -> tuple[list[dict], int]:
    """One page of the search results plus the TOTAL number of matches: (results[offset:offset + limit], total).

    The order is deterministic (FTS rank, then id) so consecutive pages never repeat or skip a hit -- the Search page
    walks the whole match set with numbered pages instead of stopping at the first 50.

    Search chapters with LIKE-based substring matching as the authoritative
    match set, restricted to the columns _SCOPE_COLUMNS maps `mode` to
    ('body', 'title', 'author', 'tags', 'title_author'). Any other mode
    (including 'all') searches every column. FTS bm25 rank is used only to
    order results when available, never to decide what counts as a match.

    LIKE is authoritative rather than FTS because FTS5's `unicode61`
    tokenizer only matches a token from its start -- a genuine Korean
    mid-word substring query (e.g. "복자매" against title "배다른 이복자매")
    never matches via FTS MATCH at all. An earlier version of this function
    ran the LIKE query only as a fallback when FTS returned zero rows total,
    which meant a real substring match could be silently dropped whenever
    some unrelated row happened to satisfy the FTS token-prefix query in the
    same scope-restricted columns (see
    tests/test_library_search_like_authoritative.py for the exact collision).
    """
    query = str(query or "").strip()
    if not query:
        return [], 0
    limit = max(1, min(100, int(limit or 50)))
    offset = max(0, int(offset or 0))
    if not SEARCH_DB_PATH.exists():
        rebuild_search_db()

    scope_columns = _SCOPE_COLUMNS.get(mode) or ['book_title', 'author', 'chapter_title', 'body']
    with _connect(ensure_wal=False) as conn:
        fts_enabled, trigram_enabled = _init_schema(conn)
        fts_rank_by_id: dict[str, float] = {}
        if fts_enabled:
            try:
                fts_rows = conn.execute(
                    """
                    SELECT id, bm25(chapters_fts) AS rank
                    FROM chapters_fts
                    WHERE chapters_fts MATCH ?
                    """,
                    (_fts_query(query, mode=mode),),
                ).fetchall()
                fts_rank_by_id = {row["id"]: float(row["rank"]) for row in fts_rows}
            except sqlite3.DatabaseError:
                fts_rank_by_id = {}

        like = f"%{query.casefold()}%"
        # Two-phase fetch: `lower(body) LIKE '%...%'` can't use an index (the
        # leading wildcard rules that out), so this WHERE clause is an
        # unavoidable full scan of `chapters` for correctness (see the
        # docstring above on why LIKE has to be authoritative here). But the
        # OLD single-query version also selected `body` for every match
        # before ranking+slicing to `limit` -- on the real library (4543
        # chapters, 66M body chars) a common-word query matched 1215 rows and
        # the full-row fetch took ~9.7s, almost entirely spent marshaling
        # every matched chapter's full body text into Python, only to throw
        # away all but the top `limit` (~50) after ranking. Selecting just
        # `id` here for the same WHERE clause cut that to ~1.4s. So: fetch
        # ids only, rank+slice those (cheap, no large TEXT values touched),
        # THEN re-fetch full rows (incl. body) only for the final winners.
        matched_ids: set[str] = set()

        non_body_columns = [c for c in scope_columns if c != 'body']
        if non_body_columns:
            where = " OR ".join(f"lower({col}) LIKE ?" for col in non_body_columns)
            rows = conn.execute(
                f"SELECT id FROM chapters WHERE {where}",
                (*([like] * len(non_body_columns)),),
            ).fetchall()
            matched_ids.update(row["id"] for row in rows)

        if 'body' in scope_columns:
            # `body` is the column the full-scan cost above is actually about
            # (title/author/tags are tiny). For queries of 3+ chars the LIKE
            # goes to the trigram table: its index picks the candidates and
            # FTS5 checks each one against the live body in `chapters`, so a
            # drifted index can never add a false match. (MATCH is not usable:
            # a phrase needs the positions detail=none does not keep.) Below
            # _TRIGRAM_MIN_QUERY_CHARS there is no 3-char n-gram to look up,
            # so short queries keep the plain full scan.
            body_rows = None
            if trigram_enabled and len(query) >= _TRIGRAM_MIN_QUERY_CHARS:
                try:
                    body_rows = conn.execute(
                        """
                        SELECT id FROM chapters
                        WHERE rowid IN (
                            SELECT rowid FROM chapters_body_trigram WHERE body LIKE ?
                        )
                        """,
                        (like,),
                    ).fetchall()
                except sqlite3.DatabaseError:
                    body_rows = None
            if body_rows is None:
                body_rows = conn.execute(
                    "SELECT id FROM chapters WHERE lower(body) LIKE ?", (like,)
                ).fetchall()
            matched_ids.update(row["id"] for row in body_rows)

        ranked_all = sorted(matched_ids, key=lambda i: (fts_rank_by_id.get(i, float("inf")), i))
        total = len(ranked_all)
        ranked_ids = ranked_all[offset:offset + limit]
        if not ranked_ids:
            return [], total
        placeholders = ",".join("?" * len(ranked_ids))
        rows = conn.execute(
            f"""
            SELECT id, file_id, chapter_index, book_title, author, chapter_title, body
            FROM chapters
            WHERE id IN ({placeholders})
            """,
            ranked_ids,
        ).fetchall()
    rows_by_id = {row["id"]: row for row in rows}
    ordered_rows = [rows_by_id[i] for i in ranked_ids if i in rows_by_id]
    return [_row_to_result(row, query) for row in ordered_rows], total
