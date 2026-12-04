"""
SCRIPT_CLASS: validation/audit
DESTRUCTIVE: no (read-only; validates metadata paths without writing)
DRY_RUN_DEFAULT: n/a (report-only)
MANAGE_REGISTERED: yes — manage.py validate-paths

Validate metadata/index display paths before any physical library migration."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.library_resolver import migration_readiness_check  # noqa: E402


from scripts._console import safe_print as _safe_print


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate deterministic BookChive library paths.")
    parser.add_argument("--strict", action="store_true", help="Return non-zero if any issue is found.")
    args = parser.parse_args()

    report = migration_readiness_check()
    if report.ok:
        _safe_print(f"[OK] library paths valid: {report.total} items")
        return 0

    _safe_print(f"[FAIL] library path issues: {len(report.issues)} / {report.total} items")
    for issue in report.issues:
        detail = f" - {issue.detail}" if issue.detail else ""
        _safe_print(f"[PATH] {issue.file_id}: {issue.issue}{detail}")
    return 1 if args.strict else 0


if __name__ == "__main__":
    raise SystemExit(main())
