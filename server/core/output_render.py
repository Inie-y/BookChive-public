"""Pure text rendering for output files — YAML front matter + chapter body builder.

No file I/O here. Filename/path/sorting/backup helpers live in core.output.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from core.archive_format import get_divider, yaml_value, yaml_list_lines
from core import translation_provenance
from core.body_blocks import strip_char_count_footer_blocks
from core.cluster import choose_output_title
from core.enrich import (
    collect_candidate_tags_for_toc,
    collect_fandom_for_toc,
    collect_pairing_for_toc,
    collect_tags_for_toc,
    enrich_items_tags,
)
from core.normalize import (
    get_normal_episode_number,
    get_part_marker,
    has_explicit_episode_marker,
    is_special_title,
)
from core.postype_parsing import is_generic_postype_series_name, normalize_postype_series_name, strip_char_count_footer
from core.settings import load_settings
from core.stats import int_stat
from core.adult_policy import resolve_group_adult
from core.title_policy import normalize_episode_number_display, strip_adult_for_compare
from core.utils import (
    remove_noise,
    strip_yaml_quotes,
)
from core.output import source_platform_from_item


# ── 누락 시퀀스 검사 ──────────────────────────────────────────────────────────

def compact_number_ranges(nums: list[int]) -> str:
    if not nums:
        return ''
    nums = sorted(nums)
    ranges, start, prev = [], nums[0], nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
            continue
        ranges.append(str(start) if start == prev else f'{start}~{prev}')
        start = prev = n
    ranges.append(str(start) if start == prev else f'{start}~{prev}')
    return ', '.join(ranges)


def check_missing_sequences(items: list) -> list[str]:
    warnings: list[str] = []
    nums: list[int] = []
    parts: set[str] = set()

    for item in items:
        title = item.get('title', '')
        if not is_special_title(title):
            clean = normalize_episode_number_display(strip_adult_for_compare(title))
            m_range = re.search(r'(\d+)\s*~\s*(\d+)\s*(?:화|편)?(?:\s*(?:完|완결|끝|end))?', clean, flags=re.IGNORECASE)
            if m_range:
                nums.extend(range(int(m_range.group(1)), int(m_range.group(2)) + 1))
            else:
                m_comma = re.search(r'(\d+)\s*,\s*(\d+)\s*화?', clean, flags=re.IGNORECASE)
                if m_comma:
                    s, e = int(m_comma.group(1)), int(m_comma.group(2))
                    nums.extend(range(min(s, e), max(s, e) + 1))
                    continue
                n = get_normal_episode_number(title)
                if n is not None:
                    nums.append(n)
        p = get_part_marker(title)
        if p:
            parts.add(p)

    if nums:
        unique = sorted(set(nums))
        lo, hi = unique[0], unique[-1]
        if lo > 1:
            warnings.append(f'앞부분 누락 가능성: {lo}화부터 시작함')
        missing = [n for n in range(lo, hi + 1) if n not in unique]
        if missing:
            warnings.append(f'누락 회차 의심: {compact_number_ranges(missing)}')

    if parts:
        if '下' in parts and '上' not in parts:
            warnings.append('상중하 누락 의심: 上 없음')
        if '中' in parts and '上' not in parts:
            warnings.append('상중하 누락 의심: 上 없음')
        if parts == {'上'}:
            warnings.append('상중하 확인 필요: 上만 있음')
        elif parts == {'上', '中'}:
            warnings.append('상중하 확인 필요: 下 없음')

    return warnings


# ── 챕터 제목·TOC ─────────────────────────────────────────────────────────────

def archive_chapter_title(item: dict, series_title: str = '') -> str:
    title = str(item.get('title') or '').strip()
    series_title = str(series_title or '').strip()
    if not title or not series_title:
        return title
    if str(item.get('source_type') or '') == '조아라':
        return title
    pattern = r'^' + re.escape(series_title) + r'\s*[-–—]\s*(.+)$'
    m = re.match(pattern, title, flags=re.IGNORECASE)
    if not m:
        return title
    suffix = m.group(1).strip()
    if (
        re.search(r'\d+(?:\.\d+)?\s*학년(?:\s*[A-Za-z]+)?\s*$', suffix, flags=re.IGNORECASE)
        or has_explicit_episode_marker(suffix)
        or is_special_title(suffix)
    ):
        return suffix
    return title


def items_with_archive_chapter_titles(items: list, series_title: str) -> list:
    result = []
    for item in items:
        copied = dict(item)
        copied['title'] = archive_chapter_title(copied, series_title)
        copied['raw_title'] = copied.get('raw_title') or copied['title']
        result.append(copied)
    return result


def chapter_heading_for_item(idx: int, item: dict) -> str:
    title = str(item.get('title') or '').strip()
    if str(item.get('source_type') or '') == '조아라' and re.match(r'^\d+(?:\.\d+)?\.\s+\S+', title):
        return title
    return f'{idx}. {title}'


# ── 소스 타입·콘텐츠 분류 ────────────────────────────────────────────────────

def detect_work_type(items: list) -> str:
    all_tags_lower: set[str] = set()
    for item in items:
        for tag in (item.get('tags') or []) + (item.get('candidate_tags') or []):
            all_tags_lower.add(str(tag).casefold())
    if any(k in all_tags_lower for k in ('팬픽', 'fanfic', 'fan fiction', 'fanfiction')):
        return '팬픽'
    if any(k in all_tags_lower for k in ('라노벨', '라이트노벨', 'light novel', 'lightnovel')):
        return '라노벨'
    return ''


def _link_recovery_status(items: list, source_url: str = '', source_type: str = '') -> str:
    platform = source_type or ''
    if '일반' in platform or platform in ('일반 파일', ''):
        has_any_url = any(item.get('url') or item.get('source_url') for item in items)
        if not has_any_url:
            return 'skipped'
    if source_url:
        return 'found'
    needs = [item for item in items if not (item.get('url') or item.get('source_url'))]
    if not needs:
        return 'found'
    prev = next((item.get('link_recovery') for item in items if item.get('link_recovery')), None)
    if prev in ('failed', 'skipped'):
        return prev
    return 'pending'


def _is_adult_content(items: list) -> bool:
    # The verdict policy (Postype = platform flag only) lives in core.adult_policy.
    first = items[0] if items else {}
    return resolve_group_adult(items, source_platform_from_item(first)).adult


def _is_placeholder_series(first: dict) -> bool:
    """True if series_title or series_name is a Postype platform placeholder
    (e.g. "크리에이터 가이드") or an author-generic label ("단편").

    Checks both fields separately — raw files crawled before
    core.postype_http._postype_series_from_data() filtered this at the
    source can have series_title equal to the post's own (non-generic)
    title, with the placeholder living only in series_name.
    """
    series_title_raw = str(first.get('series_title') or '').strip()
    series_name_raw = str(first.get('series_name') or '').strip()
    return is_generic_postype_series_name(series_title_raw) or is_generic_postype_series_name(series_name_raw)


# ── YAML front-matter ────────────────────────────────────────────────────────

def _resolve_author_avatar(first: dict) -> str:
    return str(
        first.get('author_avatar')
        or first.get('authorAvatar')
        or first.get('channel_profile_image')
        or ''
    ).strip()


def _resolve_adult_signals(items: list, is_postype: bool) -> tuple[bool, bool | None]:
    """(adult_final, platform_adult) -- platform_adult is None (and not
    written to YAML) for non-Postype items, which have no platform-provided
    adult signal to report separately. For Postype the two are always equal:
    the platform flag is the whole verdict (core.adult_policy)."""
    if is_postype:
        platform_adult = resolve_group_adult(items, 'postype').adult
        return platform_adult, platform_adult
    return _is_adult_content(items), None


def _simple_yaml_series_fields(first: dict) -> tuple[str, str]:
    series_id = str(first.get('series_id') or '').strip()
    if _is_placeholder_series(first):
        return '', ''
    series_name = normalize_postype_series_name(first.get('series_title') or first.get('series_name') or '')
    return series_name, series_id


def _build_simple_yaml_front_matter(items: list, author: str, title: str, tags: list) -> str:
    first = items[0] if items else {}
    subtitle = str(first.get('subtitle') or '').strip()
    series_name, series_id = _simple_yaml_series_fields(first)
    cover = str(first.get('cover') or first.get('coverImage') or first.get('cover_url') or '').strip()
    author_avatar = _resolve_author_avatar(first)
    is_postype = source_platform_from_item(first) == 'postype'
    adult_final, platform_adult = _resolve_adult_signals(items, is_postype)

    lines = [
        '---',
        f'title: {yaml_value(title)}',
        f'author: {yaml_value(author)}',
        f'adult: {yaml_value(adult_final)}',
    ]
    if is_postype:
        # Provenance of the verdict above: Postype's own flag. Also what a
        # rebuild from raw re-reads (core.merge), so it must always be written.
        lines.append(f'platform_adult: {yaml_value(platform_adult)}')
    if subtitle:
        lines.append(f'subtitle: {yaml_value(subtitle)}')
    if series_name:
        lines.append(f'series_name: {yaml_value(series_name)}')
    if series_id:
        lines.append(f'series_id: {yaml_value(series_id)}')
    if author_avatar:
        lines.append(f'author_avatar: {yaml_value(author_avatar)}')
    for key in ('author_handle', 'author_url'):               # who the author is on the source site (the author page link)
        if str(first.get(key) or '').strip():
            lines.append(f'{key}: {yaml_value(str(first[key]).strip())}')
    if cover:
        lines.append(f'cover: {yaml_value(cover)}')
    if tags:
        lines.extend(yaml_list_lines('tags', tags))
    lines.extend(translation_provenance.header_lines(first.get('platform_raw'), yaml_value))
    lines.extend(_full_yaml_engagement_stats_lines(items, first))
    # The source's post date, book level: the simple header has no per-chapter
    # `chapters:` block, so without this line the date was lost on every
    # rebuild. The first chapter that has one (its written date).
    published = next((str(it.get('date')).strip() for it in items if str(it.get('date') or '').strip()), '')
    if published:
        lines.append(f'published_at: {yaml_value(published)}')
    # Store pre-computed blocks for single-chapter items (avoids re-parsing on rebuild)
    body_blocks = first.get('body_blocks')
    if body_blocks and isinstance(body_blocks, list):
        body_blocks, _ = strip_char_count_footer_blocks(body_blocks)
        lines.append(f'body_blocks: {yaml_value(json.dumps(body_blocks, ensure_ascii=False))}')
    lines.append('---')
    return '\n'.join(lines)


def _full_yaml_identity_lines(first: dict, title: str, author: str, is_thread: bool) -> tuple[list[str], str]:
    """The opening title/subtitle/author/handle/url/display_name/avatar/cover
    lines. Returns (lines, author_handle) -- author_handle isn't otherwise
    exposed to the caller but was historically returned here."""
    subtitle = str(first.get('subtitle') or '').strip()
    author_handle = str(first.get('author_handle') or first.get('channel_id') or '').strip()
    author_url = str(first.get('author_url') or first.get('channel_url') or '').strip()
    display_name = str(first.get('display_name') or '').strip()
    author_avatar = _resolve_author_avatar(first)

    lines = ['---', 'format: "text-archive-v2"', f'title: {yaml_value(title)}']
    if subtitle:
        lines.append(f'subtitle: {yaml_value(subtitle)}')
    lines.append(f'author: {yaml_value(author)}')
    if author_handle:
        lines.append(f'author_handle: {yaml_value(author_handle)}')
    if author_url:
        lines.append(f'author_url: {yaml_value(author_url)}')
    if is_thread and display_name:
        lines.append(f'display_name: {yaml_value(display_name)}')
    if author_avatar:
        lines.append(f'author_avatar: {yaml_value(author_avatar)}')
    return lines, author_handle


def _full_yaml_series_lines(items: list, first: dict) -> list[str]:
    lines = []
    cover = next((str(item.get('cover') or '').strip() for item in items if item.get('cover')), '')
    if cover:
        lines.append(f'cover: {yaml_value(cover)}')
    series_id = str(first.get('series_id') or '').strip()
    if _is_placeholder_series(first):
        series_name = ''
        series_id = ''
    else:
        series_name = normalize_postype_series_name(first.get('series_title') or '')
    if series_name:
        lines.append(f'series_name: {yaml_value(series_name)}')
    if series_id:
        lines.append(f'series_id: {yaml_value(series_id)}')
    return lines


def _item_view_count(item: dict) -> int:
    """An item's own view count as an int, preferring the structured
    'view_count' field a fresh crawl sets directly, but falling back to
    parsing the display-formatted 'views' string (e.g. "9,522") when
    'view_count' is absent -- confirmed real gap (2026-08-27): a plain
    rebuild (not a recrawl) reconstructs items by re-parsing an existing
    output.txt's own TOC line via core.merge's regex match on "views:N",
    which only ever populates 'views' (the display string), never
    'view_count' (the int only a live crawl sets) -- so every rebuild of
    already-crawled content silently summed to 0 here even though the raw
    file's own TOC line still shows the real view count as text."""
    raw = item.get('view_count')
    if raw:
        return int_stat(raw)
    return int_stat(item.get('views'))


