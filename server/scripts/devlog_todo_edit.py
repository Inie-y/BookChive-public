"""
SCRIPT_CLASS: dev tooling
DESTRUCTIVE: edits devlogs/TODO.md in place (lock + atomic write)
DRY_RUN_DEFAULT: n/a (raises instead of guessing on ambiguous/missing matches)
MANAGE_REGISTERED: no

Structural fix for the write race server/scripts/devlog_append.py already
fixed for devlogs/DEVLOG-YYYY-MM.md, extended to devlogs/TODO.md -- see
devlogs/TODO.md's own "devlog_append.py doesn't cover TODO.md" entry
(2026-08-18) for why this needed a different algorithm: TODO.md's active
bullets are added/edited/removed in place, not appended chronologically, so
append_entry()'s timestamp-ordered insert doesn't apply here.

edit_todo() mirrors the Edit tool's old_string -> new_string contract
(exact match required, ambiguous or missing matches raise instead of
guessing) but adds the same two primitives that made append_entry() safe:
an exclusive lock directory serializes concurrent callers, and the file is
re-read fresh only after the lock is held -- never trusting a snapshot taken
before acquiring it. The write goes through a temp file + os.replace() so a
reader can never observe a half-written file either.

Covers all three ways this project's TODO.md gets edited:
  - remove a resolved bullet: edit_todo(path, bullet_text, "")
  - add a new bullet to a section: match the section header (or the blank
    line after it) as old_string, splice the new bullet into new_string
  - edit a bullet in place: old_string/new_string are both the bullet text
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

from scripts.devlog_append import _acquire_lock, _release_lock, LockTimeoutError  # noqa: F401 -- re-exported for callers


class AmbiguousMatchError(ValueError):
    pass


class NoMatchError(ValueError):
    pass


def edit_todo(
    path: str | os.PathLike,
    old_string: str,
    new_string: str,
    *,
    replace_all: bool = False,
    timeout: float = 30.0,
) -> None:
    """Replace old_string with new_string in the locked, freshly-read file
    at `path`. Raises NoMatchError if old_string isn't found in the current
    content (it may have already been edited/removed by a concurrent
    session -- re-read and reconsider rather than retry blindly).
    Raises AmbiguousMatchError if old_string appears more than once and
    replace_all is False."""
    if old_string == new_string:
        raise ValueError("old_string and new_string must differ")

    path = Path(path)
    lock_dir = path.parent / f".{path.name}.lock"
    _acquire_lock(lock_dir, timeout)
    try:
        content = path.read_text(encoding="utf-8")
        count = content.count(old_string)
        if count == 0:
            raise NoMatchError(
                f"old_string not found in {path} -- it may have already been "
                "edited or removed by a concurrent session; re-read the current "
                "file before retrying rather than assuming this call's view is current"
            )
        if count > 1 and not replace_all:
            raise AmbiguousMatchError(
                f"old_string matches {count} times in {path} -- pass a longer, "
                "unique old_string, or replace_all=True if that's intended"
            )

        new_content = content.replace(old_string, new_string, -1 if replace_all else 1)

        tmp_path = path.parent / f".{path.name}.tmp-{uuid.uuid4().hex}"
        tmp_path.write_text(new_content, encoding="utf-8", newline="\n")
        os.replace(tmp_path, path)
    finally:
        _release_lock(lock_dir)
