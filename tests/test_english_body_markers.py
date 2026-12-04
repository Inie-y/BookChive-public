"""Body markers are written in English; text saved with the older Korean ones reads the same."""
from core.body_blocks import text_to_blocks
from core.html_render import html_to_visible_text

_ENGLISH = '\n'.join([
    '[image: images/a.webp]', '[gif: images/p.webp|images/v.mp4]', '[gallery: images/a.webp||images/b.webp]',
    '[box]', 'in a box', '[/box]', '[callout]', 'called out', '[/callout]', '[quote]', 'quoted', '[/quote]',
    '[more: Title]', 'hidden', '[/more]', '[bubble:left]hello', '[link-card: {"url": "https://x.test/p", "title": "T"}]',
])
_KOREAN = (_ENGLISH.replace('[image:', '[삽화:').replace('[gif:', '[움짤:').replace('[gallery:', '[갤러리:')
           .replace('box]', '박스]').replace('callout]', '콜아웃]').replace('quote]', '인용구]').replace('[more:', '[더보기:')
           .replace('[/more]', '[/더보기]').replace('[bubble:', '[말풍선:').replace('[link-card:', '[링크카드:'))


def test_both_spellings_give_the_same_blocks():
    blocks = text_to_blocks(_ENGLISH)
    assert [b['type'] for b in blocks] == [
        'image', 'video', 'gallery', 'box', 'callout', 'pullquote', 'spoiler', 'bubble', 'link-card']
    assert text_to_blocks(_KOREAN) == blocks


def test_html_is_written_with_english_markers():
    html = ('<p><img src="https://x.test/a.png"></p><blockquote><p>q</p></blockquote>'
            '<details><summary>s</summary><p>d</p></details>')
    text = html_to_visible_text(html, keep_images=True, keep_format=True)
    assert '[image: https://x.test/a.png]' in text and '[box]' in text and '[more:' in text and '[/more]' in text