def _full_yaml_engagement_stats_lines(items: list, first: dict) -> list[str]:
    values = {
        'view_count': sum(_item_view_count(item) for item in items),
        'comment_count': sum(int(item.get('comment_count') or 0) for item in items),
        'like_count': sum(int(item.get('like_count') or 0) for item in items),
        'root_like_count': int(first.get('root_like_count') or 0),
        'root_retweet_count': int(first.get('root_retweet_count') or 0),
        'root_reply_count': int(first.get('root_reply_count') or 0),
    }
    if not any(values.values()):
        return []
    lines = ['stats:']
    lines.extend(f'  {key}: {val}' for key, val in values.items() if val)
    lines.append(f'  stats_fetched_at: {yaml_value(time.strftime("%Y-%m-%dT%H:%M:%S%z"))}')
    return lines


def _full_yaml_extension_slot_lines(name: str, values: dict) -> list[str]:
    if not values:
        return [f'{name}: {{}}']
    lines = [f'{name}:']
    for k, v in values.items():
        lines.append(f'  {k}: {yaml_value(str(v))}')
    return lines


def _full_yaml_chapter_lines(items: list) -> list[str]:
    lines = ['chapters:']
    for idx, item in enumerate(items, 1):
        lines.append(f'  - index: {idx}')
        lines.append(f'    title: {yaml_value(item.get("title") or f"chapter {idx}")}')
        if item.get('url'):
            lines.append(f'    source_url: {yaml_value(item.get("url"))}')
        if item.get('date'):
            lines.append(f'    published_at: {yaml_value(item.get("date"))}')
        if item.get('views'):
            lines.append(f'    view_count: {yaml_value(item.get("views"))}')
        body_blocks = item.get('body_blocks')
        if body_blocks and isinstance(body_blocks, list):
            body_blocks, _ = strip_char_count_footer_blocks(body_blocks)
            lines.append(f'    body_blocks: {yaml_value(json.dumps(body_blocks, ensure_ascii=False))}')
    return lines


