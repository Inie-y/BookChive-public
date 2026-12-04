"""Delete backups older than the "backup_retention_days" setting, in every subfolder of data/backup/.

A backup's age comes from the time written in its name (or its folder's name): raw backups are made with copy2,
which keeps the ORIGINAL file's modification time, so mtime alone would delete a backup of an old file the moment it
is made. A file with no time in its path is aged by mtime.
"""
from __future__ import annotations

import re
import time
from pathlib import Path

_STAMP = re.compile(r'(?<!\d)(20\d{6})[-_](\d{6})(?!\d)')


def backup_time(path: Path, root: Path) -> float:
    """When this backup was made (epoch seconds)."""
    for name in reversed(path.relative_to(root).parts):      # the file name first, then the folders around it
        for date, clock in reversed(_STAMP.findall(name)):
            try:
                return time.mktime(time.strptime(date + clock, '%Y%m%d%H%M%S'))
            except ValueError:
                continue
    return path.stat().st_mtime


def prune_backups(root: Path | str, days: int, now: float | None = None) -> int:
    """Delete files under `root` made more than `days` days ago, then the folders that emptied. Returns the file count."""
    root = Path(root)
    if days <= 0 or not root.is_dir():
        return 0
    cutoff = (time.time() if now is None else now) - days * 86400
    deleted = 0
    emptied: set[Path] = set()
    for path in [p for p in root.rglob('*') if p.is_file()]:
        try:
            if backup_time(path, root) < cutoff:
                path.unlink()
                deleted += 1
                emptied.update(parent for parent in path.parents if root in parent.parents)
        except OSError as exc:
            print(f'[WARN] could not delete old backup {path}: {exc}')
    for folder in sorted(emptied, key=lambda p: len(p.parts), reverse=True):
        try:
            folder.rmdir()
        except OSError:
            pass                                              # not empty: it still holds newer backups
    return deleted


def prune_configured_backups(days: int | None = None) -> int:
    """prune_backups on data/backup/ with the saved setting."""
    from core.settings import BACKUP_DIR, load_settings
    if days is None:
        days = int(load_settings().get('backup_retention_days') or 30)
    return prune_backups(BACKUP_DIR, days)
