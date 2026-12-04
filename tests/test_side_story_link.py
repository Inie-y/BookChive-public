"""A subtitle "<other title> 外 / 외전 / 번외" groups the side story with that work of the same author."""
import pytest

from core.merge_suggestions import build_consolidate_suggestions


def _book(file_id, title, subtitle='', author='가명아홉', series_id=''):
    return {'file_id': file_id, 'title': title, 'subtitle': subtitle, 'author': author, 'series_id': series_id}


def _suggest(books, tmp_path):
    return build_consolidate_suggestions(books, set(), tmp_path, lambda sid, kind: '', registry_of=lambda fid: None)


@pytest.mark.parametrize('mark', ['外', ' 외전', ' 번외'])
@pytest.mark.parametrize('series_id', ['postype:1', ''])
def test_side_story_subtitle_groups_the_two_works(tmp_path, mark, series_id):
    books = [
        _book('main', '달려가라 아무개', '김하늘 이바다'),
        _book('side', '영차영차 홍길동', f'달려가라 아무개{mark}', series_id=series_id),
    ]
    suggestions = _suggest(books, tmp_path)
    assert [sorted(s['book_ids']) for s in suggestions] == [['main', 'side']]


@pytest.mark.parametrize('other', [
    _book('side', '영차영차 홍길동', '달려가라 아무개 外', author='다른 작가'),
    _book('side', '영차영차 홍길동', '달려가라 外'),
    _book('side', '영차영차 홍길동', '달려가라 아무개'),
])
def test_other_author_or_partial_title_or_no_mark_stays_apart(tmp_path, other):
    assert _suggest([_book('main', '달려가라 아무개'), other], tmp_path) == []
