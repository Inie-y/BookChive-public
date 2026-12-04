"""Text ↔ reader block structure.

text_to_blocks() parses stored body text (with ** markers, [align:], [박스],
etc.) into BodyBlock[] — a Python port of parseBodyBlocks() in
design/reader-utils.tsx, used for existing output/*.txt files that cannot be
re-crawled from HTML.

The reverse direction (BodyBlock[] → plain text, and the
body_blocks_look_incomplete() consistency guard built on it) lives here too
since both directions operate on the same generic BodyBlock schema — shared
by every site adapter that produces body_blocks via core.html_render.
"""
from __future__ import annotations

import re
from typing import Any

from core import thread_quote
from core.link_card import parse_marker, strip_markers
from core.postype_parsing import is_only_char_count_footer_text

# Matches all inline media markers in flat body text -- covers [삽화: ...],
# [움짤: ...], [갤러리: ... || ...], [영상: ...], [image: ...], [img: ...].
# Single source (core/book_metadata.py imports this instead of keeping its
# own copy) since body_blocks_look_incomplete() below and
# core/book_metadata.py's char-count stripping both need to agree on what
# counts as a media marker -- two independently-maintained copies of this
# pattern is exactly the kind of drift this codebase has been bitten by
# before.
MEDIA_MARK_RE = re.compile(
    r'\[(?:image|img|gif|gallery|video|삽화|움짤|갤러리|영상):\s*[^\]]+\]',
    re.IGNORECASE,
)


def parse_inline(text: str) -> list:
    """Parse ***bold italic*** / **bold** / *italic* markers in text → list of Inline nodes.

    Returns a flat list of str and {text, b?, i?} dicts.
    Plain text segments are returned as str, never as {text: str} with no marks.
    """
    # Longest marker first (a shorter one would leave literal asterisks behind), non-greedy, no newlines inside
    _RE = re.compile(r'\*\*\*([^*\n]+?)\*\*\*|\*\*([^*\n]+?)\*\*|\*([^*\n]+?)\*')
    result: list[str | dict[str, object]] = []
    last = 0
    for m in _RE.finditer(text):
        if m.start() > last:
            result.append(text[last:m.start()])
        if m.group(1) is not None:     # ***bold italic***
            result.append({'text': m.group(1), 'b': True, 'i': True})
        elif m.group(2) is not None:   # **bold**
            result.append({'text': m.group(2), 'b': True})
        else:                          # *italic*
            result.append({'text': m.group(3), 'i': True})
        last = m.end()
    if last < len(text):
        result.append(text[last:])
    # Filter empty strings
    return [n for n in result if n != '']


# Compiled once at module load instead of on every text_to_blocks() call
# (including every recursive call for a nested [박스]/[콜아웃]/[인용구]/[더보기]
# block) -- these were previously recompiled per call for no reason.
_STAR_GAP_RE = re.compile(r'^\*{1,3}$|^\*\s\*(\s\*)?$')
_YT_RE = re.compile(
    r'(?:youtu\.be/|(?:www\.)?(?:music\.)?youtube(?:-nocookie)?\.com/(?:watch\?[^ \t\n]*?v=|embed/|shorts/))([A-Za-z0-9_-]{11})',
    re.IGNORECASE,
)
_SC_RE = re.compile(r'https?://(?:on\.)?soundcloud\.com/[^\s<>"\']+', re.IGNORECASE)


def _yt_id(url: str) -> str | None:
    m = _YT_RE.search(url)
    return m.group(1) if m else None


def _soundcloud_url(url: str) -> str:
    m = _SC_RE.search(url)
    return m.group(0).rstrip('.,);]') if m else ''


def _read_delimited_lines(lines: list[str], i: int, close_marker: str) -> tuple[list[str], int]:
    """Shared by the [박스]/[콜아웃]/[인용구]/[더보기] matchers below: read lines
    from just after the opening marker up to (and past) close_marker."""
    inner: list[str] = []
    i += 1
    n = len(lines)
    while i < n and lines[i].strip() != close_marker:
        inner.append(lines[i])
        i += 1
    i += 1
    return inner, i


