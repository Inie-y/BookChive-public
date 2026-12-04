"""User-set series covers and author profile pictures: store, serve, overlay on library rows, remove."""
import io
import json

import pytest
from flask import Flask
from PIL import Image

from core import custom_images as ci

SID = "manual:test-series"
AUTHOR = "url:https://example.com/@a"


def _png(size=(2000, 3000), mode="RGB") -> bytes:
    buf = io.BytesIO()
    Image.new(mode, size, (200, 30, 30) if mode == "RGB" else (200, 30, 30, 128)).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(ci, "CUSTOM_IMAGES_DIR", tmp_path / "custom_images")
    monkeypatch.setattr(ci, "CUSTOM_IMAGES_FILE", tmp_path / "custom_images.json")
    ci._map_cache.clear()
    from api import custom_images as api_mod
    from api import library_cache as lc
    monkeypatch.setattr(api_mod, "series_exists", lambda sid: sid == SID)
    monkeypatch.setattr(lc, "_invalidate_library_cache", lambda: None)
    app = Flask(__name__)
    app.register_blueprint(api_mod.bp)
    return app.test_client(), tmp_path


def _post(client, url, **fields):
    return client.post(url, data=fields, content_type="multipart/form-data")


def test_set_series_cover_resizes_stores_and_serves(env):
    client, tmp = env
    res = _post(client, "/api/series/cover", id=SID, image=(io.BytesIO(_png()), "cover.png"))
    body = res.get_json()
    assert res.status_code == 200 and body["has_custom_cover"] is True
    url = body["cover"]
    assert url.startswith("/api/custom-image/series/") and url.endswith(".webp")
    stored = list((tmp / "custom_images" / "series").glob("*.webp"))
    assert len(stored) == 1
    with Image.open(stored[0]) as img:
        assert max(img.size) <= 1200 and img.format == "WEBP"          # 2000x3000 input is shrunk
    served = client.get(url)
    assert served.status_code == 200 and served.mimetype == "image/webp"


def test_replacing_a_cover_removes_the_old_file(env):
    client, tmp = env
    _post(client, "/api/series/cover", id=SID, image=(io.BytesIO(_png((300, 400))), "a.png"))
    _post(client, "/api/series/cover", id=SID, image=(io.BytesIO(_png((500, 700))), "b.png"))
    assert len(list((tmp / "custom_images" / "series").glob("*.webp"))) == 1


def test_remove_cover_deletes_file_and_mapping(env):
    client, tmp = env
    _post(client, "/api/series/cover", id=SID, image=(io.BytesIO(_png((300, 400))), "a.png"))
    res = client.post("/api/series/cover/delete", json={"id": SID})
    assert res.status_code == 200 and res.get_json()["has_custom_cover"] is False
    assert list((tmp / "custom_images" / "series").glob("*.webp")) == []
    assert ci.image_url("series", SID) == ""


def test_bad_uploads_are_refused_and_write_nothing(env):
    client, tmp = env
    not_image = _post(client, "/api/series/cover", id=SID, image=(io.BytesIO(b"hello"), "x.png"))
    assert not_image.status_code == 400
    unknown = _post(client, "/api/series/cover", id="manual:nope", image=(io.BytesIO(_png((50, 50))), "a.png"))
    assert unknown.status_code == 404
    missing = _post(client, "/api/series/cover", id=SID)
    assert missing.status_code == 400
    assert not (tmp / "custom_images").exists() or list((tmp / "custom_images").rglob("*.webp")) == []


def test_removing_when_nothing_is_set_is_a_harmless_noop(env):
    client, _ = env
    res = client.post("/api/series/cover/delete", json={"id": SID})
    assert res.status_code == 200 and res.get_json()["has_custom_cover"] is False


@pytest.mark.parametrize("name", ["..%2f..%2fsecret.webp", "x.webp", "aaaaaaaaaaaa-bbbbbbbbbb.png"])
def test_serve_route_rejects_names_that_are_not_ours(env, name):
    client, _ = env
    assert client.get(f"/api/custom-image/series/{name}").status_code == 404
    assert client.get("/api/custom-image/other/aaaaaaaaaaaa-bbbbbbbbbb.webp").status_code == 404


