"""A Postype link card is one thing in the body, not a dozen lines of its parts."""
from core.body_blocks import text_to_blocks
from core.html_render import html_to_blocks, html_to_visible_text
from core.link_card import parse_marker, strip_markers

_URL = 'https://posty.pe/example1'
_HTML = f'''<div><p><a href="{_URL}"><span>{_URL}</span></a></p>
<figure class="postype-embed postype-embed-normal-post" data-url="{_URL}"><div class="inner"><div class="embed-card">
<div class="embed-header"><div class="embed-avatar" style="background-image: url('https://x.test/a.png');"></div>
<div class="embed-author">가명열</div></div>
<div class="embed-body"><a class="embed-link" href="{_URL}"><h5 class="embed-title">하트 [1] * 2</h5></a>
<div class="embed-subtitle">가온</div><div class="embed-description">&lt;소개&gt; &amp; 글</div><div class="embed-price">0P</div></div>
<div class="embed-footer"><span class="embed-icon"><img src="https://x.test/assets/img/icon/view_icon.svg"></span>
<span class="embed-count">8.1천</span></div></div></div></figure><p><span>1편 보고 오셔야합니다~</span></p></div>'''
_CARD = {'url': _URL, 'title': '하트 [1] * 2', 'subtitle': '가온', 'author': '가명열', 'description': '<소개> & 글'}


def test_blocks_hold_one_card_and_the_text_after_it():
    blocks = html_to_blocks(_HTML)
    assert blocks[0] == {'type': 'link-card', **_CARD}
    assert [b['type'] for b in blocks] == ['link-card', 'para']


def test_flat_text_holds_one_marker_line_that_reads_back():
    lines = html_to_visible_text(_HTML, keep_images=True, keep_format=True, keep_align=True, join_inline=True).split('\n')
    assert len(lines) == 2
    assert parse_marker(lines[0]) == _CARD
    assert text_to_blocks('\n'.join(lines))[0] == {'type': 'link-card', **_CARD}
    assert strip_markers('\n'.join(lines)).strip() == '1편 보고 오셔야합니다~'


def test_other_embeds_are_left_alone():
    html = '<figure class="postype-embed"><iframe src="https://www.youtube.com/embed/abcdefghijk"></iframe></figure>'
    assert [b['type'] for b in html_to_blocks(html)] == ['yt']