# Each remaining branch of text_to_blocks' original if/elif chain as a
# standalone matcher, tried in order until one claims the line: None = "not
# my marker, try the next one"; (None, next_i) = "recognized the marker but
# it produced no visible block" (e.g. an empty [갤러리:] with zero resolvable
# urls -- matches the original behavior of silently consuming the line, not
# the same as "no match"). Mirrors design/reader-utils.tsx::parseBodyBlocks'
# matcher-chain refactor (same marker syntax, same shape of complexity).
_BlockDict = dict[str, Any]
_BlockMatch = tuple[_BlockDict | None, int] | None


def _match_gallery(trimmed: str, lines: list[str], i: int) -> _BlockMatch:
    m = re.match(r'^\[(?:gallery|갤러리):', trimmed)
    if not (m and trimmed.endswith(']')):
        return None
    inner = trimmed[m.end():].rstrip(']').strip()
    urls = [u.strip() for u in inner.split('||') if u.strip()]
    return ({'type': 'gallery', 'urls': urls} if urls else None), i + 1


def _match_image(trimmed: str, lines: list[str], i: int) -> _BlockMatch:
    if not re.match(r'^\[(?:image|삽화):', trimmed):
        return None
    m_ext = re.match(r'^\[(?:image|삽화):\s*(https?://[^\]\s]+)', trimmed)
    m_loc = not m_ext and re.match(r'^\[(?:image|삽화):\s*(.+)\]$', trimmed)
    raw = m_ext.group(1).strip() if m_ext else (m_loc.group(1).strip() if m_loc else None)
    return ({'type': 'image', 'url': raw} if raw else None), i + 1


def _match_link_card(trimmed: str, lines: list[str], i: int) -> _BlockMatch:
    card = parse_marker(trimmed)
    return ({'type': 'link-card', **card}, i + 1) if card else None


def _match_quote_tweet(trimmed: str, lines: list[str], i: int) -> _BlockMatch:
    quote = thread_quote.parse(trimmed)
    return ({'type': 'quote-tweet', **quote}, i + 1) if quote else None


def _match_video(trimmed: str, lines: list[str], i: int) -> _BlockMatch:
    if not re.match(r'^\[(?:gif|움짤):', trimmed):
        return None
    gif_m = re.match(r'^\[(?:gif|움짤):\s*(.+)\]$', trimmed)
    inner_s = gif_m.group(1).strip() if gif_m else ''
    pi = inner_s.find('|')
    poster = inner_s[:pi].strip() if pi >= 0 else ''
    src = inner_s[pi + 1:].strip() if pi >= 0 else inner_s
    return ({'type': 'video', 'src': src, 'poster': poster} if src else None), i + 1


def _match_bubble(trimmed: str, lines: list[str], i: int) -> _BlockMatch:
    if not re.match(r'^\[(?:bubble|말풍선):', trimmed):
        return None
    m_b = re.match(r'^\[(?:bubble|말풍선):(left|right)\](.*)', trimmed)
    block: _BlockDict | None = None
    if m_b:
        block = {'type': 'bubble', 'dir': m_b.group(1), 'inlines': parse_inline(m_b.group(2) or '')}
    return block, i + 1


_DELIMITED_MARKERS = (
    ('[box]', '[/box]', 'box'), ('[callout]', '[/callout]', 'callout'), ('[quote]', '[/quote]', 'pullquote'),
    ('[박스]', '[/박스]', 'box'), ('[콜아웃]', '[/콜아웃]', 'callout'), ('[인용구]', '[/인용구]', 'pullquote'),    # older text
)


def _match_delimited(trimmed: str, lines: list[str], i: int) -> _BlockMatch:
    for open_marker, close_marker, btype in _DELIMITED_MARKERS:
        if trimmed != open_marker:
            continue
        inner_lines, next_i = _read_delimited_lines(lines, i, close_marker)
        inner_blocks = text_to_blocks('\n'.join(inner_lines))
        return {'type': btype, 'blocks': inner_blocks}, next_i
    return None


def _match_spoiler(trimmed: str, lines: list[str], i: int) -> _BlockMatch:
    m_t = re.match(r'^\[(more|더보기):\s*(.+)\]$', trimmed)
    if not m_t:
        return None
    inner_lines, next_i = _read_delimited_lines(lines, i, f'[/{m_t.group(1)}]')
    inner_blocks = text_to_blocks('\n'.join(inner_lines))
    return {'type': 'spoiler', 'title': m_t.group(2), 'blocks': inner_blocks}, next_i


