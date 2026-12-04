"""Deleting the tweet a thread was named after renames the thread."""
from core.thread_format import parse_thread_file, write_thread_file
from core.thread_tweet_delete import _rewrite_file_without_tweet

ROOT, SECOND, THIRD = '2000000000000000001', '2000000000000000002', '2000000000000000003'


def _thread(tmp_path, texts, title):
    tweets = [{'num': i + 1, 'tweet_id': tid, 'text': text, 'date': '',
               'images': [] if text else ['images/t/a.webp']}
              for i, (tid, text) in enumerate(zip((ROOT, SECOND, THIRD), texts))]
    return write_thread_file(tmp_path, 'someone', title, 'https://x.com/someone/status/1', tweets,
                             display_name='Some One', root_tweet_id=ROOT)


def _titles(path):
    front = [line for line in path.read_text(encoding='utf-8').splitlines() if line.startswith('title: ')]
    return front, parse_thread_file(path)['title']


def test_the_title_follows_the_new_first_tweet(tmp_path):
    path = _thread(tmp_path, ['old opening\nline', 'new opening\nline'], 'old opening line')
    assert _rewrite_file_without_tweet(path, ROOT)
    assert _titles(path) == (['title: "new opening line"'], 'new opening line')
    assert f'root_tweet_id: "{ROOT}"' in path.read_text(encoding='utf-8')       # the book keeps its id


def test_a_picture_only_tweet_is_passed_over_for_the_title(tmp_path):
    path = _thread(tmp_path, ['old opening', '', 'the text'], 'old opening')
    assert _rewrite_file_without_tweet(path, ROOT)
    assert _titles(path)[1] == 'the text'


def test_a_thread_left_without_text_takes_the_authors_name(tmp_path):
    path = _thread(tmp_path, ['old opening', ''], 'old opening')
    assert _rewrite_file_without_tweet(path, ROOT)
    assert _titles(path) == (['title: "Some One 썰타래"'], 'Some One 썰타래')


def test_a_long_title_cut_by_the_crawl_is_recognised(tmp_path):
    text = 'a' * 100
    path = _thread(tmp_path, [text, 'next'], text[:80])
    assert _rewrite_file_without_tweet(path, ROOT)
    assert _titles(path)[1] == 'next'


def test_a_title_the_user_typed_is_kept(tmp_path):
    path = _thread(tmp_path, ['old opening', 'next'], 'My own name')
    assert _rewrite_file_without_tweet(path, ROOT)
    assert _titles(path)[1] == 'My own name'


def test_deleting_a_later_tweet_keeps_the_title(tmp_path):
    path = _thread(tmp_path, ['same words', 'same words', 'end'], 'same words')
    assert _rewrite_file_without_tweet(path, SECOND)
    assert _titles(path)[1] == 'same words'