def test_transparent_png_is_accepted(env):
    client, _ = env
    res = _post(client, "/api/author/avatar", author_key=AUTHOR, image=(io.BytesIO(_png((100, 100), "RGBA")), "a.png"))
    assert res.status_code == 200 and res.get_json()["author_avatar"].startswith("/api/custom-image/author/")


def test_overlay_adds_series_cover_without_touching_each_works_own_cover(env):
    client, _ = env
    _post(client, "/api/series/cover", id=SID, image=(io.BytesIO(_png((300, 400))), "a.png"))
    _post(client, "/api/author/avatar", author_key=AUTHOR, image=(io.BytesIO(_png((100, 100))), "a.png"))
    from core.custom_image_overlay import apply_custom_images
    rows = [
        {"id": "m1", "seriesId": SID, "cover": "", "author": "A", "author_url": "https://example.com/@a/", "authorAvatar": "old"},
        {"id": "x1", "seriesId": "other:1", "cover": "keep", "author": "A", "author_url": "https://example.com/@b", "authorAvatar": "keep"},
        {"id": "n1", "seriesId": "", "cover": "keep", "author": "A", "authorAvatar": "keep"},        # same NAME, unlinked: not the same author
    ]
    apply_custom_images(rows)
    assert rows[0]["cover"] == ""                                              # the work's own cover is never replaced
    assert rows[0]["seriesCover"].startswith("/api/custom-image/series/")
    assert rows[0]["authorAvatar"].startswith("/api/custom-image/author/")
    assert (rows[1]["cover"], rows[1]["authorAvatar"]) == ("keep", "keep")
    assert (rows[2]["cover"], rows[2]["authorAvatar"]) == ("keep", "keep")
    assert "seriesCover" not in rows[1] and "seriesCover" not in rows[2]       # other series / no series: untouched


def test_removing_author_avatar_restores_original_on_rows(env):
    client, _ = env
    _post(client, "/api/author/avatar", author_key=AUTHOR, image=(io.BytesIO(_png((100, 100))), "a.png"))
    client.post("/api/author/avatar/delete", json={"author_key": AUTHOR})
    from core.custom_image_overlay import apply_custom_images
    rows = [{"id": "m1", "author_url": "https://example.com/@a", "authorAvatar": "old"}]
    apply_custom_images(rows)
    assert rows[0]["authorAvatar"] == "old"


def test_mapping_file_survives_reload_and_signature_moves(env):
    client, tmp = env
    before = ci.custom_images_signature()
    _post(client, "/api/series/cover", id=SID, image=(io.BytesIO(_png((300, 400))), "a.png"))
    assert ci.custom_images_signature() != before
    ci._map_cache.clear()                                                        # a new process reads the same answer
    on_disk = json.loads((tmp / "custom_images.json").read_text(encoding="utf-8"))
    assert list(on_disk["series"]) == [SID] and ci.image_url("series", SID)


def test_series_detail_shows_fallback_until_a_picture_is_set_then_the_custom_one(env, monkeypatch):
    client, _ = env
    from api import series as series_mod
    base = {"id": SID, "author_key": AUTHOR, "fallback_cover": "/first-member.jpg", "fallback_avatar": "/orig-avatar.jpg", "books": []}
    monkeypatch.setattr(series_mod, "_series_detail_base", lambda sid: dict(base))
    before = series_mod.series_detail_payload(SID)
    assert (before["cover"], before["has_custom_cover"]) == ("/first-member.jpg", False)
    assert (before["author_avatar"], before["has_custom_avatar"]) == ("/orig-avatar.jpg", False)
    _post(client, "/api/series/cover", id=SID, image=(io.BytesIO(_png((300, 400))), "a.png"))
    _post(client, "/api/author/avatar", author_key=AUTHOR, image=(io.BytesIO(_png((100, 100))), "a.png"))
    after = series_mod.series_detail_payload(SID)
    assert after["cover"].startswith("/api/custom-image/series/") and after["has_custom_cover"] is True
    assert after["author_avatar"].startswith("/api/custom-image/author/") and after["has_custom_avatar"] is True
    client.post("/api/series/cover/delete", json={"id": SID})
    assert series_mod.series_detail_payload(SID)["cover"] == "/first-member.jpg"      # the removal falls back, never a blank
