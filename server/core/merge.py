"""기존 output 파일 파싱·병합 로직.

text_extractor.py에서 이관됨.
이 모듈이 core/writer.py의 마지막 text_extractor 의존을 제거한다.
"""
from __future__ import annotations

import copy
import html
import json
import re
import threading
from collections.abc import Generator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, parse_qsl, urlencode, urlparse, urlunparse

from core import book_text
from core.archive_format import split_on_divider
from core.translation_provenance import platform_raw_from_header
from core.published_at import front_matter_published_at, with_link_dates
from core.tags import normalize_tags
from core.text_patterns import URL_RE as _URL_RE
from core.text_parse import (
    _author_from_filename,
    _title_from_filename,
    metadata_from_text_header,
    parse_front_matter_chapters,
)
from core.url_utils import is_dc_url, is_joara_viewer_url
from core.adult_policy import chunk_adult, is_postype_platform
from core.title_policy import normalize_episode_number_display
from core.postype_parsing import subtitle_is_body_excerpt
from core.stats import VIEW_COUNT_LABELS

# ── URL 정규화 ────────────────────────────────────────────────────────────────

# Query parameters that never identify a post (share / campaign / referrer tags).
_TRACKING_PARAMS = frozenset({
    'fbclid', 'gclid', 'igshid', 'mc_cid', 'mc_eid', 'ref', 'referrer', 'ref_src', 'spm', 'share', 'si', 'feature',
})


