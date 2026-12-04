"""HTML → visible text / HTML → reader block structure.

Pure HTML parsing — no file I/O, no library-specific policy.
"""
from __future__ import annotations

import html as _html
import re
from typing import Any
from urllib.parse import unquote, urljoin

from core.br_split import BR, split_br_paragraphs
from core.link_card import parse_marker, replace_link_cards
from core.postype_parsing import classify_blockquote_class
from core.text_patterns import GIF_URL_RE


def html_to_visible_text(text: str, keep_images: bool = False, keep_format: bool = False, keep_align: bool = False, join_inline: bool = False) -> str:
    """HTML 문자열에서 보이는 텍스트만 추출한다.

    keep_images=True  → <img src="..."> 를 [image: URL] 마커로 보존
    keep_format=True  → 서식 마커 보존:
        <strong>/<b>      → **bold**
        <em>/<i>          → *italic*
        <hr>              → --- (구분선)
        <blockquote>      → [box] ... [/box]
        <details>/<summary> → [more: 제목] ... [/more]
    keep_align=True   → 문단 정렬 마커 보존:
        <p class="ql-align-center"> → [align:center] 접두사 (left는 기본이므로 생략)
        <p style="text-align:right"> → [align:right] 접두사
    join_inline=True  → inline tags (span, a, font, ...) vanish WITHOUT a space, as in the browser. For prose (Postype): a span
        around the dots in "word<span>……</span> next" used to read "word …… next" (the reader's blocks never had that space).
        Off for everything else: a row of <span>s that CSS spaces apart (a forum's author / date line) would run together.
    """
    text = re.sub(r'(?is)<(script|style|noscript|svg)\b.*?</\1>', ' ', text or '')
    text = replace_link_cards(text)
    if keep_align:
        def _inject_align(m: re.Match[str]) -> str:
            attrs = m.group(2) or ''
            align = ''
            cls_m = re.search(r'\bql-align-(center|right|justify)\b', attrs, re.IGNORECASE)
            if cls_m:
                align = cls_m.group(1).lower()
            else:
                style_m = re.search(r'text-align\s*:\s*(center|right|justify)', attrs, re.IGNORECASE)
                if style_m:
                    align = style_m.group(1).lower()
            return m.group(0) + (f'[align:{align}]' if align else '')
        text = re.sub(r'(?i)<(p|h[1-6])\b([^>]*?)>', _inject_align, text)
    if keep_images:
        def _img_marker(m: re.Match[str]) -> str:
            src = re.search(r'\bsrc=["\']([^"\']+)["\']', m.group(0)) or \
                  re.search(r'\bdata-src=["\']([^"\']+)["\']', m.group(0))
            if src and src.group(1).startswith('http'):
                url = src.group(1)
                # Animated gif -> [움짤:] so core/image_store.py transcodes it to
                # mp4+poster instead of saving it as a static <img> (which used to
                # make the reader load/hold the whole animation in the DOM on
                # every scroll). See devlogs/TODO.md gif backend subitem 1/3.
                if GIF_URL_RE.search(url):
                    return '\n[gif: ' + url + ']\n'
                return '\n[image: ' + url + ']\n'
            return ' '
        text = re.sub(r'(?i)<img\b[^>]*>', _img_marker, text)
    def _iframe_marker(m: re.Match[str]) -> str:
        src = re.search(r'\bsrc=["\']([^"\']+)["\']', m.group(0))
        if not src:
            return ' '
        src_value = src.group(1)
        yt = re.search(
            r'(?:youtu\.be/|(?:www\.)?(?:music\.)?youtube(?:-nocookie)?\.com/(?:watch\?[^"\'<>\s]*?v=|embed/|shorts/))([A-Za-z0-9_-]{11})',
            src_value,
            flags=re.IGNORECASE,
        )
        if yt:
            return '\nhttps://www.youtube.com/watch?v=' + yt.group(1) + '\n'
        sc = re.search(r'w\.soundcloud\.com/player/\?[^"\'<>\s]*\burl=([^&"\'<>\s]+)', src_value, flags=re.IGNORECASE)
        if sc:
            sc_url = unquote(sc.group(1)).split('&')[0].rstrip('/')
            if sc_url.startswith('http'):
                return '\n' + sc_url + '\n'
        if re.match(r'https?://soundcloud\.com/[^\s"\'<>]+$', src_value, flags=re.IGNORECASE):
            return '\n' + src_value.rstrip('/') + '\n'
        return ' '
    text = re.sub(r'(?i)<iframe\b[^>]*>', _iframe_marker, text)
    if keep_format:
        # bold / italic — 먼저 처리해야 내부 태그가 남지 않음
        text = re.sub(r'(?i)<(strong|b)\b[^>]*>(.*?)</\1>', lambda m: '**' + m.group(2) + '**', text, flags=re.DOTALL)
        text = re.sub(r'(?i)<(em|i)\b[^>]*>(.*?)</\1>', lambda m: '*' + m.group(2) + '*', text, flags=re.DOTALL)
        # 수평선
        text = re.sub(r'(?i)<hr\b[^>]*/?\s*>', '\n---\n', text)
        # 글자박스 (blockquote) -- marker depends on the Postype editor style
        # class (see core/html_render.py::_blocks_from's blockquote branch
        # for the authoritative CSS-backed mapping): type1/type4 (no border,
        # decorative quote mark) -> pull-quote, type3 (border all sides) ->
        # callout, type2/unclassed (border-left only, or no site-specific
        # class at all -- Joara/DC/general web) -> box (marker-left, the
        # long-standing default, kept for backward compatibility).
        def _blockquote_marker(m: re.Match[str]) -> str:
            attrs = m.group(1) or ''
            inner_html = m.group(2) or ''
            cls_m = re.search(r'class=["\']([^"\']*)["\']', attrs)
            cls = cls_m.group(1) if cls_m else ''
            # This plain-text marker format has no bubble/comment-card
            # representation, so bubble_left/bubble_right/box all fall back
            # to '박스' -- same behavior as before, just via the shared
            # classifier (see html_to_blocks's blockquote branch below for
            # the fuller category set).
            category = classify_blockquote_class(cls)
            if category == 'callout':
                marker = 'callout'
            elif category == 'pullquote':
                marker = 'quote'
            else:
                marker = 'box'
            return f'\n[{marker}]\n{inner_html}\n[/{marker}]\n'
        text = re.sub(r'(?is)<blockquote\b([^>]*)>(.*?)</blockquote\s*>', _blockquote_marker, text)
        # 더보기 (details/summary)
        text = re.sub(r'(?i)<details\b[^>]*>', '', text)
        text = re.sub(r'(?i)<summary\b[^>]*>', '\n[more: ', text)
        text = re.sub(r'(?i)</summary\s*>', ']\n', text)
        text = re.sub(r'(?i)</details\s*>', '\n[/more]\n', text)
    text = re.sub(r'(?i)<\s*br\s*/?\s*>', '\n', text)
    text = re.sub(r'(?i)</\s*(p|div|li|tr|h[1-6]|article|section|main)\s*>', '\n', text)
    if join_inline:
        text = re.sub(r'(?i)</?(?:span|a|font|u|s|strike|del|ins|mark|small|big|sub|sup|abbr|cite|code|kbd|time|label)\b[^>]*>', '', text)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = _html.unescape(text)
    lines = [re.sub(r'\s+', ' ', line).strip() for line in text.splitlines()]
    result = '\n'.join(line for line in lines if line)
    if keep_align:
        # Merge orphaned [align:x] prefix lines with the next content line.
        # Happens when the <p> tag contains a newline before the text content.
        result = re.sub(r'(\[align:[a-z]+\])\n', r'\1', result)
    return result


