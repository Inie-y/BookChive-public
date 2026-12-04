"""Send the user's own pictures to R2, so your-domain.example and the phone can show them while the PC is off.

The cloud serves them at the same URL the PC does (/api/custom-image/<kind>/<name>.webp). The file name carries the content
hash, so "already uploaded" is a plain manifest lookup and a replaced picture is just a new file.
"""
from __future__ import annotations

import base64
from core.custom_images import image_path, stored_files


def push_custom_images() -> tuple[int, int]:
    """Upload every picture not yet confirmed in R2. Returns (uploaded, failed); a failure is retried on the next pass."""
    import cloudflare_sync as cf

    manifest = cf._load_pushed_image_manifest()
    done: dict[str, str] = {}
    uploaded = failed = 0
    for kind, name in stored_files():
        path = image_path(kind, name)
        if path is None:
            continue
        key = f"custom-images/{kind}/{name}"
        fingerprint = cf._image_fingerprint(path)
        if manifest.get(key) == fingerprint:
            continue
        result = cf._post("/api/r2/push-image", {
            "file_id": kind, "filename": name, "scope": "custom",
            "data_b64": base64.b64encode(path.read_bytes()).decode(), "content_type": "image/webp",
        })
        if result and result.get("ok"):
            uploaded += 1
            done[key] = fingerprint
        else:
            failed += 1
            print(f"[custom_images] upload of {kind}/{name} failed; retrying next pass")
    if done:
        cf._record_pushed_images(done)
    return uploaded, failed
