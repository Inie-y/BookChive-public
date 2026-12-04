"""Lay the user's own pictures over library rows: the series cover as `seriesCover` (a work keeps its own `cover`), the
profile picture as `authorAvatar` on every book of an author."""
from __future__ import annotations

from typing import Any

from core.author_identity import author_key
from core.custom_images import image_urls


def apply_custom_images(rows: list[dict[str, Any]]) -> None:
    """Add `seriesCover` / replace `authorAvatar` in place for rows whose series / author has a picture set by hand.

    A row is matched to its author by core.author_identity.author_key, never by name: an unrelated author who shares
    the name keeps their own picture."""
    covers = image_urls("series")
    avatars = image_urls("author")
    if not covers and not avatars:
        return
    for row in rows:
        cover = covers.get(str(row.get("seriesId") or ""))
        if cover:
            row["seriesCover"] = cover
        if avatars:
            avatar = avatars.get(author_key(row))
            if avatar:
                row["authorAvatar"] = avatar
