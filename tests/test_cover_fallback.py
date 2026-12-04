"""A book with no cover of its own can still be shown by the first picture inside its folder (Continue banner fallback)."""
import pytest

from core import cover_fallback as cf


@pytest.fixture()
def library(tmp_path):
    return tmp_path


def _touch(root, *parts):
    path = root.joinpath(*parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")


def test_first_picture_by_name_skips_clips_and_other_files(library):
    for name in ("illust_002.jpg", "illust_001.png", "gif_001.mp4", "notes.txt"):
        _touch(library, "b1", "images", "output", name)
    assert cf.first_body_image_url("b1", library) == "/api/library/b1/images/output/illust_001.png"


def test_empty_when_there_is_nothing_to_show(library):
    _touch(library, "clips", "images", "output", "gif_001.mp4")
    (library / "bare").mkdir()
    assert cf.first_body_image_url("bare", library) == ""          # no images folder
    assert cf.first_body_image_url("clips", library) == ""         # only a clip
    assert cf.first_body_image_url("missing", library) == ""       # no folder at all


def test_id_with_spaces_and_hangul_is_quoted(library):
    _touch(library, "[가명둘] 담장 中", "images", "a.webp")
    url = cf.first_body_image_url("[가명둘] 담장 中", library)
    assert url.startswith("/api/library/%5B%EA%B0%80%EB%AA%85%EB%91%98%5D%20") and url.endswith("/images/a.webp")


def test_add_body_image_only_for_coverless_books_with_pictures(library):
    _touch(library, "b1", "images", "output", "illust_001.jpg")
    cover_less = {"id": "b1", "cover": "", "imageCount": 3}
    cf.add_body_image(cover_less, library)
    assert cover_less["bodyImage"] == "/api/library/b1/images/output/illust_001.jpg"

    for row in ({"id": "b1", "cover": "/c.jpg", "imageCount": 3},          # has its own cover
                {"id": "b1", "cover": "", "imageCount": 0},                # no pictures counted: nothing to look for
                {"id": "nope", "cover": "", "imageCount": 2}):             # counted but the folder is gone
        cf.add_body_image(row, library)
        assert "bodyImage" not in row                                     # the key is absent, so other rows' hashes do not move
