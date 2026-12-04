"""Set / remove a series cover or an author profile picture by hand, and serve those pictures."""
from flask import Blueprint, jsonify, request, send_file
from flask.typing import ResponseReturnValue

from api.auth import _require_admin_for_remote_mutation
from core.custom_images import MAX_UPLOAD_BYTES, clear_image, image_path, image_url, set_image

bp = Blueprint("custom_images", __name__)

_MAX_OWNER_LEN = 400


def series_exists(series_id: str) -> bool:
    from core.series_registry import get_series
    return bool(get_series(series_id))


def _drop_caches() -> None:
    # The Library list is cached per signature; this makes the next list build see the new picture at once.
    from api.library_cache import _invalidate_library_cache
    _invalidate_library_cache()


def _uploaded_bytes() -> tuple[bytes | None, ResponseReturnValue | None]:
    file = request.files.get("image")
    if file is None or not file.filename:
        return None, (jsonify({"error": "image file required"}), 400)
    data = file.stream.read(MAX_UPLOAD_BYTES + 1)
    return data, None


def _set(kind: str, owner: str, owner_error: ResponseReturnValue | None) -> tuple[str | None, ResponseReturnValue | None]:
    if owner_error:
        return None, owner_error
    data, error = _uploaded_bytes()
    if error:
        return None, error
    try:
        return set_image(kind, owner, data or b""), None      # type: ignore[arg-type]
    except ValueError as exc:
        return None, (jsonify({"error": str(exc)}), 400)


@bp.route("/api/series/cover", methods=["POST"])
def series_cover_set() -> ResponseReturnValue:
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    series_id = request.form.get("id", "").strip()
    if not series_id:
        return jsonify({"error": "id required"}), 400
    if not series_exists(series_id):
        return jsonify({"error": "series not found"}), 404
    url, error = _set("series", series_id, None)
    if error:
        return error
    _drop_caches()
    return jsonify({"ok": True, "cover": url, "has_custom_cover": True})


@bp.route("/api/series/cover/delete", methods=["POST"])
def series_cover_delete() -> ResponseReturnValue:
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    series_id = str((request.get_json(silent=True) or {}).get("id") or "").strip()
    if not series_id:
        return jsonify({"error": "id required"}), 400
    removed = clear_image("series", series_id)
    if removed:
        _drop_caches()
    return jsonify({"ok": True, "removed": removed, "has_custom_cover": False})


def _author_key_from(value: object) -> tuple[str, ResponseReturnValue | None]:
    key = str(value or "").strip()
    if not key or len(key) > _MAX_OWNER_LEN or not key.startswith(("url:", "handle:", "name:")):
        return "", (jsonify({"error": "author_key required"}), 400)
    return key, None


@bp.route("/api/author/avatar", methods=["POST"])
def author_avatar_set() -> ResponseReturnValue:
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    key, key_error = _author_key_from(request.form.get("author_key"))
    url, error = _set("author", key, key_error)
    if error:
        return error
    _drop_caches()
    return jsonify({"ok": True, "author_avatar": url, "has_custom_avatar": True})


@bp.route("/api/author/avatar/delete", methods=["POST"])
def author_avatar_delete() -> ResponseReturnValue:
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    key, key_error = _author_key_from((request.get_json(silent=True) or {}).get("author_key"))
    if key_error:
        return key_error
    removed = clear_image("author", key)
    if removed:
        _drop_caches()
    return jsonify({"ok": True, "removed": removed, "has_custom_avatar": False})


@bp.route("/api/custom-image/<kind>/<filename>")
def custom_image_serve(kind: str, filename: str) -> ResponseReturnValue:
    path = image_path(kind, filename)
    if path is None:
        return jsonify({"error": "not found"}), 404
    # The name carries the content hash, so a cached copy can never be stale.
    return send_file(path, mimetype="image/webp", max_age=31536000)


# ── series detail payload ─────────────────────────────────────────────────────

def first_member_image_fields(first_live: tuple[str, dict] | None) -> dict:
    """author_key + the cover / profile picture the first live member already has (shown until the user sets their own)."""
    if first_live is None:
        return {'author_key': '', 'fallback_cover': '', 'fallback_avatar': ''}
    from api.library_cache import _resolve_web_image_url
    from core.author_identity import author_key
    fid, meta = first_live
    row = {'id': fid}
    return {
        'author_key': author_key(meta) if str(meta.get('author') or '').strip() else '',
        'fallback_cover': _resolve_web_image_url(row, meta.get('cover') or ''),
        'fallback_avatar': _resolve_web_image_url(row, meta.get('authorAvatar') or meta.get('author_avatar') or ''),
    }


def with_custom_images(series_id: str, base: dict) -> dict:
    """The cached series body plus the user's own pictures, laid over outside the cache so setting or removing one needs
    no cache invalidation. With none set, the first member's picture stands in."""
    custom_cover = image_url('series', series_id)
    key = base.get('author_key') or ''
    custom_avatar = image_url('author', key) if key else ''
    return {
        **base,
        'cover': custom_cover or base.get('fallback_cover', ''), 'has_custom_cover': bool(custom_cover),
        'author_avatar': custom_avatar or base.get('fallback_avatar', ''), 'has_custom_avatar': bool(custom_avatar),
    }
