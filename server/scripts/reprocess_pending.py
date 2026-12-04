"""
SCRIPT_CLASS: operational command
DESTRUCTIVE: rewrites library/<file_id>/output.txt + metadata.json for pending entries; raw/ untouched
DRY_RUN_DEFAULT: yes (--apply to execute)
MANAGE_REGISTERED: yes — manage.py reprocess-pending

Consume the output_files 'pending' queue populated by scripts/dirty_library.py
and db.mark_pending_for_file(): for each pending row whose raw/<file_id>.txt
(or .thread.txt) still exists, reprocess it back into library/ via
db.process_library_file() and clear the pending flag. Rows with no raw file
are left pending and reported separately — those need a recrawl, not a
reprocess, and mark_library_dirty()'s "regeneration" promise (DEVLOG
[Bug P1 후속]) only covers this raw-present case.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.settings import RAW_DIR  # noqa: E402


def _bare_id(output_files_id: str) -> str:
    for suffix in (".thread.txt", ".txt"):
        if output_files_id.endswith(suffix):
            return output_files_id[: -len(suffix)]
    return output_files_id


def _has_raw(file_id: str) -> bool:
    return any((RAW_DIR / f"{file_id}{ext}").exists() for ext in (".txt", ".thread.txt"))


def list_pending(limit: int = 0) -> list[str]:
    import db

    db.init_db()
    with db.engine.begin() as conn:
        rows = conn.exec_driver_sql(
            "SELECT id FROM output_files WHERE status='pending' AND dirty=1 ORDER BY id"
        ).fetchall()
    ids = [r[0] for r in rows]
    return ids[:limit] if limit else ids


def reprocess_pending(*, apply: bool = False, limit: int = 0, ids: list[str] | None = None) -> dict:
    import db

    targets = ids if ids is not None else list_pending(limit=limit)
    result: dict[str, list[str]] = {"reprocessed": [], "missing_raw": [], "failed": []}

    for output_id in targets:
        file_id = _bare_id(output_id)

        if not _has_raw(file_id):
            result["missing_raw"].append(file_id)
            print(f"[SKIP] {file_id}: no raw/ source, needs recrawl not reprocess")
            continue

        if not apply:
            result["reprocessed"].append(file_id)
            print(f"[DRY-RUN] would reprocess: {file_id}")
            continue

        ok = db.process_library_file(file_id)
        if ok:
            db.clear_pending_for_file(file_id)
            result["reprocessed"].append(file_id)
            print(f"[OK] {file_id}: reprocessed, pending cleared")
        else:
            result["failed"].append(file_id)
            print(f"[FAIL] {file_id}: process_library_file failed, left pending")

    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Reprocess output_files rows marked pending")
    parser.add_argument("--apply", action="store_true", help="actually reprocess (default: dry-run)")
    parser.add_argument("--limit", type=int, default=0, help="cap how many pending rows to consider")
    parser.add_argument("--ids", nargs="*", default=None, help="specific output_files ids instead of scanning all pending")
    args = parser.parse_args()

    result = reprocess_pending(apply=args.apply, limit=args.limit, ids=args.ids)
    mode = "APPLY" if args.apply else "DRY-RUN"
    print(
        f"[{mode}] reprocessed={len(result['reprocessed'])} "
        f"missing_raw={len(result['missing_raw'])} failed={len(result['failed'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
