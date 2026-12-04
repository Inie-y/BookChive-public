"""
SCRIPT_CLASS: operational command
DESTRUCTIVE: writes raw/ files (does not overwrite existing; skips duplicates)
DRY_RUN_DEFAULT: yes (--apply to write)
MANAGE_REGISTERED: yes — manage.py import [<source_dir>] [--limit N]

Import arbitrary local text files into BookChive raw/.

This is an ingestion boundary only. It does not split chapters, run the
pipeline, or try to repair content beyond basic encoding and newline cleanup.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.library_store import write_text_atomic  # noqa: E402
from core.settings import BACKUP_DIR, RAW_DIR, ensure_dirs  # noqa: E402
from core.utils import quote_yaml_value  # noqa: E402


MANUAL_CRAWL_VERSION = 999
DEFAULT_INPUT_DIR = ROOT / "input_manual"
TEXT_EXTS = {".txt", ".md", ".text"}


def safe_read(path: Path) -> tuple[str, str]:
    path = Path(path)
    for enc in ["utf-8", "cp949", "euc-kr", "latin1"]:
        try:
            return path.read_text(encoding=enc), enc
        except Exception:
            continue
    return path.read_text(encoding="utf-8", errors="replace"), "utf-8-replace"


def is_garbled(text: str) -> bool:
    value = str(text or "")
    if not value:
        return False
    return "�" in value or value.count("?") > len(value) * 0.1


def normalize_filename(name: str) -> str:
    value = str(name or "")
    value = value.replace("_", " ")
    value = value.replace("+", " ")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def parse_episode_from_name(name: str) -> int | None:
    normalized = normalize_filename(Path(str(name or "")).stem)
    match = re.search(r"(\d+)\s*$", normalized)
    return int(match.group(1)) if match else None


def clean_body(text: str) -> str:
    value = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    return value.strip() + "\n"


def manual_file_id(path: Path, text: str) -> str:
    stat = path.stat()
    seed = f"{path.name}\0{stat.st_size}\0{str(text or '')[:100]}"
    return "manual_" + hashlib.sha1(seed.encode("utf-8", errors="ignore")).hexdigest()[:16]


def _render_yaml(meta: dict) -> str:
    lines = ["---"]
    for key, value in meta.items():
        if value is None:
            continue
        if isinstance(value, bool):
            rendered = "true" if value else "false"
        elif isinstance(value, int):
            rendered = str(value)
        else:
            rendered = quote_yaml_value(str(value or ""))
        lines.append(f"{key}: {rendered}")
    lines.append("---")
    return "\n".join(lines) + "\n\n"


def build_raw_document(path: Path) -> tuple[str, str, dict]:
    text, encoding = safe_read(path)
    body = clean_body(text)
    raw_title = normalize_filename(path.stem)
    file_id = manual_file_id(path, text)
    meta = {
        "file_id": file_id,
        "source": "manual",
        "type": "manual",
        "crawl_version": MANUAL_CRAWL_VERSION,
        "title": raw_title,
        "raw_title": raw_title,
        "original_filename": path.name,
        "episode": parse_episode_from_name(path.stem),
        "encoding": encoding,
        "encoding_warning": is_garbled(text),
    }
    return file_id, _render_yaml(meta) + body, meta


def _backup_existing(path: Path) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup_dir = BACKUP_DIR / "raw_manual"
    backup_dir.mkdir(parents=True, exist_ok=True)
    dest = backup_dir / f"{path.stem}.{stamp}{path.suffix}"
    shutil.copy2(path, dest)
    return dest


def mark_pending_best_effort(file_id: str) -> None:
    try:
        from db import mark_pending_for_file

        mark_pending_for_file(file_id)
    except Exception as exc:
        print(f"[WARN] DB pending update skipped: {file_id} ({exc})")


def import_file(path: Path, *, apply: bool = True) -> tuple[str, str]:
    file_id, raw_text, meta = build_raw_document(path)
    target = RAW_DIR / f"{file_id}.txt"

    if target.exists():
        current = target.read_text(encoding="utf-8", errors="replace")
        if current == raw_text:
            print(f"[SKIP] {path.name} -> {target.name} (identical)")
            return file_id, "skipped"
        if apply:
            _backup_existing(target)

    print(f"[IMPORT] {path.name} -> raw/{target.name}")
    if meta.get("encoding_warning"):
        print(f"[WARN] possible encoding issue: {path.name}")
    if apply:
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        write_text_atomic(target, raw_text)
        mark_pending_best_effort(file_id)
    return file_id, "imported"


def discover_files(source: Path) -> list[Path]:
    source = Path(source)
    if source.is_file():
        return [source] if source.suffix.lower() in TEXT_EXTS else []
    if not source.exists():
        return []
    return sorted(
        (p for p in source.rglob("*") if p.is_file() and p.suffix.lower() in TEXT_EXTS),
        key=lambda p: str(p).casefold(),
    )


def import_manual_files(source: Path = DEFAULT_INPUT_DIR, *, apply: bool = True, limit: int = 0) -> dict:
    ensure_dirs()
    files = discover_files(source)
    imported = 0
    skipped = 0
    for path in files:
        _file_id, status = import_file(path, apply=apply)
        if status == "skipped":
            skipped += 1
        else:
            imported += 1
        if limit and imported >= limit:
            break
    return {"scanned": len(files), "imported": imported, "skipped": skipped}


def main() -> None:
    parser = argparse.ArgumentParser(description="Import arbitrary local text files into raw/")
    parser.add_argument("source", nargs="?", default=str(DEFAULT_INPUT_DIR), help="file or folder to import")
    parser.add_argument("--dry-run", action="store_true", help="show actions without writing raw files")
    parser.add_argument("--limit", type=int, default=0, help="maximum imported files")
    args = parser.parse_args()

    summary = import_manual_files(Path(args.source), apply=not args.dry_run, limit=max(0, args.limit))
    mode = "DRY-RUN" if args.dry_run else "DONE"
    print(f"[{mode}] scanned={summary['scanned']} imported={summary['imported']} skipped={summary['skipped']}")


if __name__ == "__main__":
    main()
