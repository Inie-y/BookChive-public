"""Where a stored picture lives, shared by the image routes (api/books.py, api/files.py)."""
from __future__ import annotations

from pathlib import Path


def existing_image_path(root: Path, filename: str) -> Path | None:
    path = (root / filename).resolve()
    if root not in path.parents:
        return None
    if path.exists():
        return path
    if path.suffix.lower() in {'.jpg', '.jpeg', '.png', '.bmp'}:
        webp = path.with_suffix('.webp')
        if root in webp.parents and webp.exists():
            return webp
    return None
