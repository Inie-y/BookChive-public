import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from core.body_blocks import text_to_blocks, body_blocks_look_incomplete, MEDIA_MARK_RE
from core.link_card import strip_markers
from core.library_constants import classify_content_kind
from core.text_patterns import BLANK_PLACEHOLDER_RE
from core import book_meta_store, book_text, first_added
from core.published_at import earliest_published_at, front_matter_published_at, normalize_published_at


MD_IMAGE_RE  = re.compile(r'!\[[^\]]*\]\(([^)]+)\)')
HTML_IMG_RE  = re.compile(r'<img\b[^>]*\bsrc=["\']([^"\']+)["\'][^>]*>', re.IGNORECASE)
URL_RE       = re.compile(r'https?://\S+')

# Single-image markers with one path/URL in the capture group
IMAGE_MARK_RE = re.compile(r'\[(?:image|img|gif|video|삽화|움짤|영상):\s*([^\]]+)\]', re.IGNORECASE)
# Gallery: [갤러리: url1 || url2 || ...] — multiple paths separated by ||
GALLERY_MARK_RE = re.compile(r'\[(?:gallery|갤러리):\s*([^\]]+)\]', re.IGNORECASE)

def _iso_from_timestamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def _body_stats(body: str) -> tuple[int, int, int, list[str]]:
    text = str(body or '')
    assets = _body_assets(text)
    # Strip ALL media markers and HTML img tags before counting real characters.
    text_only = MEDIA_MARK_RE.sub('', strip_markers(text))
    text_only = MD_IMAGE_RE.sub('', text_only)
    text_only = HTML_IMG_RE.sub('', text_only).strip()
    char_count = len(text_only)
    word_count = len(re.findall(r'\S+', text_only))
    return char_count, word_count, len(assets), assets


def _body_assets(text: str) -> list[str]:
    assets = []
    seen = set()
    raw = str(text or '')

    # Single-image markers: [삽화: path], [움짤: path], [영상: path]
    for pattern in (IMAGE_MARK_RE, MD_IMAGE_RE, HTML_IMG_RE):
        for match in pattern.finditer(raw):
            src = match.group(1).strip()
            if not src or src in seen:
                continue
            seen.add(src)
            assets.append(src)

    # Gallery markers: [갤러리: path1 || path2 || ...]
    for match in GALLERY_MARK_RE.finditer(raw):
        for part in match.group(1).split('||'):
            src = part.strip()
            if not src or src in seen:
                continue
            seen.add(src)
            assets.append(src)

    return assets


def _crawled_form_fields(response_id: str) -> dict:
    """Date and view count as the crawler saved them (metadata.json), shaped for the Edit form: date as
    YYYY.MM.DD, view_count as an int. Only keys with a real value are returned, so nothing is invented. The user's
    override (typed in that same form) is merged on top by apply_override, so it always wins."""
    out: dict = {}
    data = book_meta_store.read(response_id)
    if data is None:
        return out
    book = data.get("book") if isinstance(data.get("book"), dict) else {}
    iso = earliest_published_at(data.get("chapters")) or normalize_published_at(book.get("published_at"))
    if iso:
        out["date"] = iso[:10].replace("-", ".")
    stats = book.get("stats") if isinstance(book.get("stats"), dict) else {}
    raw_views = book.get("view_count") or stats.get("view_count")
    try:
        views = int(str(raw_views).replace(",", "")) if raw_views else 0
    except (TypeError, ValueError):
        views = 0
    if views:
        out["view_count"] = views
    return out