def canonical_lookup_url(url: str) -> str:
    url = str(url or '').strip()
    if not url:
        return ''
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        return url
    # 조아라 viewer는 쿼리 제거 시 모든 회차가 같은 키로 충돌.
    if is_joara_viewer_url(url):
        qs = parse_qs(parsed.query)
        book_code = (qs.get('bookCode') or [''])[0].strip()
        sortno = (qs.get('sortno') or [''])[0].strip()
        if book_code and sortno:
            return f'https://www.joara.com/viewer?bookCode={book_code}&sortno={sortno}'.casefold()
        return url.casefold()
    # DCInside: the post is identified by ?id=<gallery>&no=<post> -- stripping the query turned every
    # post of every gallery into the same key ".../board/view", so after ONE saved post a bulk save
    # skipped all the others as "already saved" (user report 2026-10-15, 180 links, nothing saved).
    if is_dc_url(url) and parsed.path.rstrip('/').endswith('/board/view'):
        qs = parse_qs(parsed.query)
        gall_id = (qs.get('id') or [''])[0].strip()
        post_no = (qs.get('no') or [''])[0].strip()
        if gall_id and post_no:
            return f'{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip("/")}/?id={gall_id}&no={post_no}'.casefold()
    path = parsed.path.rstrip('/')
    # Any other site: keep the query MINUS tracking noise. A blind "drop the query" gave every post
    # of a query-keyed board (?no= / ?logNo= / ?p=) the same key, so one saved post hid all the rest.
    kept = sorted(
        (k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.casefold() not in _TRACKING_PARAMS and not k.casefold().startswith('utm_')
    )
    return urlunparse(parsed._replace(path=path, query=urlencode(kept), fragment='')).casefold()


def normalized_match_text(text: str) -> str:
    text = html.unescape(str(text or '')).casefold()
    text = re.sub(r'https?://\S+', ' ', text)
    text = re.sub(r'[^0-9a-z가-힣]+', '', text)
    return text


def _decode_body_blocks(value: Any) -> list | None:
    if isinstance(value, list):
        return value
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value:
        return None
    try:
        parsed = json.loads(value)
    except Exception:
        return None
    return parsed if isinstance(parsed, list) else None


# ── 기존 output 파싱 ──────────────────────────────────────────────────────────

_parse_cache: dict[str, tuple[float, list]] = {}
_parse_cache_lock = threading.Lock()

_SMC_RE = re.compile(r'(?:[\s\-_]+(?:상|중|하)|(?:上|中|下))\d*(?:편|권|부)?\s*$', re.IGNORECASE)


def _header_tags_and_global_url(header_meta: dict, toc_text: str) -> tuple[list[str], str]:
    m_tags = re.search(r'(?m)^(?:Tags|태그):[ \t]*(.+)$', toc_text)
    tags = normalize_tags(re.split(r'\s+', m_tags.group(1))) if m_tags else []

    # header_meta['url'] comes from the preamble `링크: URL` line parsed by
    # metadata_from_text_header. Also check YAML source: "URL" (string) directly,
    # since parse_front_matter_metadata discards string source fields.
    m_yaml_src = re.search(r'(?m)^source:\s*["\']?(https?://\S+?)["\'\ \t]*$', toc_text)
    global_url = (
        header_meta.get('url') or header_meta.get('source_url')
        or (m_yaml_src.group(1) if m_yaml_src else '')
    ).strip()
    return tags, global_url


def _existing_header_fields(header_meta: dict, toc_text: str, path: Path) -> dict:
    """Defaults/fallbacks for every file-level (as opposed to per-chapter)
    field parse_existing_output needs, plus the global tag list and
    fallback source URL -- all derived from the same header_meta/toc_text."""
    tags, global_url = _header_tags_and_global_url(header_meta, toc_text)
    stats = header_meta.get('stats') or {}

    return {
        'author': header_meta.get('author') or _author_from_filename(path) or 'Unknown',
        'title': normalize_episode_number_display(
            header_meta.get('title') or _title_from_filename(path)
        ),
        'source_type': header_meta.get('source_type') or '',
        'published_at': front_matter_published_at(toc_text),
        'series_id': header_meta.get('series_id') or '',
        'subtitle': header_meta.get('subtitle') or '',
        # series_name from YAML is the true series title (separate from episode
        # title). Used for chunk series_title so base_output_filename picks the
        # right filename.
        'series_name': header_meta.get('series_name') or '',
        'author_avatar': header_meta.get('author_avatar') or '',
        'author_handle': header_meta.get('author_handle') or '',
        'author_url': header_meta.get('author_url') or '',
        # Postype platform adult signal (the whole Postype verdict, see
        # core/adult_policy.py) -- stored as a YAML string ('true'/'false');
        # missing means a raw written before 2026-07-30 with no platform
        # signal recorded, treated as False (not True).
        'platform_adult': str(header_meta.get('platform_adult') or '').strip().lower() == 'true',
        # The stored verdict of a non-Postype raw file (a manual upload's Adult box, Joara's API flag); a rebuild
        # re-reads it, nothing re-derives it from the text (core/adult_policy.py).
        'adult': str(header_meta.get('adult') or '').strip().lower() == 'true',
        'cover': header_meta.get('cover') or '',
        'provenance': platform_raw_from_header(header_meta),
        'body_blocks': _decode_body_blocks(header_meta.get('body_blocks')),
        'tags': tags,
        'global_url': global_url,
        # File-level engagement stats (core.output_render's `stats:` block),
        # used only as a single-chapter fallback -- see
        # _apply_single_chapter_view_count_fallback() below. A multi-chapter
        # file's own per-chapter view_count already round-trips correctly
        # via chapter_meta/_chapter_meta_fields(), independent of this.
        'view_count': str(stats.get('view_count') or '').strip(),
    }


def _parse_chapter_heading(part: str) -> tuple[str, str, str] | None:
    """Match a chapter's leading heading line against the "N. 제목" format,
    falling back to the legacy "N화 - 제목" (em/en-dash) format. Returns
    (heading_no, title, body) or None if neither format matches."""
    m = re.match(r'\d+(?:화)?\.\s*(.*?)\n\n?(.*)$', part, flags=re.DOTALL)
    if m:
        heading_no = m.group(0).split('.', 1)[0].replace('화', '').strip()
        title = normalize_episode_number_display(m.group(1).strip())
        body = (m.group(2) or '').strip()
        return heading_no, title, body

    m = re.match(r'(?P<heading>\d+\s*화\s*[-–—]\s*.+?)\n\n?(?P<body>.*)$', part, flags=re.DOTALL)
    if not m:
        return None
    hm = re.match(r'\s*(\d+)', m.group('heading'))
    heading_no = hm.group(1) if hm else ''
    title = normalize_episode_number_display(m.group('heading').strip())
    body = (m.group('body') or '').strip()
    return heading_no, title, body


def _consume_chapter_header_lines(body: str) -> tuple[str, dict]:
    """Strip up to 8 leading url:/date:/views:/tags: lines from a chapter's
    body (crawl-time metadata some site adapters embed inline), returning
    the remaining body and whatever of {url, date, views} was found."""
    body_lines = body.splitlines()
    found: dict = {}
    consumed = 0
    for raw in body_lines[:8]:
        line = raw.strip()
        if not line:
            consumed += 1
            continue
        m_url = re.match(r'^(?:원문\s*링크|원문|링크|source_url|url|link)\s*[:：]\s*(https?://\S+)\s*$', line, re.IGNORECASE)
        m_date = re.match(r'^(?:날짜|date|published_at)\s*[:：]\s*(.+)$', line, re.IGNORECASE)
        m_views = re.match(rf'^(?:{VIEW_COUNT_LABELS})\s*[:：]\s*(.+)$', line, re.IGNORECASE)
        m_tags2 = re.match(r'^(?:후보태그|candidate[_ ]tags?|태그|tags?)\s*[:：]\s*(.*)$', line, re.IGNORECASE)
        if m_url:
            found['url'] = m_url.group(1).strip()
        elif m_date:
            found['date'] = m_date.group(1).strip()
        elif m_views:
            found['views'] = m_views.group(1).strip()
        elif m_tags2:
            pass
        else:
            break
        consumed += 1
    remaining = '\n'.join(body_lines[consumed:]).strip() if consumed else body
    return remaining, found


def _apply_joara_title_massaging(item: dict, heading_no: str, header: dict) -> None:
    """조아라 특이사항: bare-digit headings ("12. 제목") get their number
    re-prefixed if normalize_episode_number_display stripped it, and
    series_title is set from the file-level title (episode titles on 조아라
    don't carry the series name the way YAML series_name usually does)."""
    title = item['title']
    if heading_no.isdigit() and not re.match(r'^\d+(?:\.\d+)?\.\s+', title):
        title = f'{heading_no}. {title}'
        item['title'] = title
        item['raw_title'] = title
    if header['title']:
        item['series_title'] = header['title']


def _revalidate_subtitle(subtitle: str, body: str) -> str:
    """Re-validate a carried-forward subtitle against THIS chunk's own body
    every time an existing output.txt/raw.txt is reparsed (i.e. every
    rebuild/consolidate, not just fresh crawls) -- otherwise a subtitle
    that once slipped through as a Postype auto-excerpt (see
    core.postype.chunk_from_postype_link's own guard, which only runs at
    fresh-crawl time) gets faithfully copied forward forever with no
    chance to self-heal. Same policy, applied at a second point."""
    if subtitle and subtitle_is_body_excerpt(subtitle, body):
        return ''
    return subtitle


def _first_chunk_only_fields(header: dict, is_first_chunk: bool) -> dict:
    """tags/author_avatar/author_handle/author_url/cover only carry forward
    onto the first chunk of a multi-chapter file -- later chunks share the
    same author/series but shouldn't repeat these per-chunk."""
    if not is_first_chunk:
        return {'tags': [], 'author_avatar': '', 'author_handle': '', 'author_url': '', 'cover': ''}
    fields: dict = {
        'tags': header['tags'],
        'author_avatar': header['author_avatar'],
        'author_handle': header['author_handle'],
        'author_url': header['author_url'],
        'cover': header['cover'],
    }
    if header['provenance']:                  # machine-translation / episode-number lines, see core.translation_provenance
        fields['platform_raw'] = dict(header['provenance'])
    return fields


def _optional_chunk_fields(date: str, views: str, meta: dict) -> dict:
    """date/views/body_blocks are only set when actually present --
    unlike the header-derived fields above, these have no default value, so
    the item dict simply omits the key rather than storing '' or None."""
    fields: dict = {}
    if date:
        fields['date'] = date
    if views:
        fields['views'] = views
    body_blocks = _decode_body_blocks(meta.get('body_blocks'))
    if body_blocks is not None:
        fields['body_blocks'] = body_blocks
    return fields


def _build_chunk_item(
    title: str, body: str, heading_no: str, header: dict, meta: dict,
    url: str, date: str, views: str, is_first_chunk: bool, order: int,
) -> dict:
    item: dict = {
        'title': title,
        'raw_title': title,
        'body': body,
        'adult': chunk_adult(
            postype=is_postype_platform(header['source_type'], url),
            platform_adult=header['platform_adult'],
            stored=header['adult'],
        ),
        'platform_adult': header['platform_adult'],
        'order': order,
        'author': header['author'],
        'url': url,
        'source_type': header['source_type'],
        'series_title': header['series_name'],  # YAML series_name, not episode title
        'series_id': header['series_id'],
        'subtitle': _revalidate_subtitle(header['subtitle'], body),
        **_first_chunk_only_fields(header, is_first_chunk),
    }
    if header['source_type'] == '조아라':
        _apply_joara_title_massaging(item, heading_no, header)
    item.update(_optional_chunk_fields(date, views, meta))
    return item


def _apply_single_chapter_title_override(chunks: list[dict], header: dict) -> None:
    """When there's exactly one chapter, the file-level title is usually more
    trustworthy than whatever the chapter heading regex extracted (a lone
    chapter's own "title" is often just noise) -- override unless the
    chunk's title clearly carries information the file title lacks (a
    상/중/하 volume marker the file title doesn't have)."""
    existing_title = header['title']
    if len(chunks) != 1 or not existing_title or re.search(r'[,，]\s*$', existing_title):
        return
    chunk_title = chunks[0].get('title') or ''
    same_as_file = normalized_match_text(chunk_title) == normalized_match_text(existing_title)
    chunk_has_smc = bool(_SMC_RE.search(chunk_title))
    existing_has_smc = bool(_SMC_RE.search(existing_title))
    should_override = not chunk_title or (same_as_file and not (chunk_has_smc and not existing_has_smc))
    if should_override:
        chunks[0]['title'] = existing_title
        chunks[0]['raw_title'] = existing_title


def _chapter_meta_fields(meta: dict, global_url: str) -> tuple[str, str, str]:
    url = (meta.get('source_url') or meta.get('url') or '').strip() or global_url
    date = (meta.get('published_at') or meta.get('date') or '').strip()
    views = (meta.get('view_count') or meta.get('views') or '').strip()
    return url, date, views


def _parse_one_chapter(part: str, chapter_meta: list[dict], header: dict, order: int) -> dict | None:
    """Parse one divider-separated part into a chunk item, or None if it
    isn't a real chapter (no heading match, or empty after header-line
    stripping)."""
    heading = _parse_chapter_heading(part)
    if heading is None:
        return None
    heading_no, title, body = heading

    meta = chapter_meta[order - 1] if order - 1 < len(chapter_meta) else {}
    url, date, views = _chapter_meta_fields(meta, header['global_url'])

    body, found = _consume_chapter_header_lines(body)
    url = found.get('url', url)
    date = found.get('date', date)
    views = found.get('views', views)
    if not body:
        return None

    return _build_chunk_item(
        title, body, heading_no, header, meta, url, date, views,
        is_first_chunk=(order == 1), order=order,
    )


def _apply_single_chapter_body_blocks_fallback(chunks: list[dict], header: dict) -> None:
    if len(chunks) == 1 and header['body_blocks'] is not None and not chunks[0].get('body_blocks'):
        chunks[0]['body_blocks'] = header['body_blocks']


def _apply_single_chapter_view_count_fallback(chunks: list[dict], header: dict) -> None:
    """A single-chapter file's engagement stats live in the file-level
    `stats:` block (core.output_render._full_yaml_engagement_stats_lines()),
    not a per-chapter `chapters:` entry -- there's only one chapter, so the
    book-level sum IS that chapter's own count. Multi-chapter files don't
    need this: each chapter's own view_count already round-trips via
    chapter_meta/_chapter_meta_fields(), independent of this fallback.
    Real bug fixed 2026-08-27: without this, a book's view count vanished
    on the very next plain rebuild after being correctly written, since
    nothing threaded the file-level stats: block into the parsed chunk."""
    if len(chunks) == 1 and header['view_count'] and not chunks[0].get('views') and not chunks[0].get('view_count'):
        chunks[0]['views'] = header['view_count']


def _apply_single_chapter_date_fallback(chunks: list[dict], header: dict) -> None:
    """A single-chapter file's post date can live only in the file-level
    `published_at:` front matter (not a per-chapter entry) -- same shape of
    gap as the view-count fallback above."""
    if len(chunks) == 1 and header['published_at'] and not chunks[0].get('date'):
        chunks[0]['date'] = header['published_at']


def _parse_existing_output_uncached(path: Path) -> list[dict]:
    text = book_text.read(path)
    if not text:
        return []

    if book_text.library_id(path):             # a built book: its chapters are stored apart
        doc = book_text.read_doc(path)
        toc_text, sections = doc.header, [chapter.section for chapter in doc.chapters]
    else:                                      # a raw file: one text, cut here
        toc_text, *sections = split_on_divider(text)
    header_meta = metadata_from_text_header(toc_text)
    header = _existing_header_fields(header_meta, toc_text, path)
    chapter_meta = with_link_dates(parse_front_matter_chapters(toc_text), toc_text)

    chunks: list[dict] = []
    for part in sections:
        part = part.strip()
        if not part:
            continue
        item = _parse_one_chapter(part, chapter_meta, header, order=len(chunks) + 1)
        if item is not None:
            chunks.append(item)

    _apply_single_chapter_title_override(chunks, header)
    _apply_single_chapter_body_blocks_fallback(chunks, header)
    _apply_single_chapter_view_count_fallback(chunks, header)
    _apply_single_chapter_date_fallback(chunks, header)

    return chunks


def parse_existing_output(path: Path | str) -> list[dict]:
    """기존 output txt를 읽어 chunks 비슷한 구조로 복원. mtime 기반 캐시."""
    path = Path(path)
    try:
        mtime = book_text.stat(path).st_mtime
    except OSError:
        return []
    key = str(path)
    with _parse_cache_lock:
        entry = _parse_cache.get(key)
        if entry and entry[0] == mtime:
            return copy.deepcopy(entry[1])

    chunks = _parse_existing_output_uncached(path)

    with _parse_cache_lock:
        _parse_cache[key] = (mtime, copy.deepcopy(chunks))
    return chunks


# ── 기존 output lookup 빌더 ────────────────────────────────────────────────────
# text_extractor.py에서 이관. 순환 import 없음.

_LOOKUP_URL_KEYS = {
    'url', 'href', 'link', 'source', 'source_url', 'canonical_url',
    'original_url', 'page_url', 'viewer_url',
}
_LOOKUP_CONTAINER_KEYS = {'book', 'chapter', 'chapters', 'item', 'items', 'source', 'sources'}


def output_lookup_key(author: str | None, title: str | None) -> str:
    from core.title_policy import normalize_episode_number_display, strip_adult_for_compare
    author = re.sub(r'\s+', ' ', str(author or '')).strip().casefold()
    title = normalize_episode_number_display(strip_adult_for_compare(title or ''))
    title = re.sub(r'\s+', ' ', title).strip().casefold()
    if not author or not title:
        return ''
    return f'{author}\0{title}'


def _lookup_add_url(lookup: dict, url: str) -> None:
    if not url:
        return
    for match in _URL_RE.findall(str(url)):
        key = canonical_lookup_url(re.sub(r'[\s)\],.;]+$', '', match))
        if key:
            lookup['urls'].add(key)


def _lookup_add_author_title(lookup: dict, author: str | None, title: str | None) -> None:
    key = output_lookup_key(author, title)
    if key:
        lookup['author_titles'].add(key)


def _iter_lookup_url_values(value: Any) -> Generator[str, None, None]:
    if isinstance(value, str):
        if '://' in value:
            yield value
        return
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key or '').casefold()
            if (
                key_text in _LOOKUP_URL_KEYS
                or key_text in _LOOKUP_CONTAINER_KEYS
                or key_text.endswith('_url')
            ):
                yield from _iter_lookup_url_values(child)
        return
    if isinstance(value, (list, tuple)):
        for child in value:
            yield from _iter_lookup_url_values(child)