def _build_full_yaml_front_matter(
    items: list, author: str, title: str, tags: list, candidate_tags: list,
    source_url: str, source_type: str,
) -> str:
    first = items[0] if items else {}
    platform = source_type or source_platform_from_item(first)
    is_thread = platform == 'twitter_thread' or str(first.get('source_type') or '') == 'twitter_thread'

    lines, _author_handle = _full_yaml_identity_lines(first, title, author, is_thread)
    lines.extend(_full_yaml_series_lines(items, first))

    work_type = detect_work_type(items)
    if work_type:
        lines.append(f'type: {yaml_value(work_type)}')
    link_recovery = _link_recovery_status(items, source_url=source_url, source_type=platform)
    adult_final, platform_adult = _resolve_adult_signals(items, platform == 'postype')
    lines.extend([
        'language: "ko"',
        f'adult: {yaml_value(adult_final)}',
        f'saved_at: {yaml_value(time.strftime("%Y-%m-%dT%H:%M:%S%z"))}',
        'source:',
        f'  platform: {yaml_value(platform)}',
        f'  url: {yaml_value(source_url or "")}',
        f'  link_recovery: {yaml_value(link_recovery)}',
    ])
    if platform == 'postype':
        lines.append(f'platform_adult: {yaml_value(platform_adult)}')
    root_tweet_id = str(first.get('root_tweet_id') or '').strip()
    tweet_ids = first.get('tweet_ids') or []
    if is_thread and root_tweet_id:
        lines.append(f'root_tweet_id: {yaml_value(root_tweet_id)}')
    if is_thread and tweet_ids:
        lines.append(f'tweet_count: {len(tweet_ids)}')

    lines.extend(_full_yaml_engagement_stats_lines(items, first))

    fandom = collect_fandom_for_toc(items)
    lines.append(f'fandom: {yaml_value(fandom)}')
    pairing = collect_pairing_for_toc(items)
    lines.extend(yaml_list_lines('pairing', pairing))
    lines.extend(yaml_list_lines('tags', tags))
    lines.extend(yaml_list_lines('candidate_tags', candidate_tags))

    lines.extend(_full_yaml_extension_slot_lines('platform_raw', dict(first.get('platform_raw') or {})))
    lines.extend(_full_yaml_extension_slot_lines('extra', dict(first.get('extra') or {})))
    lines.extend(_full_yaml_chapter_lines(items))
    lines.append('---')
    return '\n'.join(lines)


