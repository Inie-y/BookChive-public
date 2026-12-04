"""Machine-translation provenance and the episode number survive crawl -> raw -> library rebuild -> reader payload."""
import pytest

from core import output_render
from core.merge import parse_existing_output
from core import translation_provenance as tp
from mobile_reader import parse_book_header

RAW = {
    "work_id": "111", "episode_id": "222", "episode_no": 417, "episode_total": 434,
    "translation_engine": "gemini", "translation_model": "gemini-3.5-flash", "source_language": "ja",
    "source_title": "第417話", "source_series_title": "霧の探偵",
}
CHUNK = {"title": "제417화 시작", "body": "홈즈는 시계를 보았다.\n\n\"늦었군.\"", "author": "山田太郎",
         "url": "https://kakuyomu.jp/works/111/episodes/222", "source_type": "kakuyomu", "series_title": "안개 속의 탐정",
         "series_id": "111", "platform_raw": RAW}


def render(items, simple):
    settings = {"simple_yaml_header": simple}
    return output_render.build_output_text(items, None, None)[0] if not simple else _simple(items)


def _simple(items):
    # the simple header is what the library files of this project use; build it directly so the test does not depend on settings
    first = items[0]
    return output_render._build_simple_yaml_front_matter(items, first["author"], first["title"], []) + "\n\n본문\n"


@pytest.mark.parametrize("simple", [True, False])
def test_reader_payload_carries_translation_and_episode(tmp_path, simple):
    path = tmp_path / "book.txt"
    path.write_text(render([CHUNK], simple), encoding="utf-8")
    book = parse_book_header(path)
    assert book["translation"] == {"from": "ja", "engine": "gemini", "model": "gemini-3.5-flash",
                                   "sourceTitle": "第417話", "sourceSeriesTitle": "霧の探偵"}
    assert book["episodeNo"] == 417 and book["episodeTotal"] == 434


def test_a_rebuild_from_raw_keeps_the_provenance(tmp_path):
    raw = tmp_path / "raw.txt"
    raw.write_text(_simple([CHUNK]) + "\n\n────────────────────────────────────────\n\n1. 제417화 시작\n\n홈즈는 시계를 보았다.\n", encoding="utf-8")
    items = parse_existing_output(raw)
    assert items and items[0]["platform_raw"] == {k: RAW[k] for k in RAW if k in dict(tp.HEADER_KEYS).values()}
    again = tmp_path / "library.txt"
    again.write_text(_simple(items), encoding="utf-8")
    assert parse_book_header(again)["translation"]["engine"] == "gemini"


def test_untranslated_book_gets_no_translation_notice_but_keeps_the_episode_number(tmp_path):
    plain = dict(CHUNK, platform_raw={"work_id": "111", "episode_no": 5, "episode_total": 9})
    path = tmp_path / "plain.txt"
    path.write_text(_simple([plain]), encoding="utf-8")
    book = parse_book_header(path)
    assert "translation" not in book and book["episodeNo"] == 5 and book["episodeTotal"] == 9


def test_book_without_any_of_it_is_unchanged(tmp_path):
    path = tmp_path / "none.txt"
    path.write_text(_simple([dict(CHUNK, platform_raw={})]), encoding="utf-8")
    book = parse_book_header(path)
    assert "translation" not in book and "episodeNo" not in book
