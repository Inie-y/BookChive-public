"""
SCRIPT_CLASS: operational (move / copy the library to another computer)
DESTRUCTIVE: restore writes into data/ (a file that already exists is left alone unless --force); export and verify only read
DRY_RUN_DEFAULT: yes (export and restore only report until --apply)
MANAGE_REGISTERED: no (standard library only, so it runs on a fresh clone before pip install)

Move the data of this library (data/) to another computer without the parts that can be rebuilt.

  python server/scripts/transfer_data.py export                 # report: what would go, how big
  python server/scripts/transfer_data.py export --apply         # write bookchive-data-<date>.zip + MANIFEST.json next to the repo
  python server/scripts/transfer_data.py verify  <zip>          # re-read the copy and check every file against the manifest
  python server/scripts/transfer_data.py restore <zip>          # report
  python server/scripts/transfer_data.py restore <zip> --apply  # write into this repo's data/ (existing files are kept; --force replaces)

Taken by default: raw, dirty, overrides, series, translations, trash, custom pictures, the pictures of the books
(library/<id>/images: a rebuild does not bring them back), the state JSON files, the settings and sync-state files of data/var, and a consistent snapshot of bookchive.db (taken with SQLite's backup API, so it is safe even while the app runs).
Left out (rebuildable, or not to be carried around): the rest of library/ (with var/book_meta.db and var/book_body.db, the book facts and text), var/library.db, chrome_profile/, backup/, caches, logs.
--with-library / --with-search-db / --with-chrome-profile add them; --include-env copies .env next to the archive (never into it).
--limit N takes at most N files per group (a quick test).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import sqlite3
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

ROOT = Path(__file__).resolve().parents[2]
CHUNK = 1 << 20
MANIFEST = "MANIFEST.json"
SKIP_SUFFIXES = (".tmp", ".lock", "-wal", "-shm", ".part")
SKIP_DIRS = {"__pycache__"}
STORED_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".mp4", ".webm", ".zip", ".xz", ".gz"}   # already compressed

# (group, kind, paths relative to the repo root). kind: tree = everything below, glob = pattern, sqlite = snapshot of one database
ESSENTIAL: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("raw", "tree", ("data/raw",)),
    ("dirty", "tree", ("data/dirty",)),
    ("overrides", "tree", ("data/overrides",)),
    ("series", "tree", ("data/series",)),
    ("translations", "tree", ("data/translations",)),
    ("trash", "tree", ("data/trash",)),
    ("custom_images", "tree", ("data/custom_images",)),
    ("state_files", "glob", ("data/*.json",)),
    ("var_state", "glob", ("data/var/*.json", "data/var/*.jsonl")),
    ("library_images", "tree", ("data/library/*/images",)),       # pictures of hand-added books exist nowhere else
    ("bookchive_db", "sqlite", ("data/var/bookchive.db",)),
)
OPTIONAL: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "with_library": ("library", "tree", ("data/library",)),
    "with_search_db": ("search_db", "sqlite", ("data/var/library.db",)),
    "with_chrome_profile": ("chrome_profile", "tree", ("data/chrome_profile",)),
}


@dataclass(frozen=True)
class Item:
    group: str
    src: Path
    arc: str
    size: int
    snapshot: bool = False


@dataclass
class Options:
    with_library: bool = False
    with_search_db: bool = False
    with_chrome_profile: bool = False
    include_env: bool = False
    limit: int = 0


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def _iter_tree(base: Path) -> Iterator[Path]:
    for current, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            if name.endswith(SKIP_SUFFIXES) or ".building." in name:
                continue
            yield Path(current) / name


def collect(root: Path, opts: Options) -> dict[str, list[Item]]:
    specs = list(ESSENTIAL) + [spec for flag, spec in OPTIONAL.items() if getattr(opts, flag)]
    if opts.with_library:                       # the whole library/ tree already holds the pictures: no file twice
        specs = [spec for spec in specs if spec[0] != "library_images"]
    if opts.with_library:                       # the facts and the text of every book live in var/*.db, not in library/
        specs.append(("book_meta_db", "sqlite", ("data/var/book_meta.db",)))
        specs.append(("book_body_db", "sqlite", ("data/var/book_body.db",)))
    plan: dict[str, list[Item]] = {}
    for group, kind, patterns in specs:
        paths: list[Path] = []
        for pattern in patterns:
            if kind == "tree":
                bases = sorted(root.glob(pattern)) if "*" in pattern else [root / pattern]
                for base in bases:
                    paths += list(_iter_tree(base)) if base.is_dir() else []
            elif kind == "glob":
                paths += [p for p in sorted(root.glob(pattern)) if p.is_file() and not p.name.endswith(SKIP_SUFFIXES)]
            elif (root / pattern).is_file():
                paths.append(root / pattern)
        if opts.limit:
            paths = paths[: opts.limit]
        plan[group] = [Item(group, p, p.relative_to(root).as_posix(), p.stat().st_size, kind == "sqlite") for p in paths]
    return plan


def snapshot_sqlite(src: Path, dst: Path) -> None:
    """A consistent copy of a database that may be open and in use (WAL), through SQLite's own backup API."""
    source = sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)
    target = sqlite3.connect(dst)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()


