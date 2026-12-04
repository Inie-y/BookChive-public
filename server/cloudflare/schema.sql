-- BookChive D1 Schema
-- Run: wrangler d1 execute bookchive --file=schema.sql

CREATE TABLE IF NOT EXISTS reader_state (
  key   TEXT PRIMARY KEY,   -- 'global' (전체 state JSON)
  value TEXT NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS crawl_queue (
  id         TEXT PRIMARY KEY,
  url        TEXT NOT NULL,
  added_at   INTEGER NOT NULL,
  status     TEXT DEFAULT 'pending'  -- pending | picked_up | done
);

CREATE TABLE IF NOT EXISTS books (
  id         TEXT PRIMARY KEY,       -- 파일명 (e.g. "[작가] 제목.txt")
  data       TEXT NOT NULL,          -- JSON (load_output_records 결과 1개)
  updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS meta_edits (
  book_id    TEXT NOT NULL,          -- 파일명
  field      TEXT NOT NULL,          -- 'fandom' | 'pairing'
  value      TEXT NOT NULL,          -- JSON string
  updated_at INTEGER NOT NULL,
  applied    INTEGER DEFAULT 0,
  PRIMARY KEY (book_id, field)
);


-- Per-item annotation store (bookmarks/highlights/notes), replacing the old
-- reader_state.value.annotations blob. deleted=1 is a real tombstone so
-- incremental pulls (updated_at > since) can tell "deleted" apart from
-- "never existed" instead of silently resurrecting on merge.
CREATE TABLE IF NOT EXISTS annotations (
  id         TEXT NOT NULL,
  book_id    TEXT NOT NULL,
  kind       TEXT NOT NULL,          -- 'bookmarks' | 'highlights' | 'notes'
  entry      TEXT NOT NULL,          -- JSON string of the annotation item
  deleted    INTEGER DEFAULT 0,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (id, kind)
);

-- Indexes for common query patterns
CREATE INDEX IF NOT EXISTS idx_crawl_queue_status  ON crawl_queue(status);
CREATE INDEX IF NOT EXISTS idx_meta_edits_applied  ON meta_edits(applied);
CREATE INDEX IF NOT EXISTS idx_annotations_book_id    ON annotations(book_id);
CREATE INDEX IF NOT EXISTS idx_annotations_updated_at ON annotations(updated_at);
-- Serves the library list ORDER BY (updated_at DESC, id) without a full scan.
CREATE INDEX IF NOT EXISTS idx_books_updated ON books(updated_at DESC, id);

-- The number of rows in books, kept by triggers so no request has to COUNT(*) them. The Worker adds these to an
-- existing database on first use (BOOK_COUNT_SETUP in worker.js); keep the two in step.
CREATE TABLE IF NOT EXISTS sync_meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS books_count_insert AFTER INSERT ON books BEGIN UPDATE sync_meta SET v = CAST(v AS INTEGER) + 1 WHERE k = 'book_count'; END;
CREATE TRIGGER IF NOT EXISTS books_count_delete AFTER DELETE ON books BEGIN UPDATE sync_meta SET v = CAST(v AS INTEGER) - 1 WHERE k = 'book_count'; END;
INSERT OR IGNORE INTO sync_meta (k, v) SELECT 'book_count', COUNT(*) FROM books;

-- Command queue (2026-10-13): whitelisted web writes (merge, delete, re-extract,
-- chapter edit ...) that only the PC can perform. The Worker creates this table
-- lazily on first use (ensureOpsTable in worker.js); it is listed here as the
-- reference definition. Claimed and executed by `manage.py sync-watch`.
CREATE TABLE IF NOT EXISTS pending_ops (
  id         TEXT PRIMARY KEY,
  method     TEXT NOT NULL,
  path       TEXT NOT NULL,
  search     TEXT NOT NULL DEFAULT '',
  body       TEXT NOT NULL DEFAULT '',
  status     TEXT NOT NULL DEFAULT 'pending',   -- 'pending' | 'running' | 'done' | 'failed'
  result     TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  attempts   INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_pending_ops_status ON pending_ops(status, created_at);
