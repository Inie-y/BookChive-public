"""Pure parsing/heuristic-detection helpers for manual file import.

Moved out of api/import_files.py (see DEVLOG [Cleaning] api/import_files.py --
API routes should orchestrate only). None of this touches Flask/request --
it is regex-based heading/divider/metadata detection used by the
upload -> preview -> confirm flow in api/import_files.py.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

from core.manual_meta import detect_post_info

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Metadata detection
# ---------------------------------------------------------------------------

_BRACKET_AUTHOR_RE = re.compile(r"^\[([^\]]+)\]\s*(.+)$")
_DASH_AUTHOR_RE    = re.compile(r"^(.{1,20}?)\s*[-–]\s*(.+)$")
_AUTHOR_LINE_RE    = re.compile(r"^(?:작가|작\s*가|author)\s*[:：]\s*(.+)$", re.IGNORECASE)
_TITLE_LINE_RE     = re.compile(r"^(?:제목|title)\s*[:：]\s*(.+)$", re.IGNORECASE)
_EPISODE_SUFFIX_RE = re.compile(r"\s+\d+\s*(?:화|편|장|회|권)?\s*$", re.IGNORECASE)
_IMPORT_DIVIDER_RE = re.compile(r"(?:^|(?:\n[ \t]*){2,})\u2500{20,}[ \t]*(?:\n[ \t]*){2,}")
_NUMBERED_HEADING_RE = re.compile(
    r"^\s*(?:"
    r"(?:제?\s*)?\d+(?:\.\d+)?\s*(?:화|편|장|회|권)?[.)．:：-]?\s+"
    r"|(?:chapter|chap\.?|ch\.?)\s*\d+(?:\.\d+)?[.)．:：-]?\s+"
    r")(.{1,120})\s*$",
    re.IGNORECASE,
)
# Bare number-only heading: "1화", "제3화" — Korean suffix required to avoid false positives on list items
_HEADING_ONLY_RE = re.compile(
    r"^\s*(?:제?\s*)?\d+(?:\.\d+)?\s*(?:화|편|장|회|권|부)\s*$",
    re.IGNORECASE,
)
# Alternative divider styles: ===== or ----- (20+ chars to avoid ambiguity with Markdown)
_EXTRA_DIVIDER_RE = re.compile(
    r"(?:^|(?:\n[ \t]*){2,})(?:={20,}|-{20,}|~{20,})[ \t]*(?:\n[ \t]*){2,}"
)
# Metadata lines that often appear at the top of each work in anthologies
_METADATA_LINE_RE = re.compile(
    r"^(?:조회수|추천|좋아요|공감|likes?|views?)\s*[:：]?\s*[\d,]",
    re.IGNORECASE,
)
_DATE_LINE_RE = re.compile(
    r"^\d{4}(?:[.\-/]\d{1,2}[.\-/]\d{1,2}|\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일)"
)
_EXPLICIT_DIVIDER_LINE_RE = re.compile(r"^(?:─{10,}|={20,}|-{20,}|~{20,})\s*$")
# "[예시] 2층4호" style bracket-prefixed section headers in anthologies
_BRACKET_SECTION_RE = re.compile(r"^\[.{1,20}\]\s+\S")
# BGM metadata lines that mark section starts in web novels
_BGM_LINE_RE = re.compile(r"^BGM\b", re.IGNORECASE)
# "닉네임 2017.12.18 조회 1595" — combined name/date/views on one line
_COMBINED_META_RE = re.compile(
    r"\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2}.{0,30}(?:조회|추천|좋아요|공감)",
    re.IGNORECASE,
)
_SHORT_TITLE_MAX = 90

# Field names BookChive itself writes into raw/output front matter (both the
# current --- fenced YAML style, core/output_render.py's simple_yaml_header,
# and the older unfenced 작가:/제목:/출처: legacy header). A user re-uploading
# a file that's already a BookChive render through the manual-import "add
# file" flow (see DEVLOG 2026-07-30, library entity manual_bbbbbbbbbbbbbbbb)
# leaks this block in verbatim as if it were prose -- _METADATA_DUMP_KEY_RE
# is how _strip_leading_metadata_dump() recognizes it.
_METADATA_DUMP_KEY_RE = re.compile(
    r"^(?:title|author|adult|source|crawl_version|original_filename|encoding|uuid|file_id|"
    r"series_id|series_name|fandom|pairing|tags|candidate_tags|link_recovery|saved_at|url|"
    r"subtitle|cover|author_handle|author_url|author_avatar|body_blocks|link|candidate tags|"
    # Labels core/output_render.py::build_output_text() writes (Korean before 2026-11-27)
    # into the human-readable TOC header (metadata list + '[챕터 링크]' section) --
    # 작가/제목/출처 were already here, but 팬덤/커플링/링크/태그/후보태그 were
    # missing, so a leaked block using any of those stopped the strip early
    # and survived as residual garbage (devlogs/TODO.md [Bug][대형]).
    r"작가|제목|출처|팬덤|커플링|링크|태그|후보태그)"
    r"\s*[:：]",
    re.IGNORECASE,
)
_METADATA_DUMP_FENCE_RE = re.compile(r"^-{3,}\s*$")
_METADATA_DUMP_TOC_HEADER_RE = re.compile(r"^\[(?:contents|목차|table of contents)\]\s*$", re.IGNORECASE)
_METADATA_DUMP_TOC_ITEM_RE = re.compile(r"^\d+[.)]\s*\S")
# build_output_text() appends this bullet block right after '[목차]' when
# check_missing_sequences() finds a chapter-number gap.
_METADATA_DUMP_WARNING_HEADER_RE = re.compile(r"^\[(?:missing chapters|누락\s*경고)\]\s*$")
_METADATA_DUMP_WARNING_ITEM_RE = re.compile(r"^-\s+\S")
# YAML block-list item (e.g. "  - \"GL/백합\"" under a bare "tags:" key) --
# same shape as a [누락 경고] bullet once stripped of leading whitespace, but
# this one only ever appears mid-header (right after a key line), never
# after [목차], so reusing the pattern is safe as long as callers only treat
# it as a list-item when at least one key line has already matched.
_METADATA_DUMP_LIST_ITEM_RE = _METADATA_DUMP_WARNING_ITEM_RE
# Require at least this many consecutive recognized field lines before
# stripping -- a single "메모: ..."/"제목: ..." style line is common in
# genuine prose (labels, quoted notes, in-story headers) and must not be
# mistaken for a leaked BookChive header.
_METADATA_DUMP_MIN_KEYS = 2


def _consume_opening_fence(lines: list[str], i: int, n: int) -> int:
    """Step over a leading '---'-style fence line, if present."""
    if i < n and _METADATA_DUMP_FENCE_RE.match(lines[i].strip()):
        return i + 1
    return i


def _consume_metadata_key_lines(lines: list[str], i: int, n: int) -> tuple[int, int]:
    """Consume a run of recognized 'key: value' field lines, plus any YAML
    block-list items continuing the key line just above them (e.g.
    'tags:\\n  - "GL/백합"' -- a list item is never itself a new field, so it
    doesn't advance `matched_keys`, only `i`). Returns `(new_i, matched_keys)`.
    """
    matched_keys = 0
    while i < n:
        stripped_line = lines[i].strip()
        if _METADATA_DUMP_KEY_RE.match(stripped_line):
            matched_keys += 1
            i += 1
        elif matched_keys > 0 and _METADATA_DUMP_LIST_ITEM_RE.match(stripped_line):
            i += 1
        else:
            break
    return i, matched_keys


def _consume_closing_fence(lines: list[str], i: int, n: int) -> int:
    """Step over a closing '---'-style fence line, if present. A closing
    fence may be preceded by a blank line (real-world data isn't always as
    tidy as build_output_text()'s own output) -- look past any blank lines
    for it, but don't consume them if there's no fence there.
    """
    fence_probe = i
    while fence_probe < n and not lines[fence_probe].strip():
        fence_probe += 1
    if fence_probe < n and _METADATA_DUMP_FENCE_RE.match(lines[fence_probe].strip()):
        return fence_probe + 1
    return i


def _consume_blank_lines(lines: list[str], i: int, n: int) -> int:
    while i < n and not lines[i].strip():
        i += 1
    return i


def _consume_toc_and_warning_blocks(lines: list[str], i: int, n: int) -> int:
    """Consume an optional '[목차]' TOC dump (numbered items) immediately
    followed by an optional '[누락 경고]' missing-sequence warning dump
    (bullet items) -- both appended by build_output_text() right after the
    metadata header, in that order. No-op if neither is present.
    """
    if i < n and _METADATA_DUMP_TOC_HEADER_RE.match(lines[i].strip()):
        i += 1
        while i < n and (not lines[i].strip() or _METADATA_DUMP_TOC_ITEM_RE.match(lines[i].strip())):
            i += 1
        while i < n and not lines[i].strip():
            i += 1
        if i < n and _METADATA_DUMP_WARNING_HEADER_RE.match(lines[i].strip()):
            i += 1
            while i < n and (not lines[i].strip() or _METADATA_DUMP_WARNING_ITEM_RE.match(lines[i].strip())):
                i += 1
    return i


def _strip_one_leading_metadata_block(lines: list[str], start: int) -> int:
    """Consume ONE leaked-header block (fenced or bare key lines, optionally
    followed by a [목차] TOC dump and/or a [누락 경고] warning dump) starting
    at `lines[start]`. Returns the index just past the consumed block, or
    `start` unchanged if fewer than _METADATA_DUMP_MIN_KEYS recognized field
    lines are found there (real prose is never touched).
    """
    n = len(lines)
    i = _consume_opening_fence(lines, start, n)

    key_start = i
    i, matched_keys = _consume_metadata_key_lines(lines, i, n)
    if matched_keys < _METADATA_DUMP_MIN_KEYS:
        return start

    i = _consume_closing_fence(lines, i, n)
    i = _consume_blank_lines(lines, i, n)
    i = _consume_toc_and_warning_blocks(lines, i, n)

    # Structurally unreachable given _METADATA_DUMP_MIN_KEYS == 2: every
    # matched key line advances `i` past `key_start` by construction, and
    # every stage after the key-line run only ever advances `i` further, so
    # `i` cannot end up back at or before `key_start` once matched_keys >= 2.
    # Kept as a defensive guard rather than removed, since a future change
    # to _METADATA_DUMP_MIN_KEYS (e.g. down to 1) or to the key-line loop's
    # own advance-by-at-least-one-per-match invariant would make it live
    # again -- see devlogs/DEVLOG-2026-09.md for this session's verification.
    if i <= key_start:
        return start
    return i


def _strip_leading_metadata_dump(text: str) -> str:
    """Strip leaked BookChive front-matter/legacy-header block(s) from the
    very start of uploaded text, if present -- fenced (---...---) or bare,
    optionally followed by a [목차] table-of-contents dump and/or a
    [누락 경고] warning dump. Repeats so a fenced block immediately followed
    by an older-style bare block (both leaked in the same upload -- see
    devlogs/TODO.md [Bug][대형]) are both removed, not just the first.
    Returns text unchanged if no recognized leaked block is found at the
    start, so real prose with an incidental "label: value" line is never
    touched.
    """
    lines = text.split("\n")
    i = 0
    while True:
        next_i = _strip_one_leading_metadata_block(lines, i)
        if next_i <= i:
            break
        i = next_i

    if i == 0:
        return text
    return "\n".join(lines[i:]).lstrip("\n")


def _detect_meta(text: str, filename: str) -> dict:
    """Best-effort: title/author from filename pattern + first lines of content."""
    stem = Path(filename).stem

    # [Author] Title
    m = _BRACKET_AUTHOR_RE.match(stem)
    if m:
        author, title = m.group(1).strip(), m.group(2).strip()
    else:
        m = _DASH_AUTHOR_RE.match(stem)
        if m:
            author, title = m.group(1).strip(), m.group(2).strip()
        else:
            author = ""
            title = re.sub(r"[_+]", " ", stem)
            title = re.sub(r"\s+", " ", title).strip()

    # Scan first 20 non-empty lines for explicit annotations
    for line in text.splitlines()[:20]:
        s = line.strip()
        if not s:
            continue
        am = _AUTHOR_LINE_RE.match(s)
        if am and not author:
            author = am.group(1).strip()
            continue
        tm = _TITLE_LINE_RE.match(s)
        if tm:
            title = tm.group(1).strip()

    # Strip trailing episode number: "화분을 부탁해 1화" → "화분을 부탁해"
    clean_title = _EPISODE_SUFFIX_RE.sub("", title).strip() or title

    # What the file's own header says about the post (core/manual_meta.py): pre-fills the preview, the user confirms.
    post_info = detect_post_info(text)

    return {
        "title":       clean_title,
        "author":      author,
        "series_name": clean_title,   # default: same as title (most common case)
        "adult":       False,
        "tags":        post_info["tags"],
        "date":        post_info["date"],
        "view_count":  post_info["view_count"],
    }


def _find_series_match(title: str, author: str) -> dict | None:
    """Return existing library series if title overlaps significantly."""
    if not title or len(title) < 3:
        return None
    try:
        from core.library_index import load_library_index
        items = load_library_index()
        tl = title.casefold()
        al = author.casefold() if author else ""
        for item in items:
            it = str(item.get("title") or item.get("series_name") or "").casefold()
            ia = str(item.get("author") or "").casefold()
            if tl == it or (len(tl) >= 4 and (tl in it or it in tl)):
                if not al or al == ia:
                    return {
                        "id":     item.get("id"),
                        "title":  item.get("title"),
                        "author": item.get("author"),
                    }
    except Exception as _e:
        _log.warning("series match lookup failed for title=%r: %s", title, _e)
    return None


# ---------------------------------------------------------------------------
# Chapter preview / rendering
# ---------------------------------------------------------------------------

def _clean_import_body(text: str) -> str:
    from scripts.import_manual_files import clean_body
    cleaned = clean_body(text)
    return _strip_leading_metadata_dump(cleaned)


def _fallback_chapter_title(base_title: str, index: int, total: int) -> str:
    base = str(base_title or "").strip() or "Untitled"
    if total <= 1:
        return base
    return f"{base} {index}"


def _body_preview(body: str, limit: int = 140) -> str:
    value = re.sub(r"\s+", " ", str(body or "")).strip()
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "…"


def _chapter_from_part(part: str, fallback_title: str) -> dict:
    value = str(part or "").strip()
    lines = value.splitlines()
    non_empty = [(i, line.strip()) for i, line in enumerate(lines) if line.strip()]
    if not non_empty:
        return {"title": fallback_title, "body": "", "chars": 0, "preview": ""}

    first_index, first_line = non_empty[0]
    title = fallback_title
    body_start = first_index
    match = _NUMBERED_HEADING_RE.match(first_line)
    if match:
        title = match.group(1).strip() or fallback_title
        body_start = first_index + 1
    elif len(first_line) <= _SHORT_TITLE_MAX and len(non_empty) > 1:
        title = first_line
        body_start = first_index + 1

    body = "\n".join(lines[body_start:]).strip()
    if not body:
        body = value
    return {
        "title": title,
        "body": body,
        "chars": len(body),
        "preview": _body_preview(body),
    }


def _heuristic_split_by_headings(text: str) -> list[str] | None:
    """Fallback: detect chapter boundaries via numbered headings preceded by 2+ blank lines.

    Returns split blocks if ≥2 consistent boundaries found with enough content, else None.
    Only triggers when no explicit divider (─────, =====, -----) was found.
    """
    lines = text.splitlines()
    n = len(lines)
    boundaries: list[int] = []

    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue

        # Must be preceded by ≥2 blank lines, OR be the very first non-empty line
        if i > 0:
            preceding = 0
            for j in range(i - 1, max(i - 6, -1), -1):
                if not lines[j].strip():
                    preceding += 1
                else:
                    break
            if preceding < 2:
                continue

        if _NUMBERED_HEADING_RE.match(stripped) or _HEADING_ONLY_RE.match(stripped):
            boundaries.append(i)

    if len(boundaries) < 2:
        return None

    parts: list[str] = []
    for j, start in enumerate(boundaries):
        end = boundaries[j + 1] if j + 1 < len(boundaries) else n
        block = "\n".join(lines[start:end]).strip()
        # Reject if block has no body content (just a heading line, nothing else)
        non_empty_lines = [l for l in block.splitlines() if l.strip()]
        if len(non_empty_lines) < 2:
            return None
        parts.append(block)

    return parts if len(parts) >= 2 else None


def _count_preceding_blank_lines(lines: list[str], i: int) -> int:
    """How many consecutive blank lines sit directly above line `i`
    (scanning back at most 20 lines)."""
    preceding = 0
    for j in range(i - 1, max(i - 20, -1), -1):
        if not lines[j].strip():
            preceding += 1
        else:
            break
    return preceding


def _is_heading_or_metadata_line(stripped: str) -> bool:
    """A numbered chapter heading, a bare "3화"-style heading, or a
    metadata/date/BGM/bracket-section line commonly found at the start of
    a work in an anthology upload."""
    return bool(
        _NUMBERED_HEADING_RE.match(stripped)
        or _HEADING_ONLY_RE.match(stripped)
        or _METADATA_LINE_RE.match(stripped)
        or _DATE_LINE_RE.match(stripped)
        or _BRACKET_SECTION_RE.match(stripped)
        or _BGM_LINE_RE.match(stripped)
        or _COMBINED_META_RE.search(stripped)
    )


def _is_title_before_metadata_line(lines: list[str], i: int, n: int, stripped: str) -> bool:
    """Short title followed immediately by a date/metadata line = anthology
    story header (e.g. "제목\\n2016.08.30 04:23 - 닉네임5") — the date has 0
    preceding blanks but the title has 2+, so the title is detected via a
    lookahead instead. Only the first non-blank line within the lookahead
    window is checked (matches the original inline `break`) — a real date
    line further down must not retroactively qualify the title."""
    if not (2 <= len(stripped) <= 60):
        return False
    if stripped.replace(" ", "").isdigit():
        return False
    for k in range(i + 1, min(i + 5, n)):
        next_s = lines[k].strip()
        if not next_s:
            continue
        return bool(
            _DATE_LINE_RE.match(next_s)
            or _METADATA_LINE_RE.match(next_s)
            or _COMBINED_META_RE.search(next_s)
        )
    return False


def _is_standalone_short_title(lines: list[str], i: int, n: int, stripped: str) -> bool:
    """Short standalone title: caller already requires 10+ preceding blank
    lines to avoid false-positives on paragraph/dialogue breaks within a
    single story. Dialogue lines (starting with quotes) are never story
    titles."""
    if not (2 <= len(stripped) <= 60):
        return False
    if stripped.replace(" ", "").isdigit():
        return False
    if stripped[0] in ('"', '“', '”', '「'):
        return False
    return any(lines[k].strip() for k in range(i + 1, min(i + 5, n)))


def _line_is_split_candidate(lines: list[str], i: int, n: int, stripped: str) -> bool:
    if _EXPLICIT_DIVIDER_LINE_RE.match(stripped):
        return True
    if i == 0:
        return False

    preceding = _count_preceding_blank_lines(lines, i)
    if preceding >= 2 and _is_heading_or_metadata_line(stripped):
        return True
    if preceding >= 2 and _is_title_before_metadata_line(lines, i, n, stripped):
        return True
    if preceding >= 10 and _is_standalone_short_title(lines, i, n, stripped):
        return True
    return False


def _find_split_candidates(text: str, n_context: int = 8) -> list[dict]:
    """Return candidate split points with surrounding context for user review.

    More permissive than _heuristic_split_by_headings — detects numbered headings,
    metadata lines (조회수, date), and explicit dividers. Returns context so the user
    can click any line to shift the actual split point.
    """
    body = _clean_import_body(text)
    lines = body.splitlines()
    n = len(lines)
    candidates: list[dict] = []
    last_line = -20  # prevent clustering

    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue

        is_candidate = _line_is_split_candidate(lines, i, n, stripped)

        if is_candidate and i - last_line > 5:
            ctx_start = max(0, i - n_context)
            ctx_end = min(n, i + n_context + 1)
            candidates.append({
                "id": f"sp_{len(candidates)}",
                "default_line_idx": i,
                "context_lines": [
                    {"line_idx": j, "text": lines[j]}
                    for j in range(ctx_start, ctx_end)
                ],
            })
            last_line = i

    return candidates


def _split_editor_lines(text: str) -> list[dict]:
    """Return the full cleaned text as editable line rows for manual split review."""
    body = _clean_import_body(text)
    return [
        {"line_idx": idx, "text": line}
        for idx, line in enumerate(body.splitlines())
    ]


def _split_by_line_indices(text: str, line_indices: list[int]) -> list[str]:
    """Split cleaned text at given 0-based line indices (each index = first line of next chunk)."""
    body = _clean_import_body(text)
    lines = body.splitlines()
    n = len(lines)
    sorted_idx = sorted(set(int(i) for i in line_indices if 0 < int(i) < n))

    chunks = []
    prev = 0
    for idx in sorted_idx:
        raw_lines = lines[prev:idx]
        # Strip trailing explicit divider lines
        while raw_lines and _EXPLICIT_DIVIDER_LINE_RE.match(raw_lines[-1].strip()):
            raw_lines.pop()
        chunk = "\n".join(raw_lines).strip()
        if chunk:
            chunks.append(chunk)
        # Advance past leading divider lines at start of next chunk
        prev = idx
        while prev < n and _EXPLICIT_DIVIDER_LINE_RE.match(lines[prev].strip()):
            prev += 1

    raw_lines = lines[prev:]
    while raw_lines and _EXPLICIT_DIVIDER_LINE_RE.match(raw_lines[-1].strip()):
        raw_lines.pop()
    chunk = "\n".join(raw_lines).strip()
    if chunk:
        chunks.append(chunk)

    return chunks


def _extract_work_from_chunk(chunk: str, fallback: str) -> tuple[str, str]:
    """(title, body) — skips leading metadata/date lines to find the work title."""
    lines = chunk.splitlines()
    body_start = 0
    title = ""

    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        if _METADATA_LINE_RE.match(stripped) or _DATE_LINE_RE.match(stripped):
            body_start = i + 1
            continue
        # First non-metadata non-empty line is the title (if short enough)
        if len(stripped) <= _SHORT_TITLE_MAX:
            title = stripped
            body_start = i + 1
        else:
            body_start = i
        break

    body = "\n".join(lines[body_start:]).strip()
    return (title or fallback), body


def _divider_split_is_plausible(parts: list[str]) -> bool:
    """After a loose fallback divider match (=====/-----/~~~~~), require most
    resulting parts to actually start with a numbered heading before trusting
    the split -- otherwise a plain decorative dash/equals line inside
    continuous prose (e.g. a quoted fake-forum-post separator) gets treated
    as a real chapter boundary and shreds one work into many fragments
    titled after whatever text happened to follow (see DEVLOG [Bug]
    core/manual_import_parser.py _EXTRA_DIVIDER_RE, same failure class as
    core.book_doc's boundary). Real anthologies that use plain dashes
    as their separator convention still pass this -- their parts genuinely
    start with "1화"/"Chapter 2"/etc.
    """
    if len(parts) < 2:
        return False
    matched = sum(
        1 for part in parts
        if _NUMBERED_HEADING_RE.match(next((l.strip() for l in part.splitlines() if l.strip()), ""))
    )
    return matched >= max(2, (len(parts) + 1) // 2)


def _split_import_chapters(text: str, fallback_title: str) -> list[dict]:
    """Return the exact chapter plan used by manual web import confirm."""
    body = _clean_import_body(text)

    # 1. Try explicit ─────── dividers
    parts = [part.strip() for part in _IMPORT_DIVIDER_RE.split(body) if part.strip()]

    # 2. Fallback: ===== / ----- style dividers -- only trusted if most of
    # the resulting parts actually look like numbered chapter headings.
    if len(parts) <= 1:
        candidate = [part.strip() for part in _EXTRA_DIVIDER_RE.split(body) if part.strip()]
        if _divider_split_is_plausible(candidate):
            parts = candidate

    # 3. Fallback: numbered heading detection (1화, 2., Chapter 3 …)
    if len(parts) <= 1:
        heuristic = _heuristic_split_by_headings(body)
        if heuristic:
            parts = heuristic

    if len(parts) <= 1:
        chapter = _chapter_from_part(body, _fallback_chapter_title(fallback_title, 1, 1))
        chapter["title"] = _fallback_chapter_title(fallback_title, 1, 1)
        chapter["body"] = body.strip()
        chapter["chars"] = len(chapter["body"])
        chapter["preview"] = _body_preview(chapter["body"])
        chapter["index"] = 1
        return [chapter]

    chapters: list[dict] = []
    total = len(parts)
    for idx, part in enumerate(parts, start=1):
        chapter = _chapter_from_part(part, _fallback_chapter_title(fallback_title, idx, total))
        chapter["index"] = idx
        chapters.append(chapter)
    return chapters


def _chapter_group_key(title: str) -> str:
    try:
        from core.cluster import cluster_base
        key, _has_marker = cluster_base(title)
    except Exception:
        key = ""
    key = str(key or title or "").strip()
    key = re.sub(r"\s+", " ", key)
    return key or "Untitled"


def _build_work_candidates(chapters: list[dict]) -> list[dict]:
    """Group chapters by `_chapter_group_key` (shared base title), summarize
    each group, and sort largest-group-first, ties broken by title."""
    groups: dict[str, list[dict]] = {}
    for chapter in chapters:
        groups.setdefault(_chapter_group_key(chapter.get("title", "")), []).append(chapter)

    work_candidates = [
        {
            "title": key,
            "chapterCount": len(items),
            "chapters": [str(item.get("title") or "") for item in items[:8]],
        }
        for key, items in groups.items()
    ]
    work_candidates.sort(key=lambda item: (-int(item["chapterCount"]), str(item["title"]).casefold()))
    return work_candidates


def _looks_like_multiple_individual_works(chapters: list[dict], work_candidates: list[dict]) -> bool:
    """True when most work_candidate groups turned out to be singletons --
    a signal the uploaded file may bundle several unrelated one-shots
    rather than one multi-chapter work."""
    singleton_groups = sum(1 for item in work_candidates if int(item["chapterCount"]) == 1)
    return (
        len(chapters) > 1
        and len(work_candidates) > 1
        and singleton_groups >= max(2, len(work_candidates) // 2)
    )


def _chapter_preview_warnings(chapters: list[dict], possible_individual_works: bool) -> list[str]:
    warnings: list[str] = []
    if len(chapters) == 1:
        warnings.append("챕터 구분선을 찾지 못해 한 챕터로 적용됩니다.")
    if possible_individual_works:
        warnings.append("여러 개별 작품이 한 파일에 들어있을 수 있습니다.")
    empty_chapters = [idx for idx, chapter in enumerate(chapters, start=1) if not str(chapter.get("body") or "").strip()]
    if empty_chapters:
        # Usually means the uploaded file was already a BookChive-rendered
        # output/raw file re-uploaded through this flow -- its front matter
        # got recognized and stripped (see _strip_leading_metadata_dump),
        # leaving no real prose behind. Surface it instead of silently
        # importing an empty chapter (see DEVLOG 2026-07-30).
        where = ", ".join(str(i) for i in empty_chapters)
        warnings.append(
            f"{where}번 챕터의 본문이 비어 있습니다 — 이미 저장된 파일을 다시 업로드한 게 아닌지 확인하세요."
        )
    return warnings


def _chapter_summaries(chapters: list[dict]) -> list[dict]:
    return [
        {
            "index": int(chapter.get("index") or idx),
            "title": str(chapter.get("title") or ""),
            "chars": int(chapter.get("chars") or 0),
            "preview": str(chapter.get("preview") or ""),
        }
        for idx, chapter in enumerate(chapters, start=1)
    ]


def _chapter_preview_payload(text: str, fallback_title: str) -> dict:
    chapters = _split_import_chapters(text, fallback_title)
    work_candidates = _build_work_candidates(chapters)
    possible_individual_works = _looks_like_multiple_individual_works(chapters, work_candidates)
    warnings = _chapter_preview_warnings(chapters, possible_individual_works)
    split_candidates = _find_split_candidates(text)

    return {
        "chapter_count": len(chapters),
        "chapters": _chapter_summaries(chapters),
        "work_candidates": work_candidates,
        "possible_individual_works": possible_individual_works,
        "warnings": warnings,
        "split_candidates": split_candidates,
        "split_lines": _split_editor_lines(text),
    }


def _render_import_chapters(text: str, fallback_title: str) -> str:
    from core.archive_format import DIVIDER

    chunks: list[str] = []
    for idx, chapter in enumerate(_split_import_chapters(text, fallback_title), start=1):
        title = str(chapter.get("title") or _fallback_chapter_title(fallback_title, idx, 1)).strip()
        body = str(chapter.get("body") or "").strip()
        chunks.append(f"{DIVIDER}{idx}. {title}\n\n{body}\n")
    return "".join(chunks)



def _split_work_preview(chunk: str, fallback_title: str, default_author: str) -> dict:
    title, _body = _extract_work_from_chunk(chunk, fallback_title)
    author = default_author
    subtitle = ""
    for raw_line in chunk.splitlines()[:40]:
        line = raw_line.strip()
        if not line:
            continue
        author_match = _AUTHOR_LINE_RE.match(line)
        if author_match:
            author = author_match.group(1).strip()
        title_match = _TITLE_LINE_RE.match(line)
        if title_match:
            title = title_match.group(1).strip() or title
        subtitle_match = re.match(r"^(?:소제목|부제|subtitle)\s*[:：]\s*(.+)$", line, re.IGNORECASE)
        if subtitle_match:
            subtitle = subtitle_match.group(1).strip()
    return {"title": title, "subtitle": subtitle, "author": author}