def _match_nieun_line(trimmed: str, lines: list[str], i: int) -> _BlockMatch:
    """A ㄴ-prefixed line used to be grouped with its neighbours into a
    separate {'type': 'replies'} block; that grouping is gone (devlogs/
    TODO.md [Cleaning] -- its rendered DOM was identical to plain para
    blocks once the distinct styling was dropped). The 'ㄴ' marker itself is
    still crawl noise, not real content, so it's still stripped here -- each
    such line becomes an ordinary para block with the marker (and its
    leading indent) removed, exactly like the old replies-item text."""
    m = re.match(r'^[ \t]*ㄴ[ \t]?(.*)', lines[i])
    if not m:
        return None
    return {'type': 'para', 'inlines': parse_inline(m.group(1).rstrip())}, i + 1


def _match_url_line(trimmed: str, lines: list[str], i: int) -> _BlockMatch:
    if not re.match(r'^https?://', trimmed, re.IGNORECASE):
        return None
    yt = _yt_id(trimmed)
    block: _BlockDict
    if yt:
        block = {'type': 'yt', 'videoId': yt, 'url': trimmed}
    else:
        sc = _soundcloud_url(trimmed)
        block = {'type': 'soundcloud', 'url': sc} if sc else {'type': 'para', 'inlines': [trimmed]}
    return block, i + 1


# ㄴ-prefixed "reply" lines are no longer grouped into their own 'replies'
# type -- since its styling was dropped, its DOM was identical to plain
# 'para' blocks (Python port of design/reader-utils.tsx's matching change).
# Old stored data can still carry {'type': 'replies'}; the renderer keeps
# supporting that shape (BodyText.tsx::renderRepliesBlock, reader-thread.tsx's
# 'replies' branch). devlogs/TODO.md [Cleaning].
_BLOCK_MATCHERS = (
    _match_gallery, _match_image, _match_link_card, _match_quote_tweet, _match_video, _match_bubble,
    _match_delimited, _match_spoiler, _match_nieun_line, _match_url_line,
)


def _match_para_fallback(trimmed: str, lines: list[str], i: int) -> tuple[_BlockDict | None, int]:
    """Runs only when nothing above matched -- always claims the line.
    (?:...)+ in the align-prefix regex absorbs repeated markers left behind
    when several consecutive empty aligned <p> tags (a common Postype editor
    line-spacing pattern) merge onto one content line upstream in
    html_render.py -- group(1) captures only the last repeat, but they're
    always identical since they come from the same source paragraph."""
    m_align = re.match(r'^(?:\[align:(center|right|justify)\])+', lines[i])
    align = m_align.group(1) if m_align else ''
    line_text = lines[i][len(m_align.group(0)):] if m_align else lines[i]
    stripped_line_text = line_text.strip()
    if _STAR_GAP_RE.match(stripped_line_text):
        return {'type': 'gap'}, i + 1
    # A bare youtube/soundcloud URL preceded by an [align:...] marker (e.g.
    # "[align:center]https://youtube.com/watch?v=...") still reaches this
    # branch since the top-level URL matcher only matches when the *whole*
    # trimmed line starts with http(s) -- check again here now that the
    # align prefix has been stripped.
    if re.match(r'^https?://', stripped_line_text, re.IGNORECASE):
        yt = _yt_id(stripped_line_text)
        if yt:
            return {'type': 'yt', 'videoId': yt, 'url': stripped_line_text}, i + 1
        sc = _soundcloud_url(stripped_line_text)
        if sc:
            return {'type': 'soundcloud', 'url': sc}, i + 1
    inlines = parse_inline(line_text)
    block: _BlockDict | None = None
    if inlines:
        block = {'type': 'para', 'inlines': inlines}
        if align:
            block['align'] = align
    return block, i + 1


def _try_matchers(trimmed: str, lines: list[str], i: int) -> tuple[_BlockDict | None, int]:
    """Try each block matcher in order, first match wins; falls back to
    _match_para_fallback (which always claims the line) if none matched."""
    for matcher in _BLOCK_MATCHERS:
        match = matcher(trimmed, lines, i)
        if match:
            return match
    return _match_para_fallback(trimmed, lines, i)


