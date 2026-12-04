"""
SCRIPT_CLASS: dev tooling
DESTRUCTIVE: appends to devlogs/TODO.md / devlogs/DEVLOG-YYYY-MM.md (lock + atomic write)
DRY_RUN_DEFAULT: n/a (additive-only operation, no --apply flag)
MANAGE_REGISTERED: no

Structural fix for a real data-loss bug: multiple Claude Code sessions
editing the same devlogs/DEVLOG-YYYY-MM.md with a plain Read+Edit/Write
pattern can silently lose each other's entries. Two sessions read the file
at nearly the same time, each edits its own in-memory copy, and whichever
writes back last overwrites the other's copy wholesale -- there is no merge,
so the earlier writer's entry vanishes with no error. This happened for real
on 2026-08-18: two full session-log entries were lost this way in one
session (see devlogs/DEVLOG-2026-08.md, 2026-08-18 session, for the recovery
writeup).

append_entry() replaces that pattern for these two files: an exclusive lock
directory serializes concurrent callers, the file is re-read fresh only
after the lock is held (never trusting a snapshot taken before acquiring
it), and the write goes through a temp file + os.replace() so a reader can
never observe a half-written file either. Insertion position is derived
from the entry's own "## YYYY-MM-DD (Session HH:MM:SS)" header timestamp
against the existing entries' headers, so callers don't have to guess the
right line to anchor an edit on -- newest-first order is enforced
automatically instead of by hand.
"""

from __future__ import annotations

import os
import re
import time
import uuid
from pathlib import Path

_HEADER_RE = re.compile(
    r"^## (\d{4}-\d{2}-\d{2}) \(Session (\d{2}:\d{2}:\d{2})\)", re.MULTILINE
)


class LockTimeoutError(RuntimeError):
    pass


def _acquire_lock(lock_dir: Path, timeout: float, poll_interval: float = 0.1) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            os.mkdir(lock_dir)
            return
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise LockTimeoutError(
                    f"could not acquire lock {lock_dir} within {timeout}s "
                    "(another session may be mid-write, or a stale lock was left behind)"
                )
            time.sleep(poll_interval)


def _release_lock(lock_dir: Path) -> None:
    try:
        os.rmdir(lock_dir)
    except OSError:
        pass


def _entry_key(entry_text: str) -> str:
    match = _HEADER_RE.match(entry_text.lstrip("\n"))
    if not match:
        raise ValueError(
            "entry_text must start with '## YYYY-MM-DD (Session HH:MM:SS) — title'"
        )
    return f"{match.group(1)} {match.group(2)}"


def _find_insertion_offset(content: str, key: str) -> int:
    """Char offset to insert a new entry at, keeping the file newest-first."""
    for match in _HEADER_RE.finditer(content):
        existing_key = f"{match.group(1)} {match.group(2)}"
        if existing_key < key:
            return match.start()

    if _HEADER_RE.search(content):
        # Older than every existing entry -- goes after the last one.
        return len(content)

    # No entries yet: insert right after the file's leading "---" separator.
    sep_idx = content.find("---\n")
    if sep_idx != -1:
        return sep_idx + len("---\n\n")
    return len(content)


def append_entry(path: str | os.PathLike, entry_text: str, *, timeout: float = 30.0) -> None:
    """Insert entry_text into the devlog at `path`, ordered newest-first by
    its own '## YYYY-MM-DD (Session HH:MM:SS)' header, under an exclusive
    lock so concurrent callers can't clobber each other."""
    path = Path(path)
    entry_text = entry_text.strip("\n") + "\n"
    key = _entry_key(entry_text)

    lock_dir = path.parent / f".{path.name}.lock"
    _acquire_lock(lock_dir, timeout)
    try:
        content = path.read_text(encoding="utf-8") if path.exists() else ""
        offset = _find_insertion_offset(content, key)

        block = entry_text.rstrip("\n") + "\n\n---\n\n"
        new_content = content[:offset] + block + content[offset:]

        tmp_path = path.parent / f".{path.name}.tmp-{uuid.uuid4().hex}"
        tmp_path.write_text(new_content, encoding="utf-8", newline="\n")
        os.replace(tmp_path, path)
    finally:
        _release_lock(lock_dir)