def _app_is_running() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 8764), timeout=0.3):
            return True
    except OSError:
        return False


def print_plan(plan: dict[str, list[Item]], opts: Options) -> None:
    print(f"{'group':16s} {'files':>8s} {'size':>10s}")
    total_files = total_bytes = 0
    for group, items in plan.items():
        size = sum(i.size for i in items)
        total_files += len(items)
        total_bytes += size
        print(f"{group:16s} {len(items):8d} {human(size):>10s}")
    print(f"{'total':16s} {total_files:8d} {human(total_bytes):>10s}   (the zip is smaller: text compresses to about a third)")
    left = [name + (" (except the pictures)" if name == "library" else "")
            for flag, (name, _k, _p) in OPTIONAL.items() if not getattr(opts, flag)]
    print("left out on purpose: " + ", ".join(left) + ", backup, caches, logs" + ("" if opts.include_env else "; .env is not copied (--include-env)"))
    if _app_is_running():
        print("WARNING: app.py answers on port 8764. Stop it and sync-watch first so the files do not change while they are copied.")


def _sha1_of(stream: object) -> tuple[str, int]:
    h = hashlib.sha1()
    n = 0
    while chunk := stream.read(CHUNK):  # type: ignore[attr-defined]
        h.update(chunk)
        n += len(chunk)
    return h.hexdigest(), n


def _add(zf: zipfile.ZipFile, path: Path, arc: str, mtime: float) -> tuple[int, str]:
    stamp = time.localtime(max(mtime, 315532800))                   # a zip cannot hold dates before 1980
    info = zipfile.ZipInfo(arc, date_time=stamp[:6])
    info.compress_type = zipfile.ZIP_STORED if path.suffix.lower() in STORED_SUFFIXES else zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    h = hashlib.sha1()
    size = 0
    with open(path, "rb") as src, zf.open(info, "w", force_zip64=path.stat().st_size > (1 << 30)) as dst:
        while chunk := src.read(CHUNK):
            h.update(chunk)
            dst.write(chunk)
            size += len(chunk)
    return size, h.hexdigest()