# ── inline walker helpers (pure, no bs4 dependency) ─────────────────────────

def _color_category_from_style(style: str) -> str:
    style = str(style or '')
    m = re.search(r'color\s*:\s*([^;]+)', style, re.IGNORECASE)
    if not m:
        return ''
    value = m.group(1).strip().lower()
    if 'postype-post-text-color-gray' in value or 'gray' in value or 'grey' in value:
        return 'muted'
    rgb = re.search(r'rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})', value)
    if rgb:
        r, g, b = (max(0, min(255, int(x))) for x in rgb.groups())
        if max(r, g, b) - min(r, g, b) <= 18 and 70 <= (r + g + b) / 3 <= 230:
            return 'muted'
    hex_m = re.fullmatch(r'#([0-9a-f]{3}|[0-9a-f]{6})', value)
    if hex_m:
        raw = hex_m.group(1)
        if len(raw) == 3:
            raw = ''.join(ch * 2 for ch in raw)
        r, g, b = int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
        if max(r, g, b) - min(r, g, b) <= 18 and 70 <= (r + g + b) / 3 <= 230:
            return 'muted'
    return ''


def _color_category_from_class(cls: str) -> str:
    cls = str(cls or '').lower()
    if 'color-gray' in cls or 'color-grey' in cls or 'text-gray' in cls or 'text-grey' in cls:
        return 'muted'
    return ''