def build_yaml_front_matter(
    items: list, author: str, title: str,
    tags: list, candidate_tags: list,
    source_url: str = '', source_type: str = '', settings: dict | None = None,
) -> str:
    if settings and settings.get('simple_yaml_header'):
        return _build_simple_yaml_front_matter(items, author, title, tags)
    return _build_full_yaml_front_matter(items, author, title, tags, candidate_tags, source_url, source_type)


# ── 출력 텍스트 빌드 ──────────────────────────────────────────────────────────

def _resolve_output_title(items: list, title_override: str | None) -> str:
    """title_override wins outright. Otherwise choose_output_title(), with
    one exception: if every 조아라-sourced item shares the exact same
    series_title, that's more trustworthy than whatever choose_output_title
    derived (조아라 episode titles don't carry the series name)."""
    stripped_override = str(title_override or '').strip()
    if stripped_override:
        return stripped_override

    title = choose_output_title(items)
    joara_series_titles = [
        str(item.get('series_title') or '').strip()
        for item in items
        if str(item.get('series_title') or '').strip()
        and (
            str(item.get('source_type') or '') == '조아라'
            or str(item.get('series_id') or '').startswith('joara:')
        )
    ]
    if joara_series_titles and len({t.casefold() for t in joara_series_titles}) == 1:
        series_title = joara_series_titles[0]
        # One chapter per file (the normal case now): the title carries the episode -- "<book> 100화" -- so the
        # library, Merge, Dups and the series order can tell the episodes apart. The chapter's own name stays in
        # `subtitle`. A file holding several chapters (old merged output) keeps the plain book title.
        if len(items) == 1:
            try:
                episode = int(items[0].get('episode') or 0)
            except (TypeError, ValueError):
                episode = 0
            if episode > 0:
                return f'{series_title} {episode}화'
        return series_title
    return title