def text_to_blocks(text: str) -> list:
    """Convert stored body text (with ** markers, [align:], [박스], etc.) to BodyBlock[].

    Python port of the JS parseBodyBlocks() in design/reader-utils.tsx.
    Outputs the new block schema with inline objects instead of raw ** text.
    Used for existing raw/*.txt files that cannot be re-crawled from HTML.
    """
    if not text:
        return []

    lines = text.split('\n')
    blocks: list[dict[str, Any]] = []
    i = 0
    n = len(lines)

    while i < n:
        trimmed = lines[i].strip()

        if trimmed == '':
            blocks.append({'type': 'gap'})
            i += 1
            continue

        if trimmed == '---' or re.match(r'^─{3,}$', trimmed):
            blocks.append({'type': 'hr'})
            i += 1
            continue

        if _STAR_GAP_RE.match(trimmed) and not lines[i].startswith('[align:'):
            blocks.append({'type': 'gap'})
            i += 1
            continue

        block, i = _try_matchers(trimmed, lines, i)
        if block:
            blocks.append(block)

    # Trim leading/trailing gaps
    while blocks and blocks[0].get('type') == 'gap':
        blocks.pop(0)
    while blocks and blocks[-1].get('type') == 'gap':
        blocks.pop()

    return blocks


# Matches a literal [align:...] marker string wherever it appears inside
# inline text -- this string is never legitimate visible content (it's an
# internal marker text_to_blocks() strips from the FRONT of a line before
# building inlines), so any occurrence found INSIDE an already-built inlines
# list is always leaked artifact text, safe to remove unconditionally.
_LEAKED_ALIGN_MARKER_RE = re.compile(r'\[align:(?:center|right|justify)\]')


def _inline_text(inlines: list) -> str:
    parts = []
    for node in (inlines or []):
        if isinstance(node, str):
            parts.append(node)
        elif isinstance(node, dict):
            parts.append(str(node.get('text') or ''))
    return ''.join(parts)


def _block_plain_text(block: object) -> str:
    if not isinstance(block, dict):
        return ''
    btype = block.get('type', '')
    if btype == 'para':
        return _inline_text(block.get('inlines') or [])
    if btype in ('bubble', 'box', 'spoiler', 'callout', 'pullquote'):
        sub = block.get('blocks') or block.get('inlines') or []
        if btype in ('bubble',):
            return _inline_text(sub)
        return ' '.join(_block_plain_text(b) for b in sub)
    return ''


def strip_char_count_footer_blocks(blocks: list) -> tuple[list, bool]:
    """Drop any `para` block whose ENTIRE text is Postype's char-count
    footer widget ("텍스트/Text ... N ... 자 공백 제외") -- confirmed
    against real data to always occupy its own dedicated block, never mixed
    with real story content in the same block. A block that DOES mix the
    marker with other text is left untouched rather than guessing at
    partial-inline surgery no real example has required.

    Same shape of bug as a leaked "[align:...]" marker (a
    marker baked into a pre-computed body_blocks JSON blob that bypasses
    every text-level fix, including core.output_render's render-time
    strip_char_count_footer() call, which only ever sees the flat plain-text
    body, not this separate structured field) -- see that function's
    docstring for the precedent this follows.

    Uses is_only_char_count_footer_text() (core.postype_parsing), not the
    stricter strip_char_count_footer()/_CHAR_COUNT_FOOTER_RE pair: those are
    tuned for the flat body's literal ** markdown, but body_blocks' own bold
    representation has been observed in 2 different real shapes (bolding
    "텍스트" itself, or bolding just the character count) -- see that
    function's own docstring.

    Returns (new_blocks, changed) -- changed is False when nothing needed
    dropping, so callers can skip writing files that didn't actually change.
    """
    changed = False

    def _is_footer_only(b: Any) -> bool:
        nonlocal changed
        if not isinstance(b, dict) or b.get('type') != 'para':
            return False
        text = _inline_text(b.get('inlines') or [])
        if not is_only_char_count_footer_text(text):
            return False
        changed = True
        return True

    def _clean(b: Any) -> Any:
        if not isinstance(b, dict):
            return b
        if isinstance(b.get('blocks'), list):
            new_b = dict(b)
            new_b['blocks'] = _filter_list(b['blocks'])
            return new_b
        return b

    def _filter_list(items: list) -> list:
        return [_clean(b) for b in items if not _is_footer_only(b)]

    new_blocks = _filter_list(blocks or [])
    return new_blocks, changed


