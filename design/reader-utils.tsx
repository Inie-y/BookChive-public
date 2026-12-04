import React from "react"

// ── Parser utilities — shared by article and thread readers ──────────────────
// Build order: loaded before reader-article.jsx and reader-thread.jsx.

function clamp(v: number, lo: number, hi: number): number { return Math.max(lo, Math.min(hi, v)); }

// ── Paragraph classification for format-based spacing (devlogs/TODO.md
// [Feature] reader typography) ───────────────────────────────────────────
// `para` blocks (BodyBlock in types.ts) carry no dialogue/narrative field --
// unlike box/callout/pullquote/comment, which are already distinguishable
// by their own block type, a plain paragraph's "format" has to be read off
// its own text at render time. Computed from text alone (not a stored
// field) so every existing library book gets this with no reprocessing.

export function inlinesToPlainText(inlines: any[]): string {
  return (inlines || []).map((i: any) => {
    if (typeof i === 'string') return i;
    if (i && typeof i === 'object') return i.text || '';
    return '';
  }).join('');
}

const _DIALOGUE_QUOTE_PAIRS: [string, string][] = [
  ['"', '"'], ["'", "'"],
  ['“', '”'], ['‘', '’'], // “ ” ‘ ’
  ['「', '」'], ['『', '』'], // 「 」 『 』
];

// True only when the whole trimmed paragraph is wrapped start-to-end in a
// matching quote pair -- a quote embedded mid-sentence ("그는 "안녕"이라고
// 말했다") is still narrative prose, not a dialogue line on its own.
export function isDialogueParagraph(text: string): boolean {
  const t = (text || '').trim();
  if (t.length < 2) return false;
  const first = t[0];
  const last = t[t.length - 1];
  return _DIALOGUE_QUOTE_PAIRS.some(([open, close]) => first === open && last === close);
}

// True when more than `threshold` of the paragraph's characters are ASCII
// letters -- used to exempt genuinely English-language paragraphs (a
// captured English tweet/quote, not a Korean sentence that happens to
// mention a URL) from CJK character-based line-breaking, so the whole
// paragraph doesn't fracture mid-word. Deliberately high (0.75): a Korean
// sentence with one embedded URL/brand name easily clears a low threshold
// (URLs are long) without actually being "an English paragraph" -- that
// case is handled at the link level instead (.reader-link in reader.css),
// not here, because applying keep-all to the WHOLE paragraph for one link
// re-creates the exact keep-all+justify wide-gap problem this feature
// exists to fix for the surrounding Korean text. Confirmed visually via a
// Playwright screenshot before landing this threshold -- see the 2026-08-21
// session log for the before/after.
export function isEnglishHeavyParagraph(text: string, threshold = 0.75): boolean {
  const t = (text || '').trim();
  if (!t) return false;
  const englishChars = t.match(/[a-zA-Z]/g)?.length ?? 0;
  return englishChars / t.length > threshold;
}

// Extract YouTube video ID from common URL formats
function _ytId(url: string): string | null {
  const m = url.match(/(?:youtu\.be\/|(?:www\.)?(?:music\.)?youtube(?:-nocookie)?\.com\/(?:watch\?.*?v=|shorts\/|embed\/))([A-Za-z0-9_-]{11})/i);
  return m ? m[1] : null;
}