def export_archive(root: Path, out_dir: Path, opts: Options) -> int:
    plan = collect(root, opts)
    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / f"bookchive-data-{time.strftime('%Y%m%d')}.zip"
    files: dict[str, dict[str, int | str]] = {}
    problems: list[str] = []
    done = 0
    with tempfile.TemporaryDirectory(dir=out_dir) as tmp, zipfile.ZipFile(archive, "w", allowZip64=True) as zf:
        for group, items in plan.items():
            print(f"{group}: {len(items)} files ...", flush=True)
            for item in items:
                try:
                    source = item.src
                    if item.snapshot:
                        source = Path(tmp) / item.src.name
                        snapshot_sqlite(item.src, source)
                    size, digest = _add(zf, source, item.arc, item.src.stat().st_mtime)
                    files[item.arc] = {"size": size, "sha1": digest, "mtime_ns": item.src.stat().st_mtime_ns, "group": group}
                except (OSError, sqlite3.Error) as exc:
                    problems.append(f"{item.arc}: {exc}")
                done += 1
                if done % 5000 == 0:
                    print(f"  {done} files", flush=True)
        groups = {g: {"files": sum(1 for m in files.values() if m["group"] == g), "bytes": sum(int(m["size"]) for m in files.values() if m["group"] == g)} for g in plan}
        manifest = {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "options": vars(opts), "groups": groups, "files": files}
        zf.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False))
    (out_dir / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    with zipfile.ZipFile(archive) as zf:
        bad = zf.testzip()
    if bad:
        problems.append(f"zip check failed at {bad}")
    if opts.include_env and (root / ".env").is_file():
        (out_dir / "env.copy").write_bytes((root / ".env").read_bytes())
        print("WARNING: env.copy holds your secrets in plain text. Move it over a safe channel and delete it afterwards.")
    print(f"wrote {archive} ({human(archive.stat().st_size)}), {len(files)} files")
    for p in problems:
        print("PROBLEM:", p)
    return 1 if problems else 0


def verify_archive(archive: Path) -> tuple[bool, list[str]]:
    problems: list[str] = []
    try:
        with zipfile.ZipFile(archive) as zf:
            manifest = json.loads(zf.read(MANIFEST))
            names = set(zf.namelist())
            for arc, meta in manifest["files"].items():
                if arc not in names:
                    problems.append(f"missing from the archive: {arc}")
                    continue
                try:
                    with zf.open(arc) as member:
                        digest, size = _sha1_of(member)
                except (zipfile.BadZipFile, OSError) as exc:
                    problems.append(f"unreadable: {arc} ({exc})")
                    continue
                if size != meta["size"] or digest != meta["sha1"]:
                    problems.append(f"differs from the manifest: {arc}")
            problems += [f"not in the manifest: {n}" for n in sorted(names - set(manifest["files"]) - {MANIFEST})]
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
        return False, [f"cannot read the archive: {exc}"]
    return not problems, problems


def restore_archive(archive: Path, root: Path, *, apply: bool, force: bool) -> int:
    ok, problems = verify_archive(archive)
    if not ok:
        for p in problems:
            print("PROBLEM:", p)
        print("the archive does not match its manifest; nothing was restored")
        return 1
    root = root.resolve()
    written = kept = would = 0
    unsafe: list[str] = []
    different: list[str] = []
    with zipfile.ZipFile(archive) as zf:
        manifest = json.loads(zf.read(MANIFEST))
        for arc, meta in manifest["files"].items():
            dest = (root / arc).resolve()
            if not arc.startswith("data/") or root not in dest.parents:
                unsafe.append(arc)
                continue
            if dest.exists() and not force:
                kept += 1
                if dest.stat().st_size != meta["size"]:
                    different.append(arc)
                continue
            would += 1
            if not apply:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            part = dest.with_name(dest.name + ".part")
            with zf.open(arc) as member, open(part, "wb") as out:
                while chunk := member.read(CHUNK):
                    out.write(chunk)
            if hashlib.sha1(part.read_bytes()).hexdigest() != meta["sha1"]:
                part.unlink()
                unsafe.append(arc)
                continue
            if dest.suffix == ".db":
                for side in ("-wal", "-shm"):
                    dest.with_name(dest.name + side).unlink(missing_ok=True)      # a stale log must not meet the restored file
            part.replace(dest)
            os.utime(dest, ns=(int(meta["mtime_ns"]), int(meta["mtime_ns"])))
            written += 1
    print(f"{'written' if apply else 'would write'}: {written if apply else would}, left alone (already there): {kept}")
    for arc in different[:10]:
        print(f"  exists and differs (use --force to replace): {arc}")
    for arc in unsafe:
        print("REFUSED / FAILED:", arc)
    if not apply:
        print("DRY RUN: nothing was written (--apply to restore)")
    else:
        print("next: copy .env, run `python server/manage.py rebuild-all` if --with-library was not used, then compare the counts. "
              "Do NOT start sync-watch or sync-mobile before the counts match: a partial library makes the sync prune cloud rows.")
    return 1 if unsafe else 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Move the data of the library to another computer.")
    sub = parser.add_subparsers(dest="command", required=True)
    ex = sub.add_parser("export", help="report, or with --apply write the archive")
    ex.add_argument("--root", type=Path, default=ROOT)
    ex.add_argument("--out", type=Path, default=None, help="folder for the archive (default: next to the repo)")
    ex.add_argument("--apply", action="store_true")
    ex.add_argument("--limit", type=int, default=0, help="at most N files per group")
    ex.add_argument("--with-library", action="store_true")
    ex.add_argument("--with-search-db", action="store_true")
    ex.add_argument("--with-chrome-profile", action="store_true")
    ex.add_argument("--include-env", action="store_true")
    ve = sub.add_parser("verify", help="check an archive against its manifest")
    ve.add_argument("archive", type=Path)
    re_ = sub.add_parser("restore", help="report, or with --apply write the archive into data/")
    re_.add_argument("archive", type=Path)
    re_.add_argument("--root", type=Path, default=ROOT)
    re_.add_argument("--apply", action="store_true")
    re_.add_argument("--force", action="store_true", help="replace files that already exist")
    args = parser.parse_args(argv)

    if args.command == "verify":
        ok, problems = verify_archive(args.archive)
        for p in problems:
            print("PROBLEM:", p)
        print("OK: every file matches the manifest" if ok else f"{len(problems)} problem(s)")
        return 0 if ok else 1
    if args.command == "restore":
        return restore_archive(args.archive, args.root, apply=args.apply, force=args.force)
    opts = Options(args.with_library, args.with_search_db, args.with_chrome_profile, args.include_env, max(0, args.limit))
    root = args.root.resolve()
    if not args.apply:
        print_plan(collect(root, opts), opts)
        print("DRY RUN: nothing was written (--apply to create the archive)")
        return 0
    print_plan(collect(root, opts), opts)
    out = args.out or root.parent / f"bookchive-transfer-{time.strftime('%Y%m%d')}"
    return export_archive(root, out, opts)


if __name__ == "__main__":
    sys.exit(main())