def _inline_text_node(text: str, bold: bool = False, italic: bool = False, color: str = '') -> str | dict[str, object]:
    node: dict[str, object] = {'text': text}
    if bold:
        node['b'] = True
    if italic:
        node['i'] = True
    if color:
        node['color'] = color
    return node if len(node) > 1 else text


def _merge_inlines(nodes: list) -> list:
    """Merge consecutive plain strings and strip empty nodes."""
    merged: list[str | dict[str, object]] = []
    for node in nodes:
        if isinstance(node, str) and merged and isinstance(merged[-1], str):
            merged[-1] += node
        else:
            merged.append(node)
    # Remove empty strings
    return [n for n in merged if n != '' and n != {}]


def _inlines_empty(nodes: list) -> bool:
    for n in nodes:
        text = n if isinstance(n, str) else n.get('text', '') if isinstance(n, dict) and 'url' not in n else n.get('text', '')
        if text.strip():
            return False
    return True


# ── font category helpers (pure, no bs4 dependency) ─────────────────────────

_FONT_CLASS_MAP = {
    'ql-font-serif': 'serif',
    'ql-font-sans-serif': 'sans-serif',
    'ql-font-monospace': 'monospace',
    'font-serif': 'serif',
    'font-sans-serif': 'sans-serif',
    'font-monospace': 'monospace',
}


def _extract_font_category(cls: str) -> str:
    for css_class, category in _FONT_CLASS_MAP.items():
        if css_class in cls:
            return category
    return ''


_SERIF_STYLE_RE = re.compile(r'(?<!sans-)\bserif\b|myeongjo|myungjo|batang|바탕|명조')


def _font_category_from_style(style: str) -> str:
    style = str(style or '').casefold()
    if 'font-family' not in style:
        return ''
    # sans-serif / Pretendard first: "serif" is a substring of "sans-serif", which used to make every sans-serif span a serif one
    if 'sans-serif' in style or 'pretendard' in style:
        return 'sans-serif'
    if _SERIF_STYLE_RE.search(style):
        return 'serif'
    if 'monospace' in style:
        return 'monospace'
    return ''


def _own_font_category(node: Any) -> str:
    return _extract_font_category(' '.join(node.get('class') or [])) or _font_category_from_style(str(node.get('style') or ''))


def _letters(text: str) -> int:
    return sum(1 for ch in text if ch.isalnum())