def load_reader_book_payload(path: Path, response_id: str, override: dict) -> dict:
    """Build the {'book': meta, 'chapters': chapters} payload for a
    non-thread /api/book request: loads the parsed detail, applies saved
    text_patch corrections, computes char/image/content-kind stats and
    source status, and merges the user's override layer.

    Extracted from api/books.py::reader_book() ([Cleaning] TODO — that route
    did path resolution, detail loading, patch application, stats, source
    status, and override merge all inline in one ~54-line branch). Does NOT
    set 'progress' — that reads request-scoped reader state
    (api.shared._book_progress), which stays the caller's responsibility so
    this function has no dependency on reader-state I/O.
    """
    from mobile_reader import load_book_detail, parse_book_header
    from core.library_resolver import resolve_library_path
    from core.overrides import apply_override

    detail = load_book_detail(path, book_id=response_id)
    meta = detail.get('book') or parse_book_header(path)
    chapters = detail.get('chapters') or []

    # text_patch corrections (FixSheet) used to be write-only for regular
    # books -- saved via add_text_patch() but never applied back into the
    # displayed body. chapter=None applies across every chapter (see
    # core/overrides.py::add_text_patch docstring); an int targets that
    # chapter index only.
    patches = override.get('text_patch') or []
    if patches and chapters:
        chapters = [dict(ch) for ch in chapters]
        for p in patches:
            original = str(p.get('original') or '')
            if not original:
                continue
            target_chapter = p.get('chapter')
            targets = chapters if target_chapter is None else (
                [chapters[target_chapter]] if 0 <= target_chapter < len(chapters) else []
            )
            for ch in targets:
                ch['body'] = str(ch.get('body') or '').replace(original, str(p.get('fixed') or ''))

    meta['id'] = response_id
    meta['file_id'] = response_id
    meta['libraryPath'] = resolve_library_path(response_id)
    meta['fileName'] = path.name if path.name == 'output.txt' else meta.get('fileName', path.name)
    meta['chapterCount'] = len(chapters)
    chapter_stats = [_body_stats(str(ch.get('body') or '')) for ch in chapters]
    chapter_chars  = [s[0] for s in chapter_stats]
    chapter_images = [s[2] for s in chapter_stats]
    meta['charCount'] = sum(chapter_chars)
    meta['imageCount'] = sum(chapter_images)
    meta['contentKind'] = classify_content_kind(meta['charCount'], meta['imageCount'])
    meta['chapterChars'] = chapter_chars
    meta['chapterImages'] = chapter_images
    chapter_adult = [bool(ch.get('adult')) for ch in chapters]
    meta['chapterAdult'] = chapter_adult
    if any(chapter_adult):
        meta['adult'] = True
    try:
        from db import get_source_status_map
        _ss = get_source_status_map().get(response_id, {})
        meta['sourceStatus'] = _ss.get('status', '') if _ss else ''
        meta['sourceStatusMsg'] = _ss.get('msg', '') if _ss else ''
    except Exception:
        meta['sourceStatus'] = ''
    for key, value in _crawled_form_fields(response_id).items():
        if not meta.get(key):
            meta[key] = value
    meta = apply_override(meta, override)
    return {'book': meta, 'chapters': chapters, 'series': detail.get('series')}


def _source_platform(meta: dict) -> str:
    _src_raw = meta.get('source')
    source: dict = _src_raw if isinstance(_src_raw, dict) else {}
    text = ' '.join(str(value or '') for value in (
        source.get('platform'),
        source.get('url'),
        meta.get('source_type'),
        meta.get('source_url'),
    )).casefold()
    if 'postype' in text or 'posty.pe' in text:
        return 'postype'
    if 'joara' in text:
        return 'joara'
    if 'dcinside' in text or 'gall.dcinside' in text:
        return 'dcinside'
    if 'twitter.com' in text or '//x.com' in text:
        return 'twitter'
    return str(source.get('platform') or meta.get('source_type') or '')


def _normalise_tags(values: Any) -> list[str]:
    result = []
    seen = set()
    for value in values or []:
        tag = str(value or '').strip().lstrip('#').strip()
        if not tag:
            continue
        key = tag.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(tag)
    return result


def _header_text(path: Path) -> str:
    return book_text.read_doc(path).header


def _header_field(header: str, names: tuple[str, ...]) -> str:
    name_pat = '|'.join(re.escape(name) for name in names)
    for raw in str(header or '').splitlines()[:100]:
        match = re.match(rf'^\s*(?:{name_pat})\s*[:：]\s*(.+?)\s*$', raw, flags=re.IGNORECASE)
        if match:
            return _yaml_scalar_decode(match.group(1))
    return ''


