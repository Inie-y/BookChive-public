"""Single entry point for all bookchive.db table creation.

--- bookchive.db (SQLite, managed here + db.py SQLAlchemy) ---

  output_files            — db.py (SQLAlchemy Core Table)
                            Book list, metadata, fandom/pairing.
                            Written by: db.upsert_output_file, db.delete_output_file
                            Indexes: idx_output_files_author, idx_output_files_title

  platform_credentials    — core/auth_store.py (sqlite3 direct)
                            Platform session cookies/tokens.
                            ensure_tables() called defensively before first use.

  books                   — core/identity.py (sqlite3 direct)
                            UUID <-> file_id mapping for stable book identity.
                            ensure_tables() called defensively before first use.

  absorbed_books          — core/identity.py (sqlite3 direct)
                            UUID absorption map for consolidated series entries.

--- library.db (SQLite FTS, owned entirely by core/library_search.py) ---

  documents               — core/library_search.py
  chapters                — core/library_search.py
  documents_fts           — core/library_search.py (virtual FTS5)
  chapters_fts            — core/library_search.py (virtual FTS5)

  Written by: rebuild_search_db (full rebuild), upsert_search_document (incremental)
  DO NOT write to library.db outside core/library_search.py.

--- Rules ---

  * New bookchive.db table: add ensure_tables() to the owning module,
    then call it from ensure_all_tables() below.
  * New library.db table: update core/library_search.py only.
  * Scripts must import from core/ helpers; never write to either DB with raw
    sqlite3.connect() outside of the owning module.

Callers must call ensure_all_tables() once at startup (done by db.init_db).
Individual modules also call their own ensure_tables() defensively before
first use, so startup order does not matter.
"""

from __future__ import annotations


def ensure_all_tables() -> None:
    """Create all bookchive.db tables that are owned by core/ modules."""
    from core.identity import ensure_tables as _identity_tables
    from core.auth_store import ensure_tables as _auth_tables
    _identity_tables()
    _auth_tables()