def _populate_lookup_from_library_index(lookup: dict) -> None:
    try:
        from core.library_index import load_library_index
        items = load_library_index()
    except Exception:
        return
    for item in items:
        if not isinstance(item, dict):
            continue
        _lookup_add_author_title(lookup, item.get('author'), item.get('title'))
        for value in _iter_lookup_url_values(item):
            _lookup_add_url(lookup, value)


def _populate_lookup_from_library_metadata(lookup: dict) -> None:
    try:
        from core.library_store import scan_library_entities
        entities = scan_library_entities()
    except Exception:
        return
    from core import book_meta_store
    for entity in entities:
        data = book_meta_store.read(entity.id)
        if not data:
            continue
        _book_raw = data.get('book')
        book: dict = _book_raw if isinstance(_book_raw, dict) else {}
        _lookup_add_author_title(lookup, book.get('author'), book.get('title'))
        for value in _iter_lookup_url_values(data):
            _lookup_add_url(lookup, value)


def build_existing_output_lookup() -> dict:
    from core.done_index import load_done_index
    lookup: dict = {'urls': set(), 'author_titles': set()}
    done_urls = load_done_index()
    if done_urls:
        lookup['urls'].update(done_urls)
    _populate_lookup_from_library_index(lookup)
    if not lookup['urls'] or not lookup['author_titles']:
        _populate_lookup_from_library_metadata(lookup)
    return lookup


