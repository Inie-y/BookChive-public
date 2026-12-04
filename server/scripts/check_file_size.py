"""
SCRIPT_CLASS: report
DESTRUCTIVE: no (read-only; prints a report, exits 0 regardless of findings)
DRY_RUN_DEFAULT: n/a
MANAGE_REGISTERED: no (run directly: python scripts/check_file_size.py)

Report core/*.py files whose non-blank line count exceeds THRESHOLD.

Advisory only -- this does not fail CI or block commits. It exists so the P1
bottleneck file list in .claude/CLAUDE.md / devlogs/TODO.md can be checked
against reality instead of relying on memory, which had already drifted out
of date (see devlogs/DEVLOG-2026-08.md, 2026-08-05 session).
"""
from __future__ import annotations

from pathlib import Path

THRESHOLD = 500


def non_blank_line_count(path: Path) -> int:
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


def target_files(repo_root: Path) -> list[Path]:
    # core/*.py plus manage.py, the two spots .claude/CLAUDE.md names as P1
    # bottleneck-prone (CLI entry point + core library). Also covers
    # organize.py/crawl.py (thin CLI entry points) and organize_helpers/*.py
    # (crawl_helpers/-style split of organize.py, finished 2026-08-09 -- see
    # devlogs/DEVLOG-2026-08.md) so a re-bloated entry point or an
    # organize_helpers module growing past the same pattern gets caught
    # instead of silently drifting the way organize.py itself once did.
    # scripts/*.py + api/*.py added 2026-08-19 -- both directories had grown
    # into real, permanent source directories (see the server/client repo
    # restructure in devlogs/TODO.md) but were never added here, so files
    # like scripts/consolidate_series.py and api/series.py/books.py/run.py
    # had been accumulating size debt with zero automated visibility (see
    # devlogs/DEVLOG-2026-08.md, 2026-08-19 session).
    # Add more roots here if another area starts accumulating similar risk.
    files = sorted((repo_root / "core").glob("*.py"))
    files += sorted((repo_root / "organize_helpers").glob("*.py"))
    files += sorted((repo_root / "scripts").glob("*.py"))
    files += sorted((repo_root / "api").glob("*.py"))
    for name in ("manage.py", "organize.py", "crawl.py"):
        path = repo_root / name
        if path.exists():
            files.append(path)
    return files


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    offenders = sorted(
        ((path.relative_to(repo_root).as_posix(), non_blank_line_count(path)) for path in target_files(repo_root)),
        key=lambda item: -item[1],
    )
    offenders = [item for item in offenders if item[1] > THRESHOLD]

    if not offenders:
        print(f"OK: no scanned file exceeds {THRESHOLD} non-blank lines.")
        return 0

    print(f"Files over {THRESHOLD} non-blank lines:")
    for name, count in offenders:
        print(f"  {name}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