def _header_tags(header: str, names: tuple[str, ...]) -> list[str]:
    value = _header_field(header, names)
    if not value:
        return []
    return _normalise_tags(re.split(r'[\s,，#]+', value))


def _postype_channel_from_url(url: str) -> tuple[str, str]:
    parsed = urlparse(str(url or ''))
    host = parsed.netloc.casefold()
    path = parsed.path or ''
    channel = ''
    if 'postype.com' in host:
        match = re.match(r'^/(?:%40|@)?([^/?#]+)/', path, flags=re.IGNORECASE)
        if match:
            channel = match.group(1).strip()
        elif host.endswith('.postype.com') and host not in ('www.postype.com', 'postype.com'):
            channel = host.split('.', 1)[0]
    if not channel:
        return '', ''
    return channel, f'https://www.postype.com/@{channel}'


def _source_info(path: Path, meta: dict, platform: str, source_url: str) -> dict:
    header = _header_text(path)
    source_type = _header_field(header, ('출처', 'source_type', 'source')) or platform
    link = _header_field(header, ('링크', 'link', 'url', 'source_url')) or source_url
    channel_name, channel_url = _postype_channel_from_url(link)
    original_tags = _normalise_tags(
        list(meta.get('candidateTags') or meta.get('candidate_tags') or [])
        + _header_tags(header, ('후보태그', 'candidate tags', 'candidate_tags', 'tag_candidates'))
    )
    return {
        'platform': platform or source_type,
        'url': link,
        'channel_name': meta.get('channel_name') or channel_name,
        'channel_url': meta.get('channel_url') or channel_url,
        'channel_profile_image': meta.get('channel_profile_image') or meta.get('author_avatar') or '',
        'series_name': meta.get('series') or meta.get('series_name') or meta.get('series_title') or _header_field(header, ('series', 'series_name', '시리즈')),
        'original_tags': original_tags,
        'normalized_tags': _normalise_tags(meta.get('tags') or []),
    }


def _yaml_scalar_decode(value: str) -> str:
    """DECODE a YAML front-matter scalar as read from a file back to a plain
    value (json.loads, else strip surrounding quotes). The inverse,
    organize_helpers/dc_raw_import.py::_yaml_scalar_encode(), serializes a
    Python value TO a YAML-safe scalar for writing. Renamed apart 2026-09-07
    (both were `_yaml_scalar`, opposite directions)."""
    value = str(value or '').strip()
    if not value:
        return ''
    try:
        return str(json.loads(value))
    except Exception:
        return value.strip('"\'')


def _frontmatter_chapters(path: Path) -> list[dict]:
    text = book_text.read(path)
    lines = text.splitlines()
    if not lines or lines[0].strip() != '---':
        return []
    end = None
    for idx in range(1, min(len(lines), 500)):
        if lines[idx].strip() == '---':
            end = idx
            break
    if end is None:
        return []

    chapters = []
    in_chapters = False
    current = None
    for raw in lines[1:end]:
        if raw.strip() == 'chapters:':
            in_chapters = True
            continue
        if in_chapters and raw and not raw.startswith(' '):
            break
        if not in_chapters:
            continue
        m_item = re.match(r'\s*-\s+([A-Za-z0-9_]+):\s*(.*)$', raw)
        if m_item:
            current = {m_item.group(1): _yaml_scalar_decode(m_item.group(2))}
            chapters.append(current)
            continue
        if current is None:
            continue
        m_child = re.match(r'\s+([A-Za-z0-9_]+):\s*(.*)$', raw)
        if m_child:
            current[m_child.group(1)] = _yaml_scalar_decode(m_child.group(2))
    return chapters


def _resolve_created_at(path: Path, meta: dict, updated_at: str) -> str:
    """core.first_added is the stable source of "when was this added". meta['saved_at'] is rewritten to
    the current time on every rebuild/merge/split, so using it made created_at drift to "today"."""
    first_added_ms = first_added.get(path.parent.name)
    if first_added_ms:
        return _iso_from_timestamp(first_added_ms / 1000)
    return meta.get('saved_at') or updated_at


