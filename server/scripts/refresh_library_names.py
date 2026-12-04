"""
SCRIPT_CLASS: operational command
DESTRUCTIVE: updates metadata.json displayPath fields; does not move physical entity folders
DRY_RUN_DEFAULT: no (applies on every run; safe to re-run)
MANAGE_REGISTERED: yes — manage.py refresh-names

Refresh deterministic human-readable library paths in metadata/index.

This does not move library entity folders.  Physical folders remain anchored by
file_id so existing API routes, DB rows, and image paths stay stable.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.library_index import build_library_index, write_library_index  # noqa: E402


from scripts._console import safe_print as _safe_print


def refresh_library_names() -> list[dict]:
    items = write_library_index(build_library_index())
    for item in items:
        _safe_print(f"[NAME] {item.get('file_id')} -> {item.get('libraryPath')}")
    _safe_print(f"[DONE] refreshed {len(items)} library names")
    return items


def main() -> None:
    parser = argparse.ArgumentParser(description="Refresh deterministic BookChive library display names.")
    parser.parse_args()
    refresh_library_names()


if __name__ == "__main__":
    main()
