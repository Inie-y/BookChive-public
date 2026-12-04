"""The precomputed search matchers must answer exactly like the per-item matchers they replace."""
import pytest

from core import library_index as li

ITEMS = [
    {"id": "a", "file_id": "a", "fileName": "a.txt", "title": "감자기의 환승연애", "author": "감자기", "tags": ["환승연애", "19"], "pairing": [], "fandom": ""},
    {"id": "b", "file_id": "b", "fileName": "b.txt", "title": "별의 지도", "author": "이서", "tags": ["새노래"], "pairing": ["가나"], "fandom": "원작"},
    {"id": "c", "file_id": "c", "fileName": "c.txt", "title": "Hello World", "author": "Kim", "tags": [], "pairing": [], "fandom": ""},
    {"id": "d", "file_id": "d", "fileName": "d.txt", "title": "여행길의 마지막", "author": "다람", "tags": ["결혼"], "pairing": [], "fandom": ""},
]
QUERIES = ["감자기", "별의지도", "별의 지도", "감자귀", "여행긴의 마지막", "환승", "ㅎ", "hello", "  ,  ", "19", "없는말", "감자기, 환승연애"]
MODES = ["all", "title", "title_only", "tag", "author"]


@pytest.fixture()
def index(monkeypatch):
    cached = [dict(item) for item in ITEMS]
    monkeypatch.setattr(li, "_index_cache", {"mtime_ns": 1, "items": cached})
    monkeypatch.setattr(li, "_haystack_memo", {"key": None, "by_mode": {}})
    monkeypatch.setattr(li, "_jamo_memo", {"key": None, "by_mode": {}})
    monkeypatch.setattr(li, "load_library_index", lambda: [dict(item) for item in cached])
    return cached


@pytest.mark.parametrize("fuzzy", [False, True])
def test_precomputed_matcher_equals_the_per_item_matcher(index, fuzzy):
    per_item = li.matches_search_query_fuzzy if fuzzy else li.matches_search_query
    for q in QUERIES:
        for mode in MODES:
            fast = [x["id"] for x in li.query_library_index(q=q, mode=mode, fuzzy=fuzzy)]
            slow = [x["id"] for x in li._filter_library_items(index, q.strip().casefold(), "", "", "", mode, per_item)]
            assert fast == slow, (q, mode, fuzzy)


def test_the_19_chip_searches_the_adult_flag(index):
    index[2]["adult"] = True                      # "Hello World" has the flag but no "19" tag (item "a" has a literal one)
    li._haystack_memo["key"] = None
    for mode in ("tag", "all"):
        found = [x["id"] for x in li.query_library_index(q="19", mode=mode)]
        assert found == ["a", "c"], mode          # the flag counts like a tag; "b" and "d" are not adult


def test_a_fuzzy_query_with_a_short_token_cannot_match():
    assert li.fuzzy_can_match("ㅎㅂㄱ") is False       # under 4 jamo
    assert li.fuzzy_can_match("감자기") is True
    assert li.fuzzy_can_match("감자기 ㅎ") is False    # every token must be fuzzable
    assert li.fuzzy_can_match("  ") is False


def test_a_reloaded_index_rebuilds_the_precomputed_words(index, monkeypatch):
    assert [x["id"] for x in li.query_library_index(q="hello")] == ["c"]
    newer = [dict(item) for item in ITEMS] + [{"id": "e", "file_id": "e", "title": "hello again", "author": "", "tags": []}]
    monkeypatch.setattr(li, "_index_cache", {"mtime_ns": 2, "items": newer})
    monkeypatch.setattr(li, "load_library_index", lambda: [dict(item) for item in newer])
    assert sorted(x["id"] for x in li.query_library_index(q="hello")) == ["c", "e"]


def test_bulk_override_load_reads_only_the_ids_asked_for(tmp_path, monkeypatch):
    from core import overrides as ov
    monkeypatch.setattr(ov, "OVERRIDES_DIR", tmp_path)
    (tmp_path / "t1.json").write_text('{"rating": 4}', encoding="utf-8")
    (tmp_path / "other.json").write_text('{"rating": 2}', encoding="utf-8")
    (tmp_path / "broken.json").write_text("{nope", encoding="utf-8")
    got = ov.load_overrides_bulk(["t1", "missing", "broken"])
    assert got == {"t1": {"rating": 4}}