# Below this ratio (blocks' total plain text vs. the known-good flat body
# length), body_blocks are treated as a parse failure rather than real
# content — e.g. a post where the HTML-derived blocks captured only a
# YouTube/SoundCloud embed and dropped every paragraph around it, while the
# separately-extracted flat body text has the full chapter. Only applied
# above a minimum body length so short posts (where a small block/body ratio
# is normal, not a sign of loss) are never flagged.
_BODY_BLOCKS_MIN_RATIO = 0.3
_BODY_BLOCKS_MIN_BODY_LEN = 300


_MEDIA_BLOCK_TYPES = frozenset({'image', 'gallery', 'video'})


def body_blocks_look_incomplete(blocks: list, body: str) -> bool:
    """Detect body_blocks that dropped real content from the chapter.

    Shared by every site adapter that independently extracts a flat `body`
    string and a structured `body_blocks` list from the same source HTML
    (Postype, DC — see core/postype.py:chunk_from_postype_link and
    core/dc.py:fetch_dc_link) as well as the browser-extension DOM-capture
    path (scripts/native_host.py), so the same consistency check and
    threshold apply everywhere body_blocks can silently lose content instead
    of being duplicated per call site.

    Two independent checks, either one is enough to flag:

    1. Text ratio — blocks' total plain text vs. the known-good flat body
       length. See raw/postype_1000002_bbbbbbbb.txt for the case this
       guards against: body_blocks held a single {"type": "yt", ...} block
       while the flat body field had the full ~38k-character story — the
       HTML-derived blocks are unreliable for this chapter even though the
       flat-text extraction worked. Only applied above a minimum body
       length so short posts (where a small block/body ratio is normal,
       not a sign of loss) are never flagged on this check alone.

    2. Dropped media — the flat body has at least one media marker
       ([삽화:]/[움짤:]/[갤러리:]/etc.) but body_blocks has no matching
       image/gallery/video block at all. See raw/postype_10000003_cccccccc.txt
       ("가명열하나" report): body_blocks held 238 correctly-extracted paragraph
       blocks (passes check 1 fine, prose is intact) but every one of 48
       [삽화: url] markers was silently dropped -- media blocks never
       contribute to _block_plain_text() either way, so check 1 is
       structurally blind to this failure mode. Applied regardless of body
       length: a dropped image is just as real a bug in a short post.

    3. Leaked marker text — a block's inline text literally contains a
       "[align:...]" marker string, which is never legitimate visible
       content. This is the
       opposite failure direction from checks 1-2 (over-inclusion /
       contamination, not under-inclusion / loss) -- neither existing check
       can catch it since the contaminated blocks have plenty of text and
       no dropped media. Found on 14 real library entries whose
       pre-computed body_blocks JSON (trusted as-is by
       core/book_metadata.py::build_book_metadata() because this function
       said "complete") had literal "[align:center]" text baked into
       `inlines`. See devlogs/TODO.md [Cleaning]; those 14 were repaired by hand
       before this check existed.
    """
    body_str = strip_markers(body)          # a card's line is long and holds none of the writing
    body_len = len(body_str)
    if body_len >= _BODY_BLOCKS_MIN_BODY_LEN:
        blocks_len = sum(len(_block_plain_text(b)) for b in (blocks or []))
        if blocks_len < body_len * _BODY_BLOCKS_MIN_RATIO:
            return True

    if MEDIA_MARK_RE.search(body_str) and not any(
        isinstance(b, dict) and b.get('type') in _MEDIA_BLOCK_TYPES
        for b in (blocks or [])
    ):
        return True

    if any(_LEAKED_ALIGN_MARKER_RE.search(_block_plain_text(b)) for b in (blocks or [])):
        return True

    return False