def _resolve_chapter_blocks(chapter_meta: dict, full_yaml: dict, is_single_chapter: bool, body: str) -> list:
    """Prefer pre-computed blocks from raw YAML (chapter-level, or top-level
    for simple single-chapter headers) over re-parsing body -- but only if
    they parse as a real list and don't look like they dropped content."""
    raw_blocks_json = chapter_meta.get('body_blocks') or (
        full_yaml.get('body_blocks') if is_single_chapter else None
    )
    if not raw_blocks_json:
        return text_to_blocks(body)
    try:
        parsed = json.loads(str(raw_blocks_json))
        if isinstance(parsed, list) and not body_blocks_look_incomplete(parsed, body):
            return parsed
    except Exception:
        pass
    return text_to_blocks(body)


def chapter_blocks_for(path: Path, chapters: list) -> dict[int, list]:
    """{chapter number (1-based, the `order` of its metadata row): blocks}, worked out from output.txt exactly the way the
    metadata builder used to store them: the chapter's (or the file's) body_blocks YAML when it parses and is complete,
    else text_to_blocks() of the body."""
    from mobile_reader import parse_front_matter_metadata

    full_yaml = parse_front_matter_metadata(book_text.read(path))
    frontmatter_chapters = _frontmatter_chapters(path)
    is_single_chapter = len(chapters) == 1
    out: dict[int, list] = {}
    for idx, chapter in enumerate(chapters, 1):
        body = getattr(chapter, 'body', '') or ''
        chapter_meta = frontmatter_chapters[idx - 1] if idx - 1 < len(frontmatter_chapters) else {}
        out[idx] = _resolve_chapter_blocks(chapter_meta, full_yaml, is_single_chapter, body)
    return out


def _build_chapter_row(
    path: Path, idx: int, chapter: Any, frontmatter_chapters: list[dict],
    full_yaml: dict, is_single_chapter: bool, source_url: str,
) -> dict:
    """A single chapter_rows entry."""
    title = getattr(chapter, 'title', '') or f'chapter {idx}'
    body = getattr(chapter, 'body', '') or ''
    char_count, word_count, image_count, assets = _body_stats(body)
    chapter_meta = frontmatter_chapters[idx - 1] if idx - 1 < len(frontmatter_chapters) else {}
    row = {
        'id': f'{path.stem}:{idx}',
        'title': title,
        'subtitle': '',
        'order': idx,
        'source_url': chapter_meta.get('source_url') or source_url,
        'content_type': classify_content_kind(char_count, image_count),
        'body_path': path.name,
        'assets': assets,
        'word_count': word_count,
        'char_count': char_count,
        'image_count': image_count,
        'adult': bool(getattr(chapter, 'adult', False)),
        # No 'blocks' here: they are the body again in structured form (97% of metadata.json used to be this). The reader
        # computes them from output.txt when a chapter is opened -- chapter_blocks_for().
    }
    # When the source says the post was written (kept off the row when it
    # did not, so older metadata.json shapes are unchanged).
    published_at = str(chapter_meta.get('published_at') or '').strip()
    if published_at:
        row['published_at'] = published_at
    return row


def _build_chapter_rows(path: Path, chapters: list, frontmatter_chapters: list[dict], full_yaml: dict, source_url: str) -> list[dict]:
    is_single_chapter = len(chapters) == 1
    rows = []
    for idx, chapter in enumerate(chapters, 1):
        row = _build_chapter_row(path, idx, chapter, frontmatter_chapters, full_yaml, is_single_chapter, source_url)
        if row is not None:
            rows.append(row)
    return rows


def _collect_all_images(chapter_rows: list[dict]) -> list[str]:
    all_images: list[str] = []
    seen: set[str] = set()
    for row in chapter_rows:
        for asset in row['assets']:
            if asset not in seen:
                seen.add(asset)
                all_images.append(asset)
    return all_images