def _font_category_from_descendants(tag: Any) -> str:
    """The font a paragraph is shown in: its own class / style, else the font that covers MOST of its letters through nested
    spans. One styled span used to decide for the whole paragraph, so a copy-pasted "…" carrying its own font made a dialogue line
    serif in the reader while the original page shows it in one font (2026-11-18, 157 paragraphs of one post). Spans without a
    letter (punctuation only) never count."""
    direct = _own_font_category(tag)
    if direct:
        return direct
    total = _letters(tag.get_text())
    if not total:
        return ''
    weight: dict[str, int] = {}

    def walk(node: Any) -> None:
        for child in node.children:
            if not hasattr(child, 'find_all'):
                continue                                   # a text node
            found = _own_font_category(child)
            if found:
                weight[found] = weight.get(found, 0) + _letters(child.get_text())
            else:
                walk(child)

    walk(tag)
    if not weight:
        return ''
    category, covered = max(weight.items(), key=lambda item: item[1])
    return category if covered * 2 > total else ''


# ── align extractor (pure, no bs4 dependency) ───────────────────────────────

def _get_align(tag: Any) -> str:
    cls = ' '.join(tag.get('class') or [])
    m = re.search(r'\bql-align-(center|right|justify)\b', cls)
    if m:
        return m.group(1)
    style = str(tag.get('style') or '')
    m2 = re.search(r'text-align\s*:\s*(center|right|justify)', style, re.IGNORECASE)
    if m2:
        return m2.group(1).lower()
    return ''


# ── image/embed URL resolvers (pure, no bs4 dependency except tag.get) ──────

def _img_url(tag: Any, image_base_url: str = '') -> str:
    src = tag.get('src') or tag.get('data-src') or ''
    if not src:
        return ''
    src = str(src)
    if src.startswith('http'):
        return src
    if image_base_url:
        return urljoin(image_base_url, src)
    return src


def _yt_block_from_src(src: str) -> dict | None:
    yt_m = re.search(
        r'(?:youtu\.be/|(?:www\.)?(?:music\.)?youtube(?:-nocookie)?\.com/(?:watch\?[^"\'<>\s]*?v=|embed/|shorts/))([A-Za-z0-9_-]{11})',
        str(src or ''),
        flags=re.IGNORECASE,
    )
    if not yt_m:
        return None
    vid = yt_m.group(1)
    return {'type': 'yt', 'videoId': vid, 'url': f'https://www.youtube.com/watch?v={vid}'}


def _soundcloud_block_from_src(src: str) -> dict | None:
    src = str(src or '').strip()
    sc_m = re.search(r'w\.soundcloud\.com/player/\?[^"\'<>\s]*\burl=([^&"\'<>\s]+)', src, flags=re.IGNORECASE)
    if sc_m:
        url = unquote(sc_m.group(1)).split('&')[0].rstrip('/')
        if url.startswith('http'):
            return {'type': 'soundcloud', 'url': url}
    if re.match(r'https?://(?:on\.)?soundcloud\.com/[^\s"\'<>]+$', src, flags=re.IGNORECASE):
        return {'type': 'soundcloud', 'url': src.rstrip('/')}
    return None


def _soundcloud_block_from_tag(tag: Any) -> dict | None:
    data_url = str(tag.get('data-url') or '').strip()
    if re.match(r'https?://(?:on\.)?soundcloud\.com/[^\s"\'<>]+$', data_url, flags=re.IGNORECASE):
        block: dict[str, object] = {'type': 'soundcloud', 'url': data_url.rstrip('/')}
        iframe = tag.find('iframe')
        embed_url = str(iframe.get('src') or '').strip() if iframe else ''
        if embed_url.startswith('http'):
            block['embed_url'] = embed_url
        height_m = re.search(r'height\s*:\s*(\d{2,4})px', str(tag), flags=re.IGNORECASE)
        if height_m:
            try:
                block['height'] = max(120, min(720, int(height_m.group(1))))
            except Exception:
                pass
        return block
    for iframe in tag.find_all('iframe'):
        src_block = _soundcloud_block_from_src(str(iframe.get('src') or ''))
        if src_block:
            return src_block
    return None


