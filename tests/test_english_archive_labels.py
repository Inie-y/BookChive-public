"""Files are written with English labels; files saved with the older Korean ones are still read."""
from core.chapter_delete import _TOC_BLOCK_RE
from core.merge import _header_tags_and_global_url
from core.published_at import chapter_link_dates
from core.text_parse import metadata_from_text_header
from core.thread_format import parse_thread_file

_THREAD = '{t}: 제목 글\n{a}: someone\n{d}: Someone S\n{s}: https://x.test/1\n{n}: 2\n{c}: false\n{g}: a, b\n\n══════\n'
_ENGLISH = dict(t='Title', a='Author', d='Display name', s='Source', n='Total tweets', c='Complete', g='Tags')
_KOREAN = dict(t='제목', a='작가', d='표시이름', s='출처', n='총 트윗', c='완료', g='태그')


def test_thread_header_reads_both_label_sets(tmp_path):
    for labels in (_ENGLISH, _KOREAN):
        path = tmp_path / 'x.thread.txt'
        path.write_text(_THREAD.format(**labels), encoding='utf-8')
        meta = parse_thread_file(path)
        assert (meta['title'], meta['author'], meta['display_name'], meta['url']) == ('제목 글', 'someone', 'Someone S', 'https://x.test/1')
        assert (meta['total'], meta['is_complete'], meta['tags']) == (2, False, ['a', 'b'])


def test_article_header_reads_english_labels():
    header = ('Author: W\nTitle: T\nSource: postype\nLink: https://x.test/p\nTags: #a #b\nCandidate tags: #c\n\n'
              '[chapter links]\n  1. https://x.test/p  date:1642859677  views:6\n\n[contents]\n1. T\n')
    meta = metadata_from_text_header(header)
    assert (meta['author'], meta['title'], meta['source_type'], meta['url']) == ('W', 'T', 'postype', 'https://x.test/p')
    assert chapter_link_dates(header) == {1: '1642859677'}
    assert _header_tags_and_global_url(meta, header) == (['a', 'b'], 'https://x.test/p')
    assert _TOC_BLOCK_RE.search(header)


def test_source_label_reads_like_its_korean_form():
    for label in ('Source', '출처'):
        assert metadata_from_text_header(f'{label}: https://x.test/p\n')['source_type'] == 'https://x.test/p'
    assert 'source_type' not in metadata_from_text_header('source: "https://x.test/p"\n')
