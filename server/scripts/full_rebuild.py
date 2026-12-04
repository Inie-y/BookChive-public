"""
SCRIPT_CLASS: operational command
DESTRUCTIVE: moves legacy output files to dirty/; rebuilds library/ + DB; raw files untouched
DRY_RUN_DEFAULT: yes (--apply to execute)
MANAGE_REGISTERED: yes — manage.py full-rebuild

Run the full BookChive library migration and DB refresh pipeline.

Default mode is dry-run. Use --apply to move legacy output files and refresh DB.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _configure_stdout() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
        sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    except Exception:
        pass


def _log(message: str) -> None:
    print(f"[full-rebuild] {message}", flush=True)


def run_full_rebuild(apply: bool = False, reason: str = "full library rebuild") -> int:
    if not apply:
        _log("dry-run complete; rerun with --apply to mark dirty and refresh DB")
        return 0

    from db import mark_all_dirty, refresh_output_db

    _log("step 1/2: marking all DB records dirty")
    mark_all_dirty(reason)

    _log("step 2/2: forcing full DB refresh through organize pipeline")
    started = time.monotonic()
    records = refresh_output_db(force=True)
    elapsed = time.monotonic() - started
    statuses = {}
    for row in records:
        status = str(row.get("status") or "unknown")
        statuses[status] = statuses.get(status, 0) + 1
    summary = ", ".join(f"{key}={value}" for key, value in sorted(statuses.items())) or "no records"
    _log(f"refresh complete: {len(records)} records in {elapsed:.1f}s ({summary})")
    return 0


def main() -> int:
    _configure_stdout()
    parser = argparse.ArgumentParser(description="Migrate output files and rebuild BookChive DB state")
    parser.add_argument("--apply", action="store_true", help="perform migration and DB refresh")
    parser.add_argument(
        "--reason",
        default="full library rebuild",
        help="dirty reason stored in output_files.error_msg",
    )
    args = parser.parse_args()
    return run_full_rebuild(apply=args.apply, reason=args.reason)


if __name__ == "__main__":
    raise SystemExit(main())