def _resolve_book_cover(meta: dict, content_type: str, all_images: list[str]) -> str:
    stored_cover = str(meta.get('cover') or '').strip()
    if stored_cover or content_type != 'image' or not all_images:
        return stored_cover
    # Skip Postype's own "no thumbnail set" placeholder so it never gets
    # stored as if it were a real cover (devlogs/TODO.md [Bug, 원인 확정]) --
    # same filter already applied to the raw cover:/author_avatar: fields
    # (core/postype_http.py), just missing here.
    real_image = next((img for img in all_images if img and not BLANK_PLACEHOLDER_RE.search(str(img))), '')
    return str(real_image or '').strip()


def _resolve_book_author_avatar(meta: dict, full_yaml: dict) -> str:
    return str(
        meta.get('author_avatar')
        or meta.get('authorAvatar')
        or meta.get('channel_profile_image')
        or full_yaml.get('author_avatar')
        or ''
    ).strip()


def _resolve_author_identity_fields(meta: dict, source_info: dict) -> dict:
    return {
        'author_handle': str(meta.get('author_handle') or source_info.get('channel_name') or '').strip(),
        'author_url': str(meta.get('author_url') or source_info.get('channel_url') or '').strip(),
        'author_bio': str(meta.get('author_bio') or '').strip(),
    }


def _resolve_series_fields(meta: dict, source_info: dict) -> dict:
    return {
        'series_id': str(meta.get('series_id') or '').strip(),
        'series_name': str(source_info.get('series_name') or meta.get('series_name') or '').strip(),
    }


def _resolve_extension_fields(meta: dict, full_yaml: dict) -> dict:
    return {
        'stats': dict(full_yaml.get('stats') or meta.get('stats') or {}),
        'platform_raw': {
            **({'site_name': full_yaml['site_name']} if full_yaml.get('site_name') else {}),   # the simple header's line
            **dict(full_yaml.get('platform_raw') or meta.get('platform_raw') or {}),
        },
        'extra': dict(full_yaml.get('extra') or meta.get('extra') or {}),
    }


def _initial_source_url(meta: dict) -> str:
    src = meta.get('source')
    source: dict = src if isinstance(src, dict) else {}
    return source.get('url') or meta.get('source_url') or meta.get('url') or ''


def _resolve_source_url_and_platform(path: Path, meta: dict, platform: str) -> tuple[str, str, dict]:
    """source_info (from the raw file's own header text) can override both
    the source_url guessed from `meta` and the platform detected from it --
    url whenever source_info found one at all, platform only when nothing
    else already identified one."""
    source_url = _initial_source_url(meta)
    source_info = _source_info(path, meta, platform, source_url)
    if source_info.get('url'):
        source_url = source_info['url']
    if source_info.get('platform') and not platform:
        platform = source_info['platform']
    return source_url, platform, source_info


def _published_at_field(path: Path) -> dict:
    """{'published_at': <source's post date>} from the output file's own
    front matter, or {} so metadata.json keeps its old shape when the source
    gave none."""
    head = book_text.read(path)[:20000]
    published = front_matter_published_at(head)
    return {'published_at': published} if published else {}


