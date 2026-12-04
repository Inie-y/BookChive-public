"""A book with no cover of its own can still be shown by the first picture inside its folder (Continue banner)."""
from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

_PICTURE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}      # a clip (.mp4) is no cover


def first_body_image_url(book_id: str, library_dir: Path | None = None) -> str:
    """URL of the first picture (by name) under <library>/<id>/images/, or '' when there is none. The URL is the one both the
    PC and the Worker (from R2) serve, so a phone row can carry it as it is."""
    if library_dir is None:
        from core.settings import LIBRARY_DIR
        library_dir = LIBRARY_DIR
    folder = Path(library_dir) / book_id / "images"
    if not book_id or not folder.is_dir():
        return ""
    names = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in _PICTURE_SUFFIXES)
    return f"/api/library/{quote(book_id, safe='')}/images/{quote(names[0], safe='/')}" if names else ""


def add_body_image(row: dict[str, Any], library_dir: Path | None = None) -> None:
    """Set row['bodyImage'] for a book that has no cover but counts pictures. Otherwise the key is not added at all, so the
    hash of every other row (the cloud push sends only changed rows) stays the same."""
    if row.get("cover") or int(row.get("imageCount") or 0) <= 0:
        return
    found = first_body_image_url(str(row.get("id") or ""), library_dir)
    if found:
        row["bodyImage"] = found
