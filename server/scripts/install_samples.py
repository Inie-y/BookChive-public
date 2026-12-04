"""
SCRIPT_CLASS: setup utility
DESTRUCTIVE: no (a file that already exists in data/ is skipped unless --force)
DRY_RUN_DEFAULT: no (use --dry-run to list what would be copied)
MANAGE_REGISTERED: no

Install the sample library (samples/: public-domain and CC-licensed texts, a thread, highlights and notes) into data/ and
build it, so a fresh clone has something to look at.

    python server/scripts/install_samples.py --dry-run
    python server/scripts/install_samples.py
    python server/scripts/install_samples.py --force      # also replace files that are already there

Only the sample files are built (manage.py file <id> --rebuild-only, then sync-index): an existing library is not rebuilt.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
REPO = SERVER.parent
SAMPLES = REPO / "samples"
sys.path.insert(0, str(SERVER))

from core.settings import OVERRIDES_DIR, RAW_DIR, SERIES_DIR  # noqa: E402

TARGETS = (("raw", RAW_DIR), ("overrides", OVERRIDES_DIR), ("series", SERIES_DIR))


def plan(force: bool) -> list[tuple[Path, Path, str]]:
    """(source, destination, what happens) for every sample file."""
    rows: list[tuple[Path, Path, str]] = []
    for sub, target in TARGETS:
        for src in sorted((SAMPLES / sub).glob("*")):
            if not src.is_file():
                continue
            dest = target / src.name
            action = "replace" if dest.exists() and force else "skip (exists)" if dest.exists() else "copy"
            rows.append((src, dest, action))
    return rows


def run_manage(*args: str) -> int:
    return subprocess.call([sys.executable, "-X", "utf8", str(SERVER / "manage.py"), *args], cwd=SERVER)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="replace sample files that already exist in data/")
    args = ap.parse_args()

    if not SAMPLES.is_dir():
        print(f"no samples folder at {SAMPLES}")
        return 1
    rows = plan(args.force)
    for src, dest, action in rows:
        print(f"  {action:14} {src.relative_to(REPO).as_posix()} -> {dest.relative_to(REPO).as_posix()}")
    if args.dry_run:
        print("dry run: nothing written")
        return 0

    for src, dest, action in rows:
        if action == "skip (exists)":
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)

    from db import init_db
    init_db()
    ids = [src.name[: -len(".txt")] for src, _dest, _a in rows if src.parent.name == "raw" and src.name.endswith(".txt")
           and not src.name.endswith(".thread.txt")]
    for file_id in ids:
        if run_manage("file", file_id, "--rebuild-only") != 0:
            print(f"build failed for {file_id}")
            return 1
    return run_manage("sync-index")


if __name__ == "__main__":
    sys.exit(main())
