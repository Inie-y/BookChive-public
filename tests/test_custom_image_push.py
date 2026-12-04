"""User-set pictures reach the cloud: files go to R2, rows carry the URLs, and a change wakes the sync watcher."""
import io

import pytest
from PIL import Image

import cloudflare_sync as cf
from core import custom_images as ci
from core.custom_image_push import push_custom_images

SID = "manual:test-series"
AUTHOR = "url:https://example.com/@a"


def _png(color=(200, 30, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (300, 400), color).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture()
def cloud(monkeypatch, tmp_path):
    monkeypatch.setattr(ci, "CUSTOM_IMAGES_DIR", tmp_path / "custom_images")
    monkeypatch.setattr(ci, "CUSTOM_IMAGES_FILE", tmp_path / "custom_images.json")
    ci._map_cache.clear()
    sent: list[dict] = []
    manifest: dict[str, str] = {}
    outcome = {"ok": True}

    def fake_post(path, payload):
        sent.append({"path": path, **payload})
        return {"ok": True} if outcome["ok"] else None

    monkeypatch.setattr(cf, "_post", fake_post)
    monkeypatch.setattr(cf, "_load_pushed_image_manifest", lambda: dict(manifest))
    monkeypatch.setattr(cf, "_record_pushed_images", lambda entries: manifest.update(entries))
    return sent, manifest, outcome


def test_pushes_each_picture_once_to_the_custom_scope(cloud):
    sent, _manifest, _ = cloud
    series_url = ci.set_image("series", SID, _png())
    ci.set_image("author", AUTHOR, _png((10, 90, 200)))

    assert push_custom_images() == (2, 0)
    by_kind = {m["file_id"]: m for m in sent}
    assert set(by_kind) == {"series", "author"}
    assert all(m["path"] == "/api/r2/push-image" and m["scope"] == "custom" and m["content_type"] == "image/webp" for m in sent)
    assert by_kind["series"]["filename"] == series_url.rsplit("/", 1)[1]
    assert by_kind["series"]["data_b64"]

    sent.clear()
    assert push_custom_images() == (0, 0) and sent == []                     # unchanged files are not sent again


def test_a_failed_upload_is_retried_and_a_replaced_picture_is_sent_again(cloud):
    sent, _manifest, outcome = cloud
    ci.set_image("series", SID, _png())

    outcome["ok"] = False
    assert push_custom_images() == (0, 1)
    outcome["ok"] = True
    assert push_custom_images() == (1, 0)                                    # the failure was not remembered

    sent.clear()
    new_url = ci.set_image("series", SID, _png((1, 2, 3)))
    assert push_custom_images() == (1, 0)
    assert [m["filename"] for m in sent] == [new_url.rsplit("/", 1)[1]]       # only the new file; the old one is gone


def test_nothing_to_push_without_pictures(cloud):
    sent, _m, _o = cloud
    assert push_custom_images() == (0, 0) and sent == []


def test_push_rows_carry_series_cover_and_author_avatar(cloud, monkeypatch):
    from api import library_cache as lc
    monkeypatch.setattr(lc, "series_ratings", lambda: {})
    monkeypatch.setattr(lc, "_fetch_source_status_map", lambda: {})
    ci.set_image("series", SID, _png())
    ci.set_image("author", AUTHOR, _png((10, 90, 200)))

    rows = lc.book_rows_for_push([
        {"id": "m1", "seriesId": SID, "cover": "own.jpg", "author": "A", "author_url": "https://example.com/@a", "authorAvatar": "old"},
        {"id": "x1", "seriesId": "other:1", "cover": "keep", "author": "A", "author_url": "https://example.com/@b", "authorAvatar": "keep"},
    ])
    assert rows[0]["cover"] == "own.jpg" and rows[0]["seriesCover"].startswith("/api/custom-image/series/")
    assert rows[0]["authorAvatar"].startswith("/api/custom-image/author/")
    assert "seriesCover" not in rows[1] and rows[1]["authorAvatar"] == "keep"


def test_watcher_signature_moves_when_a_picture_is_set_or_removed(cloud, tmp_path):
    from core.sync_watch import watch_signature
    index = tmp_path / "index.json"
    index.write_text("{}", encoding="utf-8")
    before = watch_signature(index)
    ci.set_image("series", SID, _png())
    after_set = watch_signature(index)
    assert after_set != before
    ci.clear_image("series", SID)
    assert watch_signature(index) != after_set
