"""
SCRIPT_CLASS: benchmark
DESTRUCTIVE: no (works in a temporary copy of the code and of a sample of raw/; the real data/ is only read)
DRY_RUN_DEFAULT: n/a
MANAGE_REGISTERED: no

How long does a full rebuild take? Copies server/ and a random sample of raw/ (plus the images those books already have) into a
temporary repo, runs `rebuild_all(force=True)` there (every book through the pipeline, then the index and the search DB) with the
network switched off, and prints the times per phase as one JSON line. Run it before and after a change that touches the rebuild:
the constraint is "not slower than before".

    python server/scripts/bench_rebuild.py                   # 400 books
    python server/scripts/bench_rebuild.py --count 150 --seed 3
    python server/scripts/bench_rebuild.py --keep            # keep the temporary repo (its path is printed)
    python server/scripts/bench_rebuild.py --server-dir D    # time another copy of the code (e.g. a `git worktree` of an older commit) on the same raw sample
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

RUNNER = r'''
import json, socket, sys, time
def _no_network(*a, **k):
    raise OSError("network is off in the benchmark")
socket.socket.connect = _no_network
socket.getaddrinfo = _no_network
sys.path.insert(0, ".")
import core.index_ops as index_ops
import db
phase = {"process_library_file": 0.0, "sync_library_index": 0.0}
_process, _sync = db.process_library_file, index_ops.sync_library_index
def process(*a, **k):
    t = time.perf_counter()
    try:
        return _process(*a, **k)
    finally:
        phase["process_library_file"] += time.perf_counter() - t
def sync(*a, **k):
    t = time.perf_counter()
    try:
        return _sync(*a, **k)
    finally:
        phase["sync_library_index"] += time.perf_counter() - t
db.process_library_file = process
index_ops.sync_library_index = sync
from scripts.rebuild_library import rebuild_all
t0 = time.perf_counter()
changed = rebuild_all(force=True)
total = time.perf_counter() - t0
print("RESULT " + json.dumps({"rebuilt": changed, "total_s": round(total, 2), **{k: round(v, 2) for k, v in phase.items()}}))
'''


def main() -> int:
    parser = argparse.ArgumentParser(description="Time a full rebuild on a sample of the library, in a temporary copy.")
    parser.add_argument("--count", type=int, default=400, help="how many raw files to take (default 400)")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--keep", action="store_true", help="do not delete the temporary repo")
    parser.add_argument("--server-dir", type=Path, default=ROOT / "server", help="the server/ folder to time (default: this repo)")
    args = parser.parse_args()

    raw_dir = ROOT / "data" / "raw"
    sample = sorted(raw_dir.glob("*.txt"), key=lambda p: p.name)
    random.Random(args.seed).shuffle(sample)
    sample = sample[: max(1, args.count)]

    work = Path(tempfile.mkdtemp(prefix="bookchive-bench-"))
    try:
        shutil.copytree(args.server_dir, work / "server", ignore=shutil.ignore_patterns("__pycache__", "tests", "*.pyc"))
        if (ROOT / "fandom_registry.json").is_file():
            shutil.copy2(ROOT / "fandom_registry.json", work / "fandom_registry.json")
        (work / "data" / "raw").mkdir(parents=True)
        for path in sample:
            shutil.copy2(path, work / "data" / "raw" / path.name)
            images = ROOT / "data" / "library" / path.stem / "images"
            if images.is_dir():                                   # so the rebuild does not try to download them again
                shutil.copytree(images, work / "data" / "library" / path.stem / "images")
        proc = subprocess.run([sys.executable, "-c", RUNNER], cwd=work / "server", capture_output=True, text=True, encoding="utf-8", errors="replace")
        line = next((ln for ln in proc.stdout.splitlines() if ln.startswith("RESULT ")), "")
        if not line:
            print(proc.stdout[-1500:], proc.stderr[-1500:], sep="\n")
            return 1
        result = json.loads(line[len("RESULT "):])
        result.update(books=len(sample), per_book_ms=round(1000 * result["total_s"] / len(sample), 1))
        print(json.dumps(result))
        if args.keep:
            print("kept:", work)
        return 0
    finally:
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