def _build_metadata_preamble(
    author: str, title: str, fandom: str, pairing: list,
    source_type: str | None, source_url: str | None, tags: list, candidate_tags: list,
) -> list[str]:
    metadata = [f'Author: {author}', f'Title: {title}']
    if fandom:
        metadata.append(f'Fandom: {fandom}')
    if pairing:
        metadata.append('Pairing: ' + ' '.join(f'#{p}' for p in pairing))
    if source_type:
        metadata.append(f'Source: {source_type}')
    if source_url:
        metadata.append(f'Link: {source_url}')
    if tags:
        metadata.append('Tags: ' + ' '.join(f'#{tag}' for tag in tags))
    if candidate_tags:
        metadata.append('Candidate tags: ' + ' '.join(f'#{tag}' for tag in candidate_tags))
    return metadata


_DIVIDER_ONLY_RE = re.compile(r'^[\s─\-=*+~·]*$')


def _prepare_chapter_body(raw_body: str) -> str | None:
    """Cleaned chapter body text, or None if it's empty/divider-only after
    cleanup -- such chapters are dropped entirely from the rendered output."""
    body = remove_noise(raw_body).strip()
    # Defensive backstop for Postype's "** Text **N**자 공백 제외" char-count
    # widget: strip_char_count_footer() was only ever called at CRAWL time
    # (core/postype.py's browser-fallback path, native_host.py's extension
    # capture), so any raw/<id>.txt captured before that fix landed still
    # carries the line baked into its own body_blocks -- rebuilding library/
    # from an already-polluted raw file reproduces the same pollution rather
    # than fixing it (devlogs/TODO.md, verified directly against all 128
    # then-affected entries: 109/109 non-consolidated ones had it in raw/
    # itself, not just the derived output.txt). Calling it here, at the one
    # render step every rebuild already passes every chapter body through,
    # fixes existing polluted raw retroactively via a normal rebuild and
    # backstops any future crawl path that forgets to call it -- safe on any
    # input, no-op when the pattern is absent (see its own docstring).
    body = strip_char_count_footer(body)
    if _DIVIDER_ONLY_RE.match(body):
        return None
    # Strip trailing divider lines so the chapter-ending divider doesn't double up
    body = re.sub(r'[\s─\-=*+~·]*$', '', body).rstrip()
    # A real ─ run of divider length surviving anywhere else in the body
    # (e.g. a copy-pasted markdown table separator or transcript rule)
    # would read back as a real chapter boundary to every divider parser
    # in the codebase -- same failure class as the author-decoration
    # bug fixed earlier (see DEVLOG [Cleaning] output_render.py mid-body
    # divider). Cap it below every parser's recognition threshold (20)
    # instead of a heavier escaping scheme -- a library-wide scan found
    # zero real occurrences, so this is a defensive guard, not a fix for
    # an observed symptom.
    return re.sub(r'─{20,}', lambda m: m.group(0)[:19], body)


