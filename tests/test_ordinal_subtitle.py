"""The same title with order-mark subtitles ("하나" / "둘") is suggested as one series, in that order."""
import pytest

from core.merge_suggestions import build_consolidate_suggestions


def _book(file_id, subtitle, title='술래놀이', author='aa', date=''):
    return {'file_id': file_id, 'title': title, 'subtitle': subtitle, 'author': author, 'publishedAt': date}


def _suggest(books, tmp_path):
    return build_consolidate_suggestions(books, set(), tmp_path, lambda sid, kind: '', registry_of=lambda fid: None)


@pytest.mark.parametrize('first, second', [
    ('하나', '둘'), ('첫 번째', '두번째'), ('1', '2'), ('1화', '2화'), ('상', '하'), ('上', '下'), ('아홉', '열'),
])
def test_numbered_subtitles_group_in_order(tmp_path, first, second):
    # dated the wrong way round: the subtitle decides the order
    books = [_book('b', second, date='2026-01-01'), _book('a', first, date='2026-02-01')]
    suggestions = _suggest(books, tmp_path)
    assert [s['book_ids'] for s in suggestions] == [['a', 'b']]
    assert suggestions[0]['series_title'] == '술래놀이'


@pytest.mark.parametrize('books', [
    [_book('a', '하나'), _book('b', '하나')],
    [_book('a', ''), _book('b', '')],
    [_book('a', '하나'), _book('b', '김하늘 이바다')],
    [_book('a', '하나'), _book('b', '둘', author='다른 작가')],
    [_book('a', '하나'), _book('b', '둘', title='술래잡기')],
])
def test_duplicates_and_unrelated_books_stay_apart(tmp_path, books):
    assert _suggest(books, tmp_path) == []