def existing_output_match_for_link(url: str, lookup: dict, postype_info: dict | None = None) -> str:
    if not lookup:
        return ''
    url_key = canonical_lookup_url(url)
    if url_key and url_key in lookup.get('urls', set()):
        return '링크'
    if postype_info:
        resolved_key = canonical_lookup_url(str(postype_info.get('url') or ''))
        if resolved_key and resolved_key in lookup.get('urls', set()):
            return '링크'
        title_key = output_lookup_key(str(postype_info.get('author') or ''), str(postype_info.get('display_title') or ''))
        if title_key and title_key in lookup.get('author_titles', set()):
            return f'{postype_info.get("author") or "Unknown"} / {postype_info.get("display_title") or "Untitled"}'
    return ''


def cleanup_duplicate_chapters(path: Path | str) -> tuple:
    """Remove duplicate chapters from an output file.

    Returns (was_changed: bool, n_removed: int, error: str | None)
    """
    from core.cluster import deduplicate_chunks
    from core.output import backup_existing_file, sort_items_for_output
    from core.output_render import build_output_text

    path = Path(path)
    chunks = parse_existing_output(path)
    if not chunks:
        return False, 0, 'Could not parse chapters.'

    deduped = deduplicate_chunks(chunks)
    n_removed = len(chunks) - len(deduped)
    if n_removed == 0:
        return False, 0, None

    backup_existing_file(path)
    for i, item in enumerate(deduped, 1):
        item['order'] = item.get('order') or i
    result_text, _ = build_output_text(sort_items_for_output(deduped), output_path=path)
    book_text.write(path, result_text)
    return True, n_removed, None