def _chapter_link_line(idx: int, item: dict) -> str | None:
    url = item.get('url') or ''
    date = item.get('date') or ''
    views = item.get('views') or ''
    if not (url or date or views):
        return None
    parts = [url] if url else []
    if date:
        parts.append(f'date:{date}')
    if views:
        parts.append(f'views:{views}')
    return f'  {idx}. ' + '  '.join(parts)


def _render_chapters(items: list, render_items: list, chapter_gap: str) -> tuple[list[str], list[str]]:
    """Cleans each chapter's body (writing the cleaned text back onto both
    `items`, the caller's originals, and `render_items`, the
    archive-title-adjusted copies actually rendered, since both are read
    elsewhere afterward) and builds (chapter_parts, chapter_links). A
    chapter whose body is empty/divider-only after cleanup is dropped."""
    chapter_links: list[str] = []
    chapter_parts: list[str] = []
    for idx, item in enumerate(render_items, 1):
        body = _prepare_chapter_body(str(item.get('body') or ''))
        if body is None:
            continue
        items[idx - 1]['body'] = body
        item['body'] = body
        link = _chapter_link_line(idx, item)
        if link:
            chapter_links.append(link)
        chapter_parts.append(f'{chapter_heading_for_item(idx, item)}\n\n{body}{chapter_gap}{get_divider()}')
    return chapter_parts, chapter_links


def _build_toc(
    metadata: list[str], chapter_links: list[str], render_items: list, missing_warnings: list,
    include_chapter_links: bool = True,
) -> list[str]:
    toc = metadata[:]
    if chapter_links and include_chapter_links:
        toc += ['', '[chapter links]'] + chapter_links
    toc += ['', '[contents]']
    for idx, item in enumerate(render_items, 1):
        toc.append(chapter_heading_for_item(idx, item))
    if missing_warnings:
        toc += ['', '[missing chapters]'] + [f'- {w}' for w in missing_warnings]
    return toc


def build_output_text(
    items: list, output_path: Path | None = None, title_override: str | None = None,
) -> tuple[str, list]:
    enrich_items_tags(items)
    missing_warnings = check_missing_sequences(items)

    settings = load_settings()
    gap_count = int(settings.get('chapter_gap_blank_lines', 2) or 0)
    chapter_gap = '\n' * max(1, min(gap_count, 6))

    tag_limit = max(1, int(settings.get('tag_limit') or 8))
    cand_limit = max(1, int(settings.get('candidate_tag_limit') or 5))
    tags = collect_tags_for_toc(items)[:tag_limit]
    candidate_tags = collect_candidate_tags_for_toc(items)[:cand_limit]

    author = strip_yaml_quotes(items[0].get('author') or 'Unknown')
    title = _resolve_output_title(items, title_override)
    render_items = items_with_archive_chapter_titles(items, title)
    source_url = next((item.get('url') for item in items if item.get('url')), None)
    source_type = next((item.get('source_type') for item in items if item.get('source_type')), None)
    fandom = collect_fandom_for_toc(items)
    pairing = collect_pairing_for_toc(items)

    metadata = _build_metadata_preamble(author, title, fandom, pairing, source_type, source_url, tags, candidate_tags)
    chapter_parts, chapter_links = _render_chapters(items, render_items, chapter_gap)
    # A text that is being written to a file (output_path given) has no [챕터 링크] section; the in-memory one has it.
    toc = _build_toc(metadata, chapter_links, render_items, missing_warnings, include_chapter_links=not output_path)

    front_matter = build_yaml_front_matter(
        render_items, author=author, title=title,
        tags=tags, candidate_tags=candidate_tags,
        source_url=source_url or "", source_type=source_type or "", settings=settings,
    )

    parts_joined = [front_matter + '\n\n' + '\n'.join(toc) + get_divider()]
    parts_joined.extend(chapter_parts)
    return ''.join(parts_joined), missing_warnings
