"""Permanent file removal that also takes read-only entries: Windows refuses to delete a read-only file or folder."""
import os
import shutil
import stat
from pathlib import Path


def _make_writable(path: str) -> None:
    if not os.path.islink(path):
        os.chmod(path, os.stat(path).st_mode | stat.S_IWRITE)


def remove_tree(path: Path) -> None:
    """Remove a directory tree. A refusal is retried once with the read-only flags of the tree cleared; whatever
    still fails is raised."""
    try:
        shutil.rmtree(str(path))
    except PermissionError:
        _make_writable(str(path))
        for root, dirs, files in os.walk(str(path)):
            for name in dirs + files:
                _make_writable(os.path.join(root, name))
        shutil.rmtree(str(path))


def remove_file(path: Path) -> None:
    """Remove one file, read-only or not."""
    try:
        path.unlink()
    except PermissionError:
        _make_writable(str(path))
        path.unlink()