def build_book_metadata(path: Path, meta: dict, chapters: list) -> dict:
    stat = book_text.stat(path)
    # Read full YAML to get nested extension fields (stats, platform_raw, extra)
    # parse_book_header only returns known flat fields; we need the nested ones too.
    from mobile_reader import parse_front_matter_metadata
    full_yaml = parse_front_matter_metadata(book_text.read(path))
    updated_at = _iso_from_timestamp(stat.st_mtime)
    created_at = _resolve_created_at(path, meta, updated_at)
    frontmatter_chapters = _frontmatter_chapters(path)
    source_url, platform, source_info = _resolve_source_url_and_platform(path, meta, _source_platform(meta))

    chapter_rows = _build_chapter_rows(path, chapters, frontmatter_chapters, full_yaml, source_url)
    total_chars = sum(row['char_count'] for row in chapter_rows)
    total_words = sum(row['word_count'] for row in chapter_rows)
    total_images = sum(row['image_count'] for row in chapter_rows)
    all_images = _collect_all_images(chapter_rows)

    content_type = classify_content_kind(total_chars, total_images)
    book_cover = _resolve_book_cover(meta, content_type, all_images)
    author_avatar = _resolve_book_author_avatar(meta, full_yaml)
    if author_avatar and not source_info.get('channel_profile_image'):
        source_info['channel_profile_image'] = author_avatar
    return {
        'format': 'bookchive-metadata-v2',
        'book': {
            'id': path.name,
            'title': meta.get('title') or path.stem,
            'subtitle': str(meta.get('subtitle') or '').strip(),
            'author': meta.get('author') or 'Unknown',
            'author_avatar': author_avatar,
            **_resolve_author_identity_fields(meta, source_info),
            'source_type': platform,
            'source_url': source_url,
            **_resolve_series_fields(meta, source_info),
            'cover': book_cover,
            'fandom': str(meta.get('fandom') or '').strip(),
            'pairing': list(meta.get('pairing') or []),
            'tags': source_info.get('normalized_tags') or _normalise_tags(meta.get('tags') or []),
            **_resolve_extension_fields(meta, full_yaml),
            **_published_at_field(path),
            'created_at': created_at,
            'updated_at': updated_at,
            'adult': bool(meta.get('adult') or any(row['adult'] for row in chapter_rows)),
            'content_type': content_type,
            'word_count': total_words,
            'char_count': total_chars,
            'image_count': total_images,
            'images': all_images,
        },
        'image_count': total_images,
        'images': all_images,
        'source': source_info,
        'chapters': chapter_rows,
    }


def resolve_file_id_and_chapter(any_id: str) -> tuple[str, int | None]:
    """Resolve `any_id` (a book's own file_id, or a chapter id absorbed
    into another book's canonical during a series merge --
    scripts/consolidate_series.py::_consolidate_entries()) to
    (current_file_id, chapter_index). chapter_index is 0-based, matching
    the reader's own chapter-index convention.

    Returns (any_id, None) unchanged if it already resolves to itself (no
    merge happened) -- and (canonical_id, None) if it WAS absorbed but the
    merge predates chapter-level `source_file_id` tracking (added
    2026-09-02; an older merge's metadata.json chapters have no such field,
    so the exact chapter can't be recovered, only which book it lives in
    now -- see devlogs/TODO.md, the "헤이! 라임!" case this was built for).
    """
    from core.identity import resolve_file_id

    canonical_id = resolve_file_id(any_id)
    if canonical_id == any_id:
        return canonical_id, None

    meta_doc = book_meta_store.read(canonical_id)
    if meta_doc is None:
        return canonical_id, None

    for idx, chapter in enumerate(meta_doc.get("chapters") or []):
        if isinstance(chapter, dict) and chapter.get("source_file_id") == any_id:
            return canonical_id, idx
    return canonical_id, None


# Below _MIN_TEXT_SEARCH_LEN characters, a highlighted passage is common
# enough that "exactly 1 file contains this substring" stops being a
# trustworthy uniqueness signal -- a short phrase coincidentally repeated
# in one other book would silently resolve to the wrong content. Real
# highlights (a saved sentence or more) are comfortably longer than this in
# practice; this is a safety floor, not expected to reject real cases.
_MIN_TEXT_SEARCH_LEN = 10


