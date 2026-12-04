"""Naming and lookup rules for data/dirty/ -- the one place that knows how copies are named.

A library entry moved into dirty/ keeps its file_id as the folder name. When that name is
already taken, the new copy gets a suffix instead of overwriting the old one:

    <id>                          first copy
    <id>.<YYYYMMDD-HHMMSS>        collision copy (an "-N" counter breaks a same-second tie)
    <id>.duplicate.<epoch>        copy set aside by clean_duplicate_library

Every copy of one file_id is the SAME member. Before this module the writers each built their
own suffix and the readers did not know the convention, so a re-archived episode was read as a
second member: 환불불가 여행 ep 3 counted twice ("6 raw files vs 5 chapters"), the merge
reconciliation flagged the entry needs_reconciliation and it dropped out of the series view.
Writers use unique_dirty_path(); readers use base_member_id(). Nothing here deletes anything: an extra copy is history, not garbage.
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from core.settings import DIRTY_DIR

_COPY_SUFFIX_RE = re.compile(r"^(?P<base>.+?)\.(?:\d{8}-\d{6}(?:-\d+)?|duplicate\.\d+)$")


def base_member_id(name: str) -> str:
    """The file_id a dirty/ folder name belongs to (the name itself when it has no copy suffix)."""
    match = _COPY_SUFFIX_RE.match(name)
    return match.group("base") if match else name


def unique_dirty_path(file_id: str, *, stamp: str | None = None, dirty_dir: Path | None = None) -> Path:
    """Where to move a library folder for `file_id`: dirty/<id>, or a suffixed sibling if taken.

    The result never exists yet. shutil.move(src, existing_dir) moves src INSIDE the directory,
    so reusing a name taken in the same second would nest the folder instead of failing.
    """
    root = dirty_dir or DIRTY_DIR
    target = root / file_id
    if not target.exists():
        return target
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    candidate = root / f"{file_id}.{stamp}"
    counter = 2
    while candidate.exists():
        candidate = root / f"{file_id}.{stamp}-{counter}"
        counter += 1
    return candidate
