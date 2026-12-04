"""Pictures the user sets by hand: a series cover and an author profile picture.

One owner (a series id / an author key from core.author_identity) holds at most one picture. The file is re-encoded to
WebP (EXIF rotation applied, shrunk) and named by owner + content hash, so a replaced picture gets a new URL and no
browser or service-worker cache can keep showing the old one. The owner -> file map is its own JSON file, not a field
of series/*.json, because a registry reset / merge rewrites those and would silently drop the link.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import threading
from pathlib import Path
from typing import Literal

from PIL import Image, ImageOps

from core.library_store import write_text_atomic
from core.settings import CUSTOM_IMAGES_DIR, CUSTOM_IMAGES_FILE

Kind = Literal["series", "author"]
KINDS: tuple[Kind, ...] = ("series", "author")
MAX_UPLOAD_BYTES = 12 * 1024 * 1024
_MAX_SIDE: dict[str, int] = {"series": 1200, "author": 512}
_MAX_PIXELS = 80_000_000                       # a decompression bomb is refused before it is decoded
_NAME_RE = re.compile(r"^[0-9a-f]{12}-[0-9a-f]{10}\.webp$")
_LANCZOS = getattr(Image, "Resampling", Image).LANCZOS

_lock = threading.Lock()
_map_cache: dict[str, tuple[tuple[int, int], dict[str, dict[str, str]]]] = {}


def _empty_map() -> dict[str, dict[str, str]]:
    return {kind: {} for kind in KINDS}


def _stamp() -> tuple[int, int] | None:
    try:
        stat = CUSTOM_IMAGES_FILE.stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def custom_images_signature() -> tuple[int, int] | None:
    """Moves whenever any picture is set or removed (part of the library list cache key)."""
    return _stamp()


def _load_map() -> dict[str, dict[str, str]]:
    stamp = _stamp()
    if stamp is None:
        return _empty_map()
    hit = _map_cache.get(str(CUSTOM_IMAGES_FILE))
    if hit and hit[0] == stamp:
        return hit[1]
    try:
        raw = json.loads(CUSTOM_IMAGES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"[custom_images] {CUSTOM_IMAGES_FILE.name} unreadable, treating as empty: {exc}")
        return _empty_map()
    data = _empty_map()
    for kind in KINDS:
        section = raw.get(kind) if isinstance(raw, dict) else None
        if isinstance(section, dict):
            data[kind] = {str(k): str(v) for k, v in section.items() if _NAME_RE.match(str(v))}
    _map_cache[str(CUSTOM_IMAGES_FILE)] = (stamp, data)
    return data


def _save_map(data: dict[str, dict[str, str]]) -> None:
    write_text_atomic(CUSTOM_IMAGES_FILE, json.dumps(data, ensure_ascii=False, indent=2))


def normalize_image(data: bytes, max_side: int) -> bytes:
    """Any common image format -> WebP bytes, upright and at most `max_side` px. ValueError if it is not an image."""
    if not data:
        raise ValueError("empty image")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("image is larger than 12 MB")
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.width * img.height > _MAX_PIXELS:
                raise ValueError("image has too many pixels")
            img.load()                                   # first frame of an animation; also catches a truncated file
            upright = ImageOps.exif_transpose(img)
            upright.thumbnail((max_side, max_side), _LANCZOS)
            has_alpha = upright.mode in ("RGBA", "LA") or "transparency" in upright.info
            out = io.BytesIO()
            upright.convert("RGBA" if has_alpha else "RGB").save(out, "WEBP", quality=88, method=4)
            return out.getvalue()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:     # UnidentifiedImageError is an OSError
        raise ValueError("not a readable image") from exc


def _file_name(owner: str, webp: bytes) -> str:
    return f"{hashlib.sha1(owner.encode('utf-8')).hexdigest()[:12]}-{hashlib.sha1(webp).hexdigest()[:10]}.webp"


def image_path(kind: str, filename: str) -> Path | None:
    """The stored file for a served URL, or None: unknown kind, a name this module did not produce, or a missing file."""
    if kind not in KINDS or not _NAME_RE.match(filename or ""):
        return None
    path = CUSTOM_IMAGES_DIR / kind / filename
    return path if path.is_file() else None


def image_url(kind: Kind, owner: str) -> str:
    name = _load_map()[kind].get(owner, "")
    return f"/api/custom-image/{kind}/{name}" if name else ""


def image_urls(kind: Kind) -> dict[str, str]:
    """{owner: url} of every picture of one kind, for overlaying a whole list at once."""
    return {owner: f"/api/custom-image/{kind}/{name}" for owner, name in _load_map()[kind].items()}


def stored_files() -> list[tuple[Kind, str]]:
    """(kind, file name) of every picture currently in use, for uploading them to the cloud."""
    mapping = _load_map()
    return [(kind, name) for kind in KINDS for name in sorted(set(mapping[kind].values()))]


def set_image(kind: Kind, owner: str, data: bytes) -> str:
    """Store `data` as the owner's picture (replacing the old one) and return its URL. ValueError for a bad image."""
    if kind not in KINDS or not owner.strip():
        raise ValueError("unknown picture owner")
    webp = normalize_image(data, _MAX_SIDE[kind])
    name = _file_name(owner, webp)
    with _lock:
        folder = CUSTOM_IMAGES_DIR / kind
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f"{name}.{os.getpid()}.{threading.get_ident()}.tmp"
        tmp.write_bytes(webp)
        tmp.replace(folder / name)
        mapping = _load_map()
        old = mapping[kind].get(owner, "")
        updated = {k: dict(v) for k, v in mapping.items()}
        updated[kind][owner] = name
        _save_map(updated)
        if old and old != name:
            (folder / old).unlink(missing_ok=True)
    return f"/api/custom-image/{kind}/{name}"


def clear_image(kind: Kind, owner: str) -> bool:
    """Remove the owner's picture (file and map entry). False when there was none."""
    with _lock:
        mapping = _load_map()
        old = mapping.get(kind, {}).get(owner, "")
        if not old:
            return False
        updated = {k: dict(v) for k, v in mapping.items()}
        del updated[kind][owner]
        _save_map(updated)
        (CUSTOM_IMAGES_DIR / kind / old).unlink(missing_ok=True)
    return True
