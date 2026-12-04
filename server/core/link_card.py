"""Postype link cards (`<figure class="postype-embed">`, a post linked inside a post).

Read as ordinary HTML, one card became a dozen body lines (author, date, tags, view / like icons and counts). It is one
thing: the figure is swapped for a paragraph holding one marker line, `[link-card: {json}]`, which both extraction paths
(flat text and blocks) carry through. The reader draws it (design/reader-utils.tsx).

The JSON never holds `[ ] < > & *` literally (they are \\u escapes), so the marker survives the tag stripping, entity
decoding and bold / italic rules that run over body text.
"""
from __future__ import annotations

import html as _html
import json
import re
from typing import Any

PREFIX = '[link-card: '
_LINE_RE = re.compile(r'^[ \t]*\[(?:link-card|링크카드): (\{[^\[\]\n]*\})\][ \t]*$', re.MULTILINE)
_FIGURE_RE = re.compile(
    r'<figure\b(?=[^>]*\bclass=["\'][^"\']*\bpostype-embed\b)[^>]*>.*?</figure\s*>',
    re.IGNORECASE | re.DOTALL,
)
_ESCAPES = {'[': '\\u005b', ']': '\\u005d', '<': '\\u003c', '>': '\\u003e', '&': '\\u0026', '*': '\\u002a'}
_FIELDS = ('url', 'title', 'subtitle', 'author', 'description', 'image')


def marker(card: dict[str, str]) -> str:
    kept = {key: card[key] for key in _FIELDS if card.get(key)}
    body = json.dumps(kept, ensure_ascii=False)
    # only inside the JSON's strings can these appear (the object itself has none of them)
    return PREFIX + ''.join(_ESCAPES.get(ch, ch) for ch in body) + ']'


def parse_marker(line: str) -> dict[str, str] | None:
    """The card a marker line holds, or None for any other line."""
    m = _LINE_RE.fullmatch(str(line or '').strip())
    if not m:
        return None
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return None
    if not isinstance(data, dict) or not data.get('url') or not data.get('title'):
        return None
    return {key: str(data[key]) for key in _FIELDS if data.get(key)}


def strip_markers(text: str) -> str:
    """Body text without its card lines: a card is not part of the writing (excerpts, character counts)."""
    return _LINE_RE.sub('', str(text or ''))


def card_from_figure(figure_html: str) -> dict[str, str] | None:
    """The card of one embed figure; None when it is some other embed (a player, ...), which is then read as before."""
    from bs4 import BeautifulSoup

    figure = BeautifulSoup(figure_html, 'html.parser').find('figure')
    if figure is None or figure.find(class_='embed-card') is None:
        return None

    def text(name: str) -> str:
        found = figure.find(class_=name)
        return ' '.join(found.get_text(' ').split()) if found else ''

    link = figure.find('a', class_='embed-link')
    url = str(figure.get('data-url') or (link.get('href') if link else '') or '')
    title = text('embed-title')
    if not url.startswith('http') or not title:
        return None
    return {'url': url, 'title': title, 'subtitle': text('embed-subtitle'), 'author': text('embed-author'),
            'description': text('embed-description'), 'image': _thumbnail(figure)}


def _thumbnail(figure: Any) -> str:
    """The card's own picture, if it has one: not the author's avatar, not the view / like / comment icons."""
    for tag in figure.find_all(True):
        names = ' '.join(tag.get('class') or [])
        if 'avatar' in names:
            continue
        if re.search(r'thumb|cover|image', names):
            style = re.search(r'url\(\s*["\']?(https?://[^"\')\s]+)', str(tag.get('style') or ''))
            if style:
                return style.group(1)
        if tag.name == 'img' and not tag.find_parent(class_='embed-icon'):
            src = str(tag.get('src') or tag.get('data-src') or '')
            if src.startswith('http') and '/assets/img/' not in src:
                return src
    return ''


def _without_url_paragraph(html: str, url: str) -> str:
    """`html` (what precedes a card) minus a last paragraph that is nothing but the card's own link."""
    last = html.rfind('<p')
    if last < 0:
        return html
    tail = html[last:]
    if not re.fullmatch(r'<p\b[^>]*>.*?</p\s*>\s*', tail, flags=re.IGNORECASE | re.DOTALL):
        return html
    visible = _html.unescape(re.sub(r'<[^>]+>', '', tail)).strip()
    return html[:last] if visible == url else html


def replace_link_cards(html: str) -> str:
    """Content HTML with every link card turned into a one-line marker paragraph."""
    out = ''
    done = 0
    for m in _FIGURE_RE.finditer(html or ''):
        card = card_from_figure(m.group(0))
        if card is None:
            continue
        out = _without_url_paragraph(out + html[done:m.start()], card['url'])
        out += f'<p>{marker(card)}</p>'
        done = m.end()
    return out + (html or '')[done:]