function _soundcloudUrl(url: string): string {
  const m = url.match(/^https?:\/\/(?:on\.)?soundcloud\.com\/[^\s<>"']+/i);
  return m ? m[0].replace(/[.,!?;:)\]>'"]+$/, '') : '';
}

// Strip trailing punctuation that's unlikely to be part of the URL
function _cleanUrl(raw: string): string {
  return raw.replace(/[.,!?;:)\]>'"。」』】）”’]+$/, '');
}

const _URL_RE = /https?:\/\/\S+/g;

export type ParsedBodyBlock =
  | { type: 'gap' }
  | { type: 'hr'; date?: string; tweetId?: string }
  | { type: 'gallery'; urls: string[] }
  | { type: 'image'; url: string }
  | { type: 'video'; src: string; poster?: string }
  | { type: 'bubble'; dir: string; text: string }
  | { type: 'box'; text: string }
  | { type: 'callout'; text: string }
  | { type: 'pullquote'; text: string }
  | { type: 'spoiler'; title: string; text: string }
  | { type: 'yt-card'; videoId: string; url: string }
  | { type: 'soundcloud-card'; url: string }
  | LinkCardBlock
  | QuoteTweetBlock
  | { type: 'para'; text: string; align?: string };

// Shared by the [박스]/[콜아웃]/[인용구]/[더보기] branches below: read lines
// from just after the opening marker up to (and past) `closeMarker`. Was 4
// copies of this same accumulate-until-closer loop inline in
// parseBodyBlocks, each contributing to that function's complexity.
function _readDelimitedBlock(lines: string[], i: number, closeMarker: string): { text: string; nextI: number } {
  const inner: string[] = []
  i++
  while (i < lines.length && lines[i].trim() !== closeMarker) { inner.push(lines[i]); i++ }
  i++
  return { text: inner.join('\n'), nextI: i }
}

// Walks back past 'gap' (blank line) blocks to find the hr block a
// [tweet_id:]/[tweet_date:] marker attaches to. Was duplicated inline once
// per marker; pulled out so both call sites share one implementation.
function _findPrecedingHr(blocks: ParsedBodyBlock[]): { type: 'hr'; date?: string; tweetId?: string } | null {
  let j = blocks.length - 1
  while (j >= 0 && blocks[j].type === 'gap') j--
  return j >= 0 && blocks[j].type === 'hr' ? (blocks[j] as { type: 'hr'; date?: string; tweetId?: string }) : null
}

// Each remaining branch of parseBodyBlocks' original if/else-if chain
// (complexity 63) as a standalone matcher, tried in order until one claims
// the line: null = "not my marker, try the next one"; a non-null result
// with block=null = "recognized the marker but it produced no visible block"
// (e.g. an empty [갤러리:] with zero resolvable urls -- matches the original
// behavior of silently consuming the line, not the same as "no match").
// [tweet_id:]/[tweet_date:] are handled inline in parseBodyBlocks instead of
// here -- they patch the preceding hr block in place, a side effect that
// doesn't fit this pure (line in, block out) shape (see devlogs/DEVLOG-2026-08.md
// [Cleaning] parseBodyBlocks). Every matcher shares the same positional
// signature (unused params keep their slot, just `_`-prefixed) so they can
// sit in one fixed-order array without risking a mismatched argument.
type BlockMatch = { block: ParsedBodyBlock | null; nextI: number } | null
type BlockMatcher = (
  trimmed: string,
  lines: string[],
  i: number,
  resolveImg: (raw: string) => string,
  resolveMedia: (raw: string) => string,
) => BlockMatch

function _matchGallery(trimmed: string, _lines: string[], i: number, resolveImg: (raw: string) => string): BlockMatch {
  if (!/^\[(?:gallery|갤러리):\s/.test(trimmed)) return null
  const inner = trimmed.match(/^\[(?:gallery|갤러리):\s*(.+)\]$/)?.[1]?.trim() || ''
  const urls = inner.split('||').map((u: string) => resolveImg(u.trim())).filter(Boolean)
  return { block: urls.length > 0 ? { type: 'gallery', urls } : null, nextI: i + 1 }
}

function _matchImage(trimmed: string, lines: string[], i: number, resolveImg: (raw: string) => string): BlockMatch {
  if (!/^\[(?:image|삽화):\s/.test(trimmed)) return null
  const extM = trimmed.match(/^\[(?:image|삽화):\s*(https?:\/\/[^\]\s]+)/)
  const locM = !extM && trimmed.match(/^\[(?:image|삽화):\s*(.+)\]$/)
  const raw = extM ? extM[1].trim() : locM ? locM[1].trim() : null
  const block: ParsedBodyBlock = raw ? { type: 'image', url: resolveImg(raw) } : { type: 'para', text: lines[i] }
  return { block, nextI: i + 1 }
}

// [링크카드: {json}] -- a post linked inside a post (server/core/link_card.py writes it).
export interface LinkCardBlock {
  type: 'link-card'; url: string; title: string
  subtitle?: string; author?: string; description?: string; image?: string
}

// [quote-tweet: {json}] -- the post a tweet quotes (server/core/thread_quote.py writes it).
export interface QuoteTweetBlock {
  type: 'quote-tweet'; url: string; name?: string; handle?: string; date?: string; text?: string; images: string[]; quotes?: string
}

function _matchQuoteTweet(trimmed: string, _lines: string[], i: number, resolveImg: (raw: string) => string): BlockMatch {
  const json = trimmed.match(/^\[quote-tweet: (\{.*\})\]$/)?.[1]
  if (!json) return null
  try {
    const quote = JSON.parse(json)
    if (!/^https:\/\//.test(quote?.url)) return null
    const images = String(quote.images || '').split('||').filter(Boolean).map(resolveImg)
    return { block: { ...quote, images, type: 'quote-tweet' }, nextI: i + 1 }
  } catch { return null /* a broken marker stays visible as text */ }
}

function _matchLinkCard(trimmed: string, _lines: string[], i: number): BlockMatch {
  const json = trimmed.match(/^\[(?:link-card|링크카드): (\{.*\})\]$/)?.[1]
  if (!json) return null
  try {
    const card = JSON.parse(json)
    if (/^https?:\/\//.test(card?.url) && typeof card.title === 'string') return { block: { ...card, type: 'link-card' }, nextI: i + 1 }
  } catch { /* a broken marker stays visible as text */ }
  return null
}

// [움짤: poster|src] and [gif: poster|src] (Twitter GIF imports) share the
// exact same poster|src shape -- only the marker keyword differs.
function _matchInlineVideo(trimmed: string, _lines: string[], i: number, _resolveImg: (raw: string) => string, resolveMedia: (raw: string) => string): BlockMatch {
  if (!/^\[(?:gif|움짤):\s/.test(trimmed)) return null
  const inner = trimmed.match(/^\[(?:gif|움짤):\s*(.+)\]$/)?.[1]?.trim() || ''
  const pi = inner.indexOf('|')
  const rawPoster = pi >= 0 ? inner.slice(0, pi).trim() : ''
  const rawSrc = pi >= 0 ? inner.slice(pi + 1).trim() : inner
  const src = resolveMedia(rawSrc), poster = resolveMedia(rawPoster)
  return { block: src ? { type: 'video', src, poster } : null, nextI: i + 1 }
}

function _matchBubble(trimmed: string, _lines: string[], i: number): BlockMatch {
  const bm = trimmed.match(/^\[(?:bubble|말풍선):(left|right)\](.*)/)
  return bm ? { block: { type: 'bubble', dir: bm[1], text: bm[2] || '' }, nextI: i + 1 } : null
}

const _DELIMITED_MARKERS: { open: string; close: string; type: 'box' | 'callout' | 'pullquote' }[] = [
  { open: '[box]', close: '[/box]', type: 'box' },
  { open: '[callout]', close: '[/callout]', type: 'callout' },
  { open: '[quote]', close: '[/quote]', type: 'pullquote' },
  { open: '[박스]', close: '[/박스]', type: 'box' },   // text saved before the markers were English
  { open: '[콜아웃]', close: '[/콜아웃]', type: 'callout' },
  { open: '[인용구]', close: '[/인용구]', type: 'pullquote' },
]

function _matchDelimited(trimmed: string, lines: string[], i: number): BlockMatch {
  const marker = _DELIMITED_MARKERS.find(m => trimmed === m.open)
  if (!marker) return null
  const r = _readDelimitedBlock(lines, i, marker.close)
  return { block: { type: marker.type, text: r.text }, nextI: r.nextI }
}

function _matchSpoiler(trimmed: string, lines: string[], i: number): BlockMatch {
  const m = trimmed.match(/^\[(more|더보기):\s*(.+)\]$/)
  if (!m) return null
  const r = _readDelimitedBlock(lines, i, `[/${m[1]}]`)
  return { block: { type: 'spoiler', title: m[2], text: r.text }, nextI: r.nextI }
}

// A ㄴ-prefixed line used to be grouped with its neighbours into a separate
// `{ type: 'replies' }` block; that grouping is gone (devlogs/TODO.md
// [Cleaning] -- its rendered DOM was identical to plain para blocks once the
// distinct styling was dropped). The 'ㄴ' marker itself is still crawl
// noise, not real content, so it's still stripped here -- each such line
// becomes an ordinary para block with the marker (and its leading indent)
// removed, exactly like the old replies-item text.
function _matchNieunLine(_trimmed: string, lines: string[], i: number): BlockMatch {
  const m = lines[i].match(/^[ \t]*ㄴ[ \t]?(.*)/)
  if (!m) return null
  return { block: { type: 'para', text: m[1].trimEnd() }, nextI: i + 1 }
}

function _matchUrlLine(trimmed: string, lines: string[], i: number): BlockMatch {
  if (!/^https?:\/\//i.test(trimmed)) return null
  const ytId = _ytId(trimmed)
  if (ytId) return { block: { type: 'yt-card', videoId: ytId, url: trimmed }, nextI: i + 1 }
  const scUrl = _soundcloudUrl(trimmed)
  if (scUrl) return { block: { type: 'soundcloud-card', url: scUrl }, nextI: i + 1 }
  return { block: { type: 'para', text: lines[i] }, nextI: i + 1 }
}

// Runs only when nothing above matched -- always claims the line. Scene-break
// markers (*, **, ***, * * *) become a gap (raw ** left in text would
// otherwise render literally, see _renderMarkdown); everything else is a
// plain paragraph with optional [align:...] handling.
function _matchParaOrSceneBreak(trimmed: string, lines: string[], i: number): { block: ParsedBodyBlock; nextI: number } {
  if (!lines[i].match(/^\[align:/) && /^\*{1,3}$|^\*\s\*(\s\*)?$/.test(trimmed)) {
    return { block: { type: 'gap' }, nextI: i + 1 }
  }
  const alignM = lines[i].match(/^\[align:(center|right|justify)\]/)
  const align = alignM ? alignM[1] : ''
  const text = align ? lines[i].slice(alignM![0].length) : lines[i]
  if (/^\*{1,3}$|^\*\s\*(\s\*)?$/.test(text.trim())) {
    return { block: { type: 'gap' }, nextI: i + 1 }
  }
  return { block: { type: 'para', text, align }, nextI: i + 1 }
}

const _BLOCK_MATCHERS: BlockMatcher[] = [
  _matchGallery,
  _matchImage,
  _matchLinkCard,
  _matchQuoteTweet,
  _matchInlineVideo,
  _matchBubble,
  _matchDelimited,
  _matchSpoiler,
  _matchNieunLine,
  _matchUrlLine,
]

// ── Single body parser ─────────────────────────────────────────────────────────
// Block types: gap | hr | image | video | gallery | yt-card | box | spoiler | para
// (ㄴ-prefixed "reply" lines are no longer grouped into their own 'replies'
// type -- since its styling was dropped, its DOM was identical to plain
// `para` blocks. Old stored data can still carry {type:'replies'}; the
// renderer keeps supporting that shape -- see BodyText.tsx::renderRepliesBlock
// and reader-thread.tsx's 'replies' branch. devlogs/TODO.md [Cleaning].)
function parseBodyBlocks(text: string, bookId = "", imageBase = ""): ParsedBodyBlock[] {
  const lines = (text || '').split('\n');
  const blocks: ParsedBodyBlock[] = [];
  let i = 0;

  const _resolveImg = (raw: string) => resolveImageUrl(raw, bookId, imageBase)
  // a video or its poster: external addresses are used as they are (the reader proxies only pictures)
  const _resolveMedia = (raw: string) => /^https?:\/\//.test(raw) ? raw : resolveImageUrl(raw, bookId, imageBase)

  while (i < lines.length) {
    const trimmed = lines[i].trim();

    if (trimmed === '') { blocks.push({ type: 'gap' }); i++; continue; }
    if (trimmed === '---' || /^─{3,}$/.test(trimmed)) { blocks.push({ type: 'hr' }); i++; continue; }

    // Per-tweet markers inserted by mobile_reader._merge_thread_group_to_chapter()
    // right after the divider preceding that tweet -- attach to the preceding
    // hr block (skipping back past 'gap' blocks via _findPrecedingHr) instead
    // of rendering as visible body text. tweetId is the eventual replacement
    // key for bookmarks/highlights/notes, currently keyed by tweetIdx (a
    // positional index that shifts on tweet delete) -- see DEVLOG [UX]
    // tweetIdx-is-positional-not-stable; not yet consumed by any caller.
    const tweetIdM = trimmed.match(/^\[tweet_id:\s*(.+)\]$/);
    if (tweetIdM) {
      const hr = _findPrecedingHr(blocks);
      if (hr) hr.tweetId = tweetIdM[1].trim();
      i++; continue;
    }
    const tweetDateM = trimmed.match(/^\[tweet_date:\s*(.+)\]$/);
    if (tweetDateM) {
      const hr = _findPrecedingHr(blocks);
      if (hr) hr.date = tweetDateM[1].trim();
      i++; continue;
    }

    const match: { block: ParsedBodyBlock | null; nextI: number } =
      _BLOCK_MATCHERS.reduce<BlockMatch>((found, matcher) => found ?? matcher(trimmed, lines, i, _resolveImg, _resolveMedia), null)
      ?? _matchParaOrSceneBreak(trimmed, lines, i);

    if (match.block) blocks.push(match.block);
    i = match.nextI;
  }
  return blocks;
}

// **bold** / *italic* only — used as a sub-pass inside renderInline.
// Requires a genuine closing delimiter on the same line -- raw crawled text
// often uses a bare "*"/"**"/"***" as a censorship marker (masking names,
// resident numbers, explicit words) or a footnote bullet, with no closing
// delimiter anywhere on the line. The regex used to fall back to "swallow to
// end of line" when no closer was found, wrongly bolding/italicizing an
// entire unrelated sentence (see DEVLOG [Bug]). A survey of the actual raw/
// corpus confirmed every "unclosed" occurrence in the wild was censorship/
// footnote-style, never intentional forgotten-close markdown, and every
// genuine bold/italic use already appears as a fully closed pair -- so
// dropping the fallback (matching ChapterEditorPanel.tsx's mdToHtml
// closed-pair-only pattern) fixes the bug without losing real emphasis rendering.
function _renderMarkdown(text: string, startKey: number): React.ReactNode[] {
  const re = /(\*\*([^*\n]+?)\*\*|\*([^*\n]+?)\*)/g;
  const parts: React.ReactNode[] = [];
  let last = 0, m: RegExpExecArray | null, k = startKey;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    if (m[0].startsWith('**')) parts.push(React.createElement('strong', { key: k++ }, m[2]));
    else                       parts.push(React.createElement('em',     { key: k++ }, m[3]));
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

// [words](https://address): a link with its own words (an X Article's links), cut out before the plain-URL pass below.
const _MD_LINK_RE = /\[([^\]\n]+)\]\((https?:\/\/[^)\s]+)\)/g;

// **bold** / *italic* + [words](url) + URL linkification → React elements
function renderInline(text: string) {
  if (text == null) return '';
  if (text.includes('](')) {
    const parts: React.ReactNode[] = [];
    let last = 0, key = 0, m: RegExpExecArray | null;
    _MD_LINK_RE.lastIndex = 0;
    while ((m = _MD_LINK_RE.exec(text)) !== null) {
      if (m.index > last) parts.push(React.createElement(React.Fragment, { key: key++ }, renderInline(text.slice(last, m.index))));
      parts.push(React.createElement('a', {
        key: key++, href: m[2], target: '_blank', rel: 'noopener noreferrer', className: 'reader-link',
      }, renderInline(m[1])));
      last = m.index + m[0].length;
    }
    if (parts.length) {
      if (last < text.length) parts.push(React.createElement(React.Fragment, { key: key++ }, renderInline(text.slice(last))));
      return parts;
    }
  }
  const parts: React.ReactNode[] = [];
  let lastIdx = 0, keyIdx = 0;
  _URL_RE.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = _URL_RE.exec(text)) !== null) {
    const url = _cleanUrl(m[0]);
    if (m.index > lastIdx) {
      for (const n of _renderMarkdown(text.slice(lastIdx, m.index), keyIdx)) {
        parts.push(n); keyIdx++;
      }
    }
    const ytId = _ytId(url);
    const scUrl = _soundcloudUrl(url);
    const label = ytId ? 'YouTube' : url.length > 42 ? url.slice(0, 40) + '…' : url;
    parts.push(React.createElement('a', {
      key: keyIdx++,
      href: url,
      target: '_blank',
      rel: 'noopener noreferrer',
      className: `reader-link${ytId ? ' reader-link--yt' : scUrl ? ' reader-link--soundcloud' : ''}`,
    }, label));
    lastIdx = m.index + url.length;
    _URL_RE.lastIndex = lastIdx; // skip cleaned trailing chars
  }
  if (lastIdx < text.length) {
    for (const n of _renderMarkdown(text.slice(lastIdx), keyIdx)) {
      parts.push(n); keyIdx++;
    }
  }
  return parts.length === 0 ? '' : parts.length === 1 && typeof parts[0] === 'string' ? parts[0] : parts;
}

// Wrap highlighted content in the shared <mark> element. `content` is passed in
// explicitly (rather than derived here) because callers differ on whether the
// segment's markdown (**bold**/*italic*) has already been rendered: the new
// Inline[] schema (renderInlines) passes raw text since it has no markdown
// syntax, while the legacy block.text schema (renderRichSegments) passes the
// renderInline()-processed nodes. [Cleaning P11]
function renderHighlightMark(key: number, highlight: any, content: React.ReactNode) {
  // `data-note`: the memo rides on its mark, so a hover card (HighlightNoteHover) and the touch dot (reader.css) need no lookup.
  const note = String(highlight.note || '').trim();
  return React.createElement('mark', {
    key,
    className: 'reader-mark',
    'data-id': highlight.id,
    ...(note ? { 'data-note': note } : {}),
  }, content);
}

function _inlineNodeText(node: any): string {
  if (typeof node === 'string') return node;
  if (node && 'text' in node) return String(node.text ?? '');
  if (node && 'url' in node) return String(node.text || node.url || '');
  return '';
}

function _applyInlineFormatting(text: string, node: any): React.ReactNode {
  let inner: React.ReactNode = text;
  if (node.b && node.i) inner = React.createElement('strong', {}, React.createElement('em', {}, inner));
  else if (node.b)      inner = React.createElement('strong', {}, inner);
  else if (node.i)      inner = React.createElement('em', {}, inner);
  if (node.u)   inner = React.createElement('u', {}, inner);
  if (node.s)   inner = React.createElement('s', {}, inner);
  if (node.sup) inner = React.createElement('sup', {}, inner);
  else if (node.sub) inner = React.createElement('sub', {}, inner);
  if (node.color) inner = React.createElement('span', { className: `reader-inline-color reader-inline-color--${node.color}` }, inner);
  return inner;
}

// Render BodyBlock Inline[] (new schema) → React nodes.
// Handles plain strings (with URL linkification), {text,b?,i?} styled spans, {url,text?} links.
//
// Marks (highlights) are matched against the block's WHOLE concatenated
// text, not each inline node in isolation -- a highlight selection commonly
// spans across a formatted node and the next plain-text node (e.g. "화자 |
// " stored as its own bold {text,b:true} node, immediately followed by a
// plain string node for the rest of the dialogue line); matching each node
// against the full needle independently meant that needle could never be
// found in EITHER node alone, so the highlight silently never rendered at
// all (devlogs/TODO.md [Bug]). splitWithHighlights() already implements the
// matching (including blockIndices position-anchoring and the **bold**
// marker fallback below) -- reused here on the full text, then its result
// segments are re-projected back onto each node's own [start,end) slice so
// formatting (bold/italic/etc.) still applies correctly inside and outside
// the highlighted span.
export function renderInlines(inlines: any[], marks: any[] = [], blockIndex?: number): React.ReactNode[] {
  const nodes = inlines || [];
  const fullText = nodes.map(_inlineNodeText).join('');
  const fullSegments = splitWithHighlights(fullText, marks, blockIndex);
  const ranges: { start: number; end: number; highlight: any }[] = [];
  {
    let pos = 0;
    for (const s of fullSegments) {
      if (s.highlight) ranges.push({ start: pos, end: pos + s.text.length, highlight: s.highlight });
      pos += s.text.length;
    }
  }
  // Slice `text` (which spans absolute offsets [nStart, nStart+text.length))
  // into fragments around any highlight ranges that overlap it.
  function highlightedFragments(text: string, nStart: number): { text: string; highlight?: any }[] {
    const nEnd = nStart + text.length;
    const hit = ranges.filter(r => r.end > nStart && r.start < nEnd);
    if (hit.length === 0) return [{ text }];
    const out: { text: string; highlight?: any }[] = [];
    let cursor = nStart;
    for (const r of hit) {
      const s = Math.max(r.start, nStart), e = Math.min(r.end, nEnd);
      if (s > cursor) out.push({ text: text.slice(cursor - nStart, s - nStart) });
      out.push({ text: text.slice(s - nStart, e - nStart), highlight: r.highlight });
      cursor = e;
    }
    if (cursor < nEnd) out.push({ text: text.slice(cursor - nStart) });
    return out;
  }

  const parts: React.ReactNode[] = [];
  let k = 0;
  let pos = 0;
  for (const node of nodes) {
    const text = _inlineNodeText(node);
    const nStart = pos;
    pos += text.length;

    if (typeof node === 'string') {
      // URL linkification on plain text segment
      _URL_RE.lastIndex = 0;
      let last = 0; let m: RegExpExecArray | null;
      const plain = node;
      while ((m = _URL_RE.exec(plain)) !== null) {
        const url = _cleanUrl(m[0]);
        if (m.index > last) {
          for (const s of highlightedFragments(plain.slice(last, m.index), nStart + last)) {
            if (s.highlight) parts.push(renderHighlightMark(k++, s.highlight, s.text));
            else parts.push(s.text);
          }
        }
        const ytId = _ytId(url);
        const scUrl = _soundcloudUrl(url);
        const label = ytId ? 'YouTube' : url.length > 42 ? url.slice(0, 40) + '…' : url;
        parts.push(React.createElement('a', { key: k++, href: url, target: '_blank', rel: 'noopener noreferrer', className: `reader-link${ytId ? ' reader-link--yt' : scUrl ? ' reader-link--soundcloud' : ''}` }, label));
        last = m.index + url.length;
        _URL_RE.lastIndex = last;
      }
      if (last < plain.length) {
        for (const s of highlightedFragments(plain.slice(last), nStart + last)) {
          if (s.highlight) parts.push(renderHighlightMark(k++, s.highlight, s.text));
          else parts.push(s.text);
        }
      }
    } else if (node && 'url' in node) {
      const label = node.text || node.url || '';
      parts.push(React.createElement('a', { key: k++, href: node.url, target: '_blank', rel: 'noopener noreferrer', className: 'reader-link' }, label));
    } else if (node && 'text' in node) {
      for (const s of highlightedFragments(text, nStart)) {
        const formatted = _applyInlineFormatting(s.text, node);
        if (s.highlight) parts.push(renderHighlightMark(k++, s.highlight, formatted));
        else parts.push(React.createElement(React.Fragment, { key: k++ }, formatted));
      }
    }
  }
  return parts;
}

// Split text around highlight spans, then render inline markdown.
// A highlight created by selecting across a paragraph boundary stores the
// browser's `\n`-joined selection text (getSelection().toString() inserts
// blank lines between block elements). Since each paragraph is matched
// independently here, we split the needle on those paragraph breaks.
//
// `blockIndex` (the caller's current paragraph/block position) disambiguates
// which paragraph fragment applies: if the highlight records `blockIndices`
// (which block each split part belongs to, in order), only the fragment at
// this exact block position may match — a duplicate line elsewhere in the
// chapter (e.g. a bare "...." reused as a reaction line) no longer lights up
// just because its text happens to match. Highlights saved before this field
// existed have no `blockIndices`; those fall back to the old text-only match
// (best effort — their original paragraph position was never recorded, so it
// can't be recovered after the fact).
// **bold**/*italic* marker-aware fallback for _applyHighlightPart(): a
// highlight's `selected_text` comes from window.getSelection().toString() on
// the already-rendered DOM, so it never contains literal `*` marker
// characters -- but old-schema block text (matched against here) still does.
// A selection that starts/ends adjacent to a bold/italic span (e.g. "**지우**
// | 대사", selecting from the speaker name onward) can't be found via plain
// indexOf() since the raw text has "**" interrupting the substring (see
// devlogs/TODO.md [Bug] -- 화자 | 대사-format highlights never rendered).
// Same marker syntax as _renderMarkdown's regex.
const _MATCH_MARKER_RE = /\*\*([^*\n]+?)\*\*|\*([^*\n]+?)\*/g;

function _stripMarkersForMatch(raw: string): { clean: string; toRaw: number[]; spans: [number, number][] } {
  let clean = '';
  const toRaw: number[] = [];
  const spans: [number, number][] = [];
  _MATCH_MARKER_RE.lastIndex = 0;
  let last = 0, m: RegExpExecArray | null;
  while ((m = _MATCH_MARKER_RE.exec(raw)) !== null) {
    for (let j = last; j < m.index; j++) { clean += raw[j]; toRaw.push(j); }
    const inner = m[1] !== undefined ? m[1] : (m[2] as string);
    const innerStart = m.index + (m[1] !== undefined ? 2 : 1);
    for (let k = 0; k < inner.length; k++) { clean += inner[k]; toRaw.push(innerStart + k); }
    spans.push([m.index, m.index + m[0].length]);
    last = m.index + m[0].length;
  }
  for (let j = last; j < raw.length; j++) { clean += raw[j]; toRaw.push(j); }
  return { clean, toRaw, spans };
}

function _applyHighlightPart(segments: any[], part: string, h: any) {
  const next = [];
  for (const seg of segments) {
    if (seg.highlight) { next.push(seg); continue; }
    const t = seg.text;
    let idx = t.indexOf(part);
    let end = idx + part.length;
    if (idx < 0) {
      const { clean, toRaw, spans } = _stripMarkersForMatch(t);
      const cleanIdx = clean.indexOf(part);
      if (cleanIdx < 0) { next.push(seg); continue; }
      idx = toRaw[cleanIdx];
      end = toRaw[cleanIdx + part.length - 1] + 1;
      // Snap outward to the full marker pair if the match starts or ends
      // partway inside one, so the fragment each side ends up with keeps
      // balanced **/* pairs (otherwise _renderMarkdown -- which requires a
      // closed pair in the SAME fragment -- renders orphaned literal *
      // characters on both sides of the split instead of bold/italic text).
      for (const [ms, me] of spans) {
        if (idx > ms && idx < me) idx = ms;
        if (end > ms && end < me) end = me;
      }
    }
    if (idx > 0) next.push({ text: t.slice(0, idx) });
    next.push({ text: t.slice(idx, end), highlight: h });
    if (end < t.length) next.push({ text: t.slice(end) });
  }
  return next;
}

function splitWithHighlights(text: string, highlights: any[], blockIndex?: number) {
  text = text ?? '';
  if (!highlights?.length) return [{ text }];
  const sorted = [...highlights].sort((a, b) =>
    ((b.selected_text || b.text)?.length || 0) - ((a.selected_text || a.text)?.length || 0)
  );
  let segments: any[] = [{ text }];
  for (const h of sorted) {
    const needle = h.selected_text || h.text;
    if (!needle) continue;
    const parts = needle.includes('\n')
      ? needle.split(/\n+/).map((p: string) => p.trim()).filter(Boolean)
      : [needle];

    if (Array.isArray(h.blockIndices)) {
      if (blockIndex == null) continue; // position recorded but caller can't confirm it — don't guess
      const pos = h.blockIndices.indexOf(blockIndex);
      if (pos < 0) continue; // this block isn't one the highlight actually spans
      const anchoredPart = parts[pos];
      if (anchoredPart == null) continue;
      segments = _applyHighlightPart(segments, anchoredPart, h);
      continue;
    }

    // No recorded position (legacy highlight, or every part of a multi-line
    // selection landed inside the SAME single block -- e.g. a [박스]/더보기
    // body, which parseBodyBlocks keeps as one multi-line block rather than
    // one block per line). Try every line of the selection against the
    // current segments instead of stopping at the first match, so a
    // highlight spanning several lines of one block lights up in full
    // instead of only its first line.
    for (const part of parts) {
      segments = _applyHighlightPart(segments, part, h);
    }
  }
  return segments;
}

// A child rendered inside a parent block (a `replies` item, or a nested
// block inside callout/box/pullquote/comment/spoiler's own `blocks` array)
// must not reuse its raw local array position as its own data-block-index
// -- that collides with whatever real top-level block happens to sit at
// that same integer index elsewhere in the chapter, so allBlockIndices()
// returns duplicate values and computeHighlightBlockIndices()'s
// candidate.length === parts.length check fails for otherwise-valid
// selections made inside the container (devlogs/TODO.md [Cleaning] --
// this exact literal was copy-pasted 3x across reader-thread.tsx/
// BodyText.tsx before being pulled out here). blockIndexOf()/
// allBlockIndices() both already read via parseFloat, so this fractional
// offset round-trips correctly.
export function subBlockIndex(parentBi: number, childIndex: number): number {
  return parentBi + (childIndex + 1) / 1000;
}

// Resolve a selection endpoint (Range.startContainer/endContainer, often a
// text node) up to the nearest block wrapper's data-block-index (set by
// BodyText.tsx's renderBlock() / TweetCard.renderBlock() on para/box/replies
// elements). Shared by ArticleReader.tsx and ThreadReader.tsx -- was a
// byte-identical copy in both files (see DEVLOG [Cleaning] sel-bar
// duplication) since the two readers' selection-scope logic differs, but
// this specific DOM lookup never did.
export function blockIndexOf(node: Node | null): number | null {
  const el = node == null ? null : node.nodeType === Node.ELEMENT_NODE ? (node as Element) : node.parentElement;
  const found = el?.closest?.('[data-block-index]');
  const raw = found?.getAttribute('data-block-index');
  if (raw == null) return null;
  // parseFloat, not parseInt -- a `replies` block's individual ㄴ items use a
  // fractional sub-index (e.g. "5.002") to disambiguate themselves from
  // their siblings, who'd otherwise all share the parent block's bare bi
  // (see reader-thread.tsx/BodyText.tsx's 'replies' branch). parseInt would
  // truncate that back down to the shared integer, silently reintroducing
  // the collision it exists to prevent.
  const n = parseFloat(raw);
  return Number.isFinite(n) ? n : null;
}

// Given a new selection's text and the block indices its start/end DOM nodes
// resolved to (via blockIndexOf() above in the reader component -- that DOM
// lookup itself isn't done here so this stays testable without a
// browser), decide what `highlight.blockIndices` to record, if any.
//
// Returns undefined whenever the position can't be trusted: either endpoint
// unresolved, or the inclusive block range doesn't have exactly as many
// blocks as the selection's text has paragraph parts (e.g. an empty block
// in between throws off the count) -- guessing a wrong index would be worse
// than falling back to the legacy text-only match in splitWithHighlights().
// `validIndices`, if given, is the full list of actual data-block-index
// values present in the container (in document order) -- see
// allBlockIndices() below. Without it, every integer between start/end is
// assumed to be a real block, which overcounts whenever a 'gap' (blank
// line) or other unindexed block (image/gallery/video/hr) sits in between:
// the candidate range then never matches the selection's real part count,
// so blockIndices silently never gets recorded for the very common case of
// a highlight spanning several blank-line-separated paragraphs ([Cleaning]
// found while investigating a "형광펜 효과 안 나옴" report). Optional and
// additive so the plain 3-arg call keeps its existing tested behavior.
export function computeHighlightBlockIndices(
  text: string,
  startBlock: number | null | undefined,
  endBlock: number | null | undefined,
  validIndices?: number[],
): number[] | undefined {
  if (startBlock == null || endBlock == null) return undefined;
  const lo = Math.min(startBlock, endBlock);
  const hi = Math.max(startBlock, endBlock);
  let candidate: number[];
  if (validIndices) {
    candidate = validIndices.filter(i => i >= lo && i <= hi);
  } else {
    candidate = [];
    for (let i = lo; i <= hi; i++) candidate.push(i);
  }
  const parts = text.includes('\n')
    ? text.split(/\n+/).map((p: string) => p.trim()).filter(Boolean)
    : [text];
  return candidate.length === parts.length ? candidate : undefined;
}

// All data-block-index values currently rendered inside `container`, in
// document order -- the real, possibly-non-contiguous set of highlightable
// block positions (gap/image/gallery/video/hr blocks have no
// data-block-index and are correctly absent from this list).
export function allBlockIndices(container: Element | null): number[] {
  if (!container) return [];
  const nodes = container.querySelectorAll('[data-block-index]');
  const out: number[] = [];
  nodes.forEach(node => {
    const raw = node.getAttribute('data-block-index');
    // parseFloat -- see blockIndexOf()'s comment above on why replies items'
    // fractional sub-indices must not be truncated here either.
    const n = raw != null ? parseFloat(raw) : NaN;
    if (Number.isFinite(n)) out.push(n);
  });
  return out;
}

function renderRichSegments(segs: any[]) {
  return segs.map((seg: any, i: number) => {
    const content = renderInline(seg.text);
    if (seg.highlight) return renderHighlightMark(i, seg.highlight, content);
    return React.createElement(React.Fragment, { key: i }, content);
  });
}

// splitWithHighlights() + renderRichSegments() composed together -- the
// three-line "match this block's own text against saved highlights, then
// render markdown/URLs" pipeline that BodyText.tsx and TweetCard both wire
// up by hand for every old-schema (`block.text`) para/box/reply block.
// [Cleaning] BodyText/TweetCard renderer duplication TODO.
export function renderHighlightedBlockText(text: string, highlights: any[], blockIndex?: number) {
  return renderRichSegments(splitWithHighlights(text || '', highlights, blockIndex));
}

export function resolveImageUrl(raw: string, bookId: string, imageBase: string): string {
  if (!raw) return '';
  if (/^https?:\/\//.test(raw)) return `/api/proxy/image?url=${encodeURIComponent(raw)}`;
  const lp = raw.replace(/^images\//, '').split('/').map(encodeURIComponent).join('/');
  return imageBase === 'raw'
    ? `/api/files/raw/images/${lp}`
    : bookId
      ? `/api/library/${encodeURIComponent(bookId)}/images/${lp}`
      : `/api/files/output/images/${lp}`;
}

export { parseBodyBlocks, splitWithHighlights, renderRichSegments, clamp, renderInline }