def resolve_by_exact_text_search(text: str) -> tuple[str, int] | None:
    """Last-resort recovery for a highlight whose source book has no
    absorption record at all (deleted/moved outside a formal merge, or a
    merge predating identity tracking) -- search the library's own
    full-text index (core.library_search.search_library, body scope) for
    the highlight's EXACT saved text. Resolves ONLY when the passage is
    unique enough to identify exactly 1 currently-live FILE; 0 or 2+
    matching files is treated as unresolvable, never guessed at (user's own
    explicit instruction, devlogs/TODO.md 2026-09-02: "일치하는 파일이 1만
    나오면... 2개 이상이면 그냥 건드리지 말고 냅둬" -- resolve only on a
    unique match, otherwise leave it alone).

    search_library()'s body-scope match is plain substring LIKE matching
    (its own docstring: FTS token-prefix matching misses real Korean
    mid-word substrings, so LIKE is authoritative there) -- exactly "does
    this chapter's body contain this literal text", which is what an exact
    highlight match needs, not a fuzzy/tokenized search.
    """
    text = str(text or "").strip()
    if len(text) < _MIN_TEXT_SEARCH_LEN:
        return None

    from core.library_search import search_library
    results = search_library(text, mode="body", limit=25)

    # search_library()'s public return shape is camelCase (bookId/
    # chapterIndex), not the raw `chapters` table column names (file_id/
    # chapter_index) -- confirmed by calling it directly and reading the
    # actual result, not assumed from the SQL SELECT alone.
    by_file: dict[str, int] = {}
    for row in results:
        file_id = row.get("bookId")
        if not file_id or file_id in by_file:
            continue
        chapter_index = row.get("chapterIndex")
        by_file[file_id] = chapter_index if isinstance(chapter_index, int) else 0
    if len(by_file) != 1:
        return None
    return next(iter(by_file.items()))


def persist_discovered_absorption(old_file_id: str, canonical_file_id: str, chapter_index: int) -> None:
    """Record a search-discovered resolution as a real identity absorption
    (core.identity's books/absorbed_books tables) PLUS a per-chapter
    `source_file_id` tag on the canonical's own metadata.json -- so a
    future lookup for the same old_file_id hits the fast, precise
    resolve_file_id_and_chapter() path directly instead of re-running a
    full-text search every time. Best-effort: the identity-table write is
    the important, durable part; a metadata.json write failure is logged,
    not silently swallowed (Anti-Spaghetti Rule 6), and doesn't undo the
    identity linkage already made.
    """
    import uuid as _uuid_mod
    from core.identity import get_uuid_for_file_id, db_register, db_record_absorption

    old_uuid = get_uuid_for_file_id(old_file_id) or str(_uuid_mod.uuid4())
    db_register(old_uuid, old_file_id)
    canonical_uuid = get_uuid_for_file_id(canonical_file_id) or str(_uuid_mod.uuid4())
    db_register(canonical_uuid, canonical_file_id)
    db_record_absorption(old_uuid, canonical_uuid)

    def tag(meta_doc: dict) -> bool:
        chapters = meta_doc.get("chapters") or []
        if 0 <= chapter_index < len(chapters) and isinstance(chapters[chapter_index], dict):
            chapters[chapter_index]["source_file_id"] = old_file_id
            return True
        return False

    try:
        book_meta_store.update(canonical_file_id, tag)
    except Exception as exc:
        import sys
        print(f"[book_metadata] persist_discovered_absorption: stored-facts tag failed for "
              f"{canonical_file_id} (identity link was still recorded): {exc}", file=sys.stderr)


def resolve_and_link_via_exact_text_search(old_file_id: str, text: str) -> tuple[str, int] | None:
    """resolve_by_exact_text_search() + persist_discovered_absorption() in
    one call -- the single entry point api/books.py::reader_book() uses for
    the "search by highlighted text" fallback, so that call site doesn't
    need to know about the identity/metadata.json persistence step at all
    (Anti-Spaghetti Rule 2: API routes orchestrate only)."""
    found = resolve_by_exact_text_search(text)
    if not found:
        return None
    canonical_id, chapter_index = found
    persist_discovered_absorption(old_file_id, canonical_id, chapter_index)
    return canonical_id, chapter_index


def write_book_metadata(path: Path) -> dict:
    """Build the facts of the book whose output.txt is `path` and store them (book_meta_store, keyed by the folder name)."""
    from mobile_reader import parse_book, parse_book_header

    path = Path(path)
    metadata = build_book_metadata(path, parse_book_header(path), parse_book(path))
    book_meta_store.write(path.parent.name, metadata)
    return metadata
