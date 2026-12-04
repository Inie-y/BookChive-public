"""A library file whose header says `platform_raw: {}` must still get its metadata written."""
from mobile_reader import parse_front_matter_metadata


def test_empty_inline_mapping_and_list_are_empty_containers_not_strings():
    meta = parse_front_matter_metadata('---\ntitle: "x"\nplatform_raw: {}\nextra: {}\npairing: []\n---\nbody')
    assert meta["platform_raw"] == {}
    assert meta["extra"] == {}
    assert meta["pairing"] == []
    assert dict(meta.get("platform_raw") or {}) == {}      # what core/book_metadata.py does with it


def test_a_plain_scalar_is_unchanged():
    meta = parse_front_matter_metadata('---\ntitle: "x"\nlanguage: "en"\n---\nbody')
    assert meta["title"] == "x" and meta["language"] == "en"