def html_to_blocks(html: str, image_base_url: str = '') -> list:
    """Convert HTML to BodyBlock[] JSON without a Markdown intermediate step.

    Produces clean block/inline JSON that the reader consumes directly.
    No ** or * markers are generated — bold/italic are stored as inline objects.
    Returns an empty list for empty or whitespace-only input.

    Block types produced: gap | hr | image | gallery | para | box | spoiler | bubble
    Inline types: str (plain) | {text, b?:True, i?:True} | {url, text?}
    """
    from bs4 import BeautifulSoup, NavigableString, Tag

    if not html or not html.strip():
        return []

    # ── inline walker (needs NavigableString/Tag isinstance checks, so this
    # stays nested inside the lazy bs4 import rather than moving to module
    # level) ─────────────────────────────────────────────────────────────────

    def _collect_inlines(node: Any, bold: bool = False, italic: bool = False, color: str = '') -> list:
        """Recursively collect inline nodes from an HTML subtree."""
        result: list[str | dict[str, object]] = []
        for child in node.children:
            if isinstance(child, NavigableString):
                text = str(child)
                if not text:
                    continue
                result.append(_inline_text_node(text, bold=bold, italic=italic, color=color))
            elif isinstance(child, Tag):
                tag = child.name.lower() if child.name else ''
                if tag in ('script', 'style', 'noscript', 'svg'):
                    continue
                cls = ' '.join(child.get('class') or [])
                child_color = _color_category_from_style(str(child.get('style') or '')) or _color_category_from_class(cls) or color
                if tag in ('strong', 'b'):
                    result.extend(_collect_inlines(child, bold=True, italic=italic, color=child_color))
                elif tag in ('em', 'i'):
                    result.extend(_collect_inlines(child, bold=bold, italic=True, color=child_color))
                elif tag == 'u':
                    for sub in _collect_inlines(child, bold=bold, italic=italic, color=child_color):
                        if isinstance(sub, str):
                            node = _inline_text_node(sub, bold=bold, italic=italic, color=child_color)
                            result.append(({**node, 'u': True} if isinstance(node, dict) else {'text': node, 'u': True}))
                        elif isinstance(sub, dict) and 'text' in sub:
                            result.append({**sub, 'u': True})
                        else:
                            result.append(sub)
                elif tag in ('s', 'del', 'strike'):
                    for sub in _collect_inlines(child, bold=bold, italic=italic, color=child_color):
                        if isinstance(sub, str):
                            node = _inline_text_node(sub, bold=bold, italic=italic, color=child_color)
                            result.append(({**node, 's': True} if isinstance(node, dict) else {'text': node, 's': True}))
                        elif isinstance(sub, dict) and 'text' in sub:
                            result.append({**sub, 's': True})
                        else:
                            result.append(sub)
                elif tag == 'a':
                    href = child.get('href', '')
                    inner = child.get_text()
                    if href and inner.strip():
                        result.append({'url': str(href), 'text': inner.strip()})
                    elif inner.strip():
                        result.append(inner.strip())
                elif tag == 'br':
                    result.append(BR)      # core.br_split turns it into a new paragraph
                elif tag == 'img':
                    pass  # images handled at block level
                elif tag == 'sup':
                    for sub_node in _collect_inlines(child, bold=bold, italic=italic, color=child_color):
                        if isinstance(sub_node, str):
                            node = _inline_text_node(sub_node, bold=bold, italic=italic, color=child_color)
                            result.append(({**node, 'sup': True} if isinstance(node, dict) else {'text': node, 'sup': True}))
                        elif isinstance(sub_node, dict) and 'text' in sub_node:
                            result.append({**sub_node, 'sup': True})
                        else:
                            result.append(sub_node)
                elif tag == 'sub':
                    for sub_node in _collect_inlines(child, bold=bold, italic=italic, color=child_color):
                        if isinstance(sub_node, str):
                            node = _inline_text_node(sub_node, bold=bold, italic=italic, color=child_color)
                            result.append(({**node, 'sub': True} if isinstance(node, dict) else {'text': node, 'sub': True}))
                        elif isinstance(sub_node, dict) and 'text' in sub_node:
                            result.append({**sub_node, 'sub': True})
                        else:
                            result.append(sub_node)
                else:
                    result.extend(_collect_inlines(child, bold=bold, italic=italic, color=child_color))
        return result

    # ── block walker ──────────────────────────────────────────────────────────

    def _blocks_from(container: Any) -> list:
        blocks = []

        def _add_para(inlines: list, align: str = '', font_category: str = '') -> None:
            merged = _merge_inlines(inlines)
            if not merged or _inlines_empty(merged):
                return
            b = {'type': 'para', 'inlines': merged}
            if align:
                b['align'] = align
            if font_category:
                b['font_category'] = font_category
            blocks.append(b)

        for child in container.children:
            if isinstance(child, NavigableString):
                text = str(child).strip()
                if text:
                    blocks.append({'type': 'para', 'inlines': [text]})
                continue

            if not isinstance(child, Tag):
                continue

            tag = child.name.lower() if child.name else ''

            if tag in ('script', 'style', 'noscript', 'svg'):
                continue

            elif tag == 'hr':
                cls = ' '.join(child.get('class') or [])
                if 'hr-dashed' in cls:
                    blocks.append({'type': 'hr', 'style': 'dashed'})
                else:
                    blocks.append({'type': 'hr'})

            elif tag == 'br':
                # top-level <br> outside a paragraph — skip
                continue

            elif tag == 'img':
                url = _img_url(child, image_base_url)
                if url:
                    blocks.append({'type': 'image', 'url': url})

            elif tag in ('p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
                # Check for a single image inside the paragraph
                imgs = child.find_all('img')
                iframes = child.find_all('iframe')
                text_content = child.get_text()
                if iframes and not text_content.strip():
                    for iframe in iframes:
                        yt_block = _yt_block_from_src(str(iframe.get('src') or ''))
                        if yt_block:
                            blocks.append(yt_block)
                            continue
                        sc_block = _soundcloud_block_from_src(str(iframe.get('src') or ''))
                        if sc_block:
                            blocks.append(sc_block)
                    continue
                if imgs and not text_content.strip():
                    for img in imgs:
                        url = _img_url(img, image_base_url)
                        if url:
                            blocks.append({'type': 'image', 'url': url})
                    continue

                card = parse_marker(text_content)
                if card:
                    blocks.append({'type': 'link-card', **card})
                    continue

                align = _get_align(child)
                inlines = _collect_inlines(child)
                font_category = _font_category_from_descendants(child)
                _add_para(inlines, align, font_category)

            elif tag in ('div', 'section', 'article', 'main', 'header', 'footer'):
                cls = ' '.join(child.get('class') or [])
                # DC series navigation box — strip entirely (redundant with chapter list)
                if 'dc_series' in cls:
                    pass
                else:
                    # Recurse into generic containers
                    inner = _blocks_from(child)
                    blocks.extend(inner)

            elif tag == 'blockquote':
                cls = ' '.join(child.get('class') or [])
                category = classify_blockquote_class(cls)
                if category == 'bubble_left':
                    inlines = _merge_inlines(_collect_inlines(child))
                    if inlines and not _inlines_empty(inlines):
                        blocks.append({'type': 'bubble', 'dir': 'left', 'inlines': inlines})
                elif category == 'bubble_right':
                    inlines = _merge_inlines(_collect_inlines(child))
                    if inlines and not _inlines_empty(inlines):
                        blocks.append({'type': 'bubble', 'dir': 'right', 'inlines': inlines})
                elif category == 'callout' and child.find('p', recursive=False):
                    # SNS comment card: first <p> = author header, rest = body
                    paras = child.find_all('p', recursive=False)
                    header_inlines = _merge_inlines(_collect_inlines(paras[0]))
                    body_blocks = []
                    for para in paras[1:]:
                        inl = _merge_inlines(_collect_inlines(para))
                        if inl and not _inlines_empty(inl):
                            pb: dict = {'type': 'para', 'inlines': inl}
                            al = _get_align(para)
                            if al:
                                pb['align'] = al
                            body_blocks.append(pb)
                    if header_inlines or body_blocks:
                        blocks.append({'type': 'comment', 'header': header_inlines, 'blocks': body_blocks})
                elif category == 'callout':
                    # Postype editor CSS for blockquote-type3: border on all
                    # four sides + border-radius, no fill -- a callout box.
                    # (No <p> children here -- see the comment-card branch
                    # above for the <p> case, e.g. gallery/screenshot quotes
                    # pasted as raw <span>/<br> lines with no author line.)
                    inner = _blocks_from(child)
                    if inner:
                        blocks.append({'type': 'callout', 'blocks': inner})
                elif category == 'pullquote':
                    # Postype editor CSS for blockquote-type1/type4: border:0,
                    # centered or left-aligned decorative quote-mark glyph --
                    # a pull-quote, not a bordered box.
                    inner = _blocks_from(child)
                    if inner:
                        blocks.append({'type': 'pullquote', 'blocks': inner})
                else:
                    # blockquote-type2 (Postype's actual marker-left: border-
                    # left only) and any unclassed/other-site blockquote
                    # (Joara/DC/general web have no per-style classes at all)
                    # default to marker-left.
                    inner = _blocks_from(child)
                    if inner:
                        blocks.append({'type': 'box', 'blocks': inner})

            elif tag == 'details':
                summary = child.find('summary')
                title = summary.get_text().strip() if summary else ''
                # Remove summary from children before recursing
                if summary:
                    summary.extract()
                inner = _blocks_from(child)
                blocks.append({'type': 'spoiler', 'title': title, 'blocks': inner})

            elif tag == 'iframe':
                src = str(child.get('src') or '')
                yt_block = _yt_block_from_src(src)
                if yt_block:
                    blocks.append(yt_block)
                else:
                    sc_block = _soundcloud_block_from_src(src)
                    if sc_block:
                        blocks.append(sc_block)

            elif tag == 'figure':
                sc_block = _soundcloud_block_from_tag(child)
                if sc_block:
                    blocks.append(sc_block)
                else:
                    inner = _blocks_from(child)
                    blocks.extend(inner)

            elif tag in ('ul', 'ol'):
                inner = _blocks_from(child)
                blocks.extend(inner)

            elif tag == 'li':
                inlines = _collect_inlines(child)
                merged = _merge_inlines(inlines)
                if merged and not _inlines_empty(merged):
                    blocks.append({'type': 'para', 'inlines': merged})

            else:
                # Unknown inline-ish tag: treat content as a paragraph
                inlines = _collect_inlines(child)
                _add_para(inlines)

        return blocks

    # ── main ─────────────────────────────────────────────────────────────────

    soup = BeautifulSoup(replace_link_cards(html), 'html.parser')
    # Remove noise tags before walking
    for tag in soup.find_all(['script', 'style', 'noscript', 'svg']):
        tag.decompose()

    raw_blocks = split_br_paragraphs(_blocks_from(soup))

    # Collapse consecutive gap blocks and trim leading/trailing gaps
    final = []
    prev_gap = True  # suppress leading gaps
    for b in raw_blocks:
        if b.get('type') == 'gap':
            if not prev_gap:
                final.append(b)
            prev_gap = True
        else:
            prev_gap = False
            final.append(b)
    while final and final[-1].get('type') == 'gap':
        final.pop()

    return final
