"""
텍스트 파싱 유틸리티 — YAML front matter, 파일명, 헤더 파싱.

text_extractor.py / general_web.py 양쪽에서 공유.
"""

import re
from pathlib import Path

from core.utils import strip_yaml_quotes
from core.archive_format import divider_in_text
from core.translation_provenance import HEADER_KEYS

LEGACY_UNKNOWN_AUTHOR_KO = '\uc791\uac00\ubbf8\uc0c1'

# (meta_key, result_key, strip) -- passthrough fields where a falsy/empty
# value (including an empty list for tags/pairing/etc.) means "not present".
_META_PASSTHROUGH_FIELDS = (
    ('author', 'author', False),
    ('title', 'title', False),
    ('saved_at', 'saved_at', False),
    ('tags', 'tags', False),
    ('candidate_tags', 'candidate_tags', False),
    ('fandom', 'fandom', False),
    ('pairing', 'pairing', False),
    ('series_id', 'series_id', True),
    ('series_name', 'series_name', True),
    ('subtitle', 'subtitle', True),
    ('author_avatar', 'author_avatar', True),
    ('author_handle', 'author_handle', True),
    ('author_url', 'author_url', True),
    ('cover', 'cover', True),
    ('body_blocks', 'body_blocks', False),
    # stats: is a nested object (view_count/comment_count/like_count/...),
    # not a scalar -- strip=False since .strip() would crash on a dict.
    # Added 2026-08-27: parse_front_matter_metadata() already parsed this
    # correctly into the internal `meta` dict (see current_object handling
    # above), but this allowlist silently dropped it before it ever reached
    # a caller -- the exact reason a book's view count never survived a
    # rebuild even after output_render.py was fixed to WRITE the block.
    ('stats', 'stats', False),
    # platform_raw block of a full header, and the flat provenance lines of a simple one (machine translation, episode
    # number): without these entries a rebuild from raw drops them (same trap as stats above).
    ('platform_raw', 'platform_raw', False),
    *((header_key, header_key, True) for header_key, _raw_key in HEADER_KEYS),
)

# (meta_key, result_key) -- unlike the above, False/0 are meaningful values
# here, so only None (field truly absent) is excluded.
_META_PASSTHROUGH_FIELDS_NULLABLE = (
    ('adult', 'adult'),
    ('platform_adult', 'platform_adult'),
)


def _front_matter_body_lines(text, limit):
    """The shared '---' … '---' block scan. Returns the body lines (partial
    -parse hardened: if the closing '---' isn't found within `limit`, still
    return everything up to the cutoff instead of discarding the block --
    see DEVLOG Session 190, 68% of Twitter thread headers lost). None when
    the text doesn't open with a '---' line."""
    lines = str(text or '').splitlines()
    if not lines or lines[0].strip() != '---':
        return None
    limit = min(len(lines), limit)
    for idx in range(1, limit):
        if lines[idx].strip() == '---':
            return lines[1:idx]
    return lines[1:limit]


def _parse_front_matter_body(body_lines):
    """Body lines -> raw meta dict. Scalars via strip_yaml_quotes; an empty
    value opens a list (tags/candidate_tags/pairing/chapters/fandom, filled
    by `  - ` lines) or a nested object (any other key, filled by `  k: v`
    lines). `fandom` is collected as a list here and flattened by the
    caller -- it's a scalar string everywhere downstream."""
    meta = {}
    current_list = None
    current_object = None
    for raw in body_lines:
        if not raw.strip() or raw.lstrip().startswith('#'):
            continue
        if raw.startswith('  - ') and current_list:
            meta.setdefault(current_list, []).append(strip_yaml_quotes(raw[4:].strip()))
            continue
        if raw.startswith('  ') and current_object:
            m_child = re.match(r'\s+([A-Za-z0-9_]+):\s*(.*)$', raw)
            if m_child:
                meta.setdefault(current_object, {})[m_child.group(1)] = strip_yaml_quotes(m_child.group(2))
            continue

        current_list = None
        current_object = None
        m = re.match(r'([A-Za-z0-9_]+):\s*(.*)$', raw)
        if not m:
            continue
        key, value = m.group(1), m.group(2).strip()
        if value != '':
            meta[key] = strip_yaml_quotes(value)
        elif key in ('tags', 'candidate_tags', 'pairing', 'chapters', 'fandom'):
            current_list = key
            meta.setdefault(key, [])
        else:
            current_object = key
            meta.setdefault(key, {})
    return meta


def _project_front_matter_result(meta):
    """Raw meta dict -> the caller-facing result: fandom list flattened,
    only _META_PASSTHROUGH_FIELDS(+_NULLABLE) kept, and url / source_type /
    link_recovery lifted out of a nested `source:` object."""
    if isinstance(meta.get('fandom'), list):
        meta['fandom'] = ', '.join(x for x in meta['fandom'] if x)

    result: dict = {}
    for meta_key, result_key, strip in _META_PASSTHROUGH_FIELDS:
        value = meta.get(meta_key)
        if value:
            result[result_key] = str(value).strip() if strip else value
    for meta_key, result_key in _META_PASSTHROUGH_FIELDS_NULLABLE:
        value = meta.get(meta_key)
        if value is not None:
            result[result_key] = value

    _src_raw = meta.get('source')
    source = _src_raw if isinstance(_src_raw, dict) else {}
    if source.get('url'):
        result['url'] = source.get('url')
    if source.get('platform'):
        result['source_type'] = source.get('platform')
    if source.get('link_recovery'):
        result['link_recovery'] = source.get('link_recovery')
    return result


def parse_front_matter_metadata(text):
    """Best-effort front-matter parse. See _front_matter_body_lines() for the
    partial-parse hardening (DEVLOG Session 190 incident)."""
    body_lines = _front_matter_body_lines(text, 200)
    if body_lines is None:
        return {}
    return _project_front_matter_result(_parse_front_matter_body(body_lines))




def parse_front_matter_chapters(text):
    """Same partial-parse hardening as parse_front_matter_metadata() above —
    a missing closing '---' must not discard chapters already parsed
    cleanly before the cutoff."""
    body_lines = _front_matter_body_lines(text, 300)
    if body_lines is None:
        return []

    chapters = []
    in_chapters = False
    current = None
    for raw in body_lines:
        if re.match(r'^chapters:\s*$', raw):
            in_chapters = True
            current = None
            continue
        if in_chapters and raw and not raw.startswith(' '):
            break
        if not in_chapters:
            continue

        m_item = re.match(r'^\s*-\s+([A-Za-z0-9_]+):\s*(.*)$', raw)
        if m_item:
            current = {m_item.group(1): strip_yaml_quotes(m_item.group(2))}
            chapters.append(current)
            continue

        m_field = re.match(r'^\s+([A-Za-z0-9_]+):\s*(.*)$', raw)
        if m_field and current is not None:
            current[m_field.group(1)] = strip_yaml_quotes(m_field.group(2))

    return chapters




def remove_front_matter(text):
    lines = str(text or '').splitlines()
    if not lines or lines[0].strip() != '---':
        return text
    for idx in range(1, min(len(lines), 300)):
        if lines[idx].strip() == '---':
            return '\n'.join(lines[idx + 1:]).lstrip()
    return text




def _plain_meta_value(value):
    """Strip YAML quotes + up to 3 rounds of nested escaped-quote unwrapping."""
    value = strip_yaml_quotes(str(value or '')).strip()
    for _ in range(3):
        cleaned = value.replace('\\"', '"').strip().strip('"\'').strip()
        if cleaned == value:
            break
        value = cleaned
    return value


def _is_unknown_author_value(value):
    return _plain_meta_value(value) in {'', 'Unknown', 'unknown', LEGACY_UNKNOWN_AUTHOR_KO}


def _is_unknown_title_value(value):
    return _plain_meta_value(value) in {'', 'Untitled', 'untitled', '제목 없음'}


_HEADER_LIST_SPLIT_RE = re.compile(r'[\s,，#]+')


def _hh_author(meta, m):
    if not _is_unknown_author_value(meta.get('author')):
        return
    author = m.group(2).strip()
    meta['author'] = 'Unknown' if _is_unknown_author_value(author) else author


def _hh_title(meta, m):
    if _is_unknown_title_value(meta.get('title')):
        meta['title'] = m.group(2).strip()


def _hh_url(meta, m):
    meta['url'] = m.group(2).strip()


def _hh_list_field(key):
    def handler(meta, m):
        if key not in meta:
            meta[key] = [x for x in _HEADER_LIST_SPLIT_RE.split(m.group(2).strip()) if x]
    return handler


def _hh_fandom(meta, m):
    value = m.group(2).strip().strip('"\'').strip()
    if value:
        meta['fandom'] = value


def _hh_source_type(meta, m):
    meta['source_type'] = m.group(2).strip()


_RENAME_FILE_TRUTHY = ('yes', 'y', 'true', '1', 'ok', '확인', '예')


def _hh_rename_file(meta, m):
    meta['rename_file'] = m.group(2).strip().casefold() in _RENAME_FILE_TRUTHY


def _hh_series_field(key):
    def handler(meta, m):
        if not meta.get(key):
            meta[key] = m.group(2).strip()
    return handler


# (pattern, handler) in priority order -- the first match on a line wins,
# matching the original if/elif/continue chain. Group 2 is always the value.
_HEADER_FIELD_HANDLERS = [
    (re.compile(r'^(작가|author|writer|w\.?)\s*[:：]\s*(.+)$', re.IGNORECASE), _hh_author),
    (re.compile(r'^(제목|title)\s*[:：]\s*(.+)$', re.IGNORECASE), _hh_title),
    (re.compile(r'^(링크|link|url|(?-i:source))\s*[:：]\s*(https?://\S+)\s*$', re.IGNORECASE), _hh_url),
    (re.compile(r'^(태그|tags?)\s*[:：]\s*(.*)$', re.IGNORECASE), _hh_list_field('tags')),
    (re.compile(r'^(후보태그|candidate[_ ]tags?|tag_candidates?)\s*[:：]\s*(.*)$', re.IGNORECASE), _hh_list_field('candidate_tags')),
    (re.compile(r'^(팬덤|fandom)\s*[:：]\s*(.+)$', re.IGNORECASE), _hh_fandom),
    (re.compile(r'^(커플링|pairing)\s*[:：]\s*(.*)$', re.IGNORECASE), _hh_list_field('pairing')),
    # `Source:` is the label written for 출처; the front matter's lowercase `source:` is the URL handled above
    (re.compile(r'^(출처|source_type|(?-i:Source))\s*[:：]\s*(.+)$', re.IGNORECASE), _hh_source_type),
    (re.compile(r'^(파일명정리|파일명\s*정리|rename_file|rename)\s*[:：]\s*(.+)$', re.IGNORECASE), _hh_rename_file),
    (re.compile(r'^(series_id|시리즈id)\s*[:：]\s*(.+)$', re.IGNORECASE), _hh_series_field('series_id')),
    (re.compile(r'^(series_name|시리즈명|시리즈)\s*[:：]\s*(.+)$', re.IGNORECASE), _hh_series_field('series_name')),
]


def metadata_from_text_header(text):
    meta = {}
    meta.update(parse_front_matter_metadata(text))

    if 'author' in meta:
        meta['author'] = (
            'Unknown' if _is_unknown_author_value(meta.get('author'))
            else _plain_meta_value(meta.get('author'))
        )
    if 'title' in meta:
        meta['title'] = _plain_meta_value(meta.get('title'))

    for raw in text.splitlines()[:40]:
        line = raw.strip()
        if not line:
            continue
        for pattern, handler in _HEADER_FIELD_HANDLERS:
            m = pattern.match(line)
            if m:
                handler(meta, m)
                break
    return meta




def _author_from_filename(path):
    """파일명에서 [작가명] 패턴 추출. 없으면 빈 문자열."""
    m = re.match(r'^\[([^\]]+)\]', Path(path).stem)
    return m.group(1) if m else ''




def _title_from_filename(path):
    """파일명에서 작가명 태그 제거 후 제목 추출."""
    stem = Path(path).stem
    # .txt.txt 같은 이중 확장자: Path.stem은 마지막 .txt만 제거하므로 잔여 .txt를 추가로 제거
    while stem.lower().endswith('.txt'):
        stem = stem[:-4]
    stem = re.sub(r'^\[[^\]]+\]\s*', '', stem)
    stem = re.sub(r'\s*\d+~\d+화\s*$', '', stem).strip()
    stem = re.sub(r'\s*\d+화\s*$', '', stem).strip()
    return stem or ''




def metadata_from_filename(path):
    stem = Path(path).stem.strip()
    author = _author_from_filename(path)
    title = _title_from_filename(path)

    if author:
        return {'author': author, 'title': title}

    for sep in [' - ', ' – ', ' — ', ' _ ']:
        if sep in stem:
            left, right = stem.split(sep, 1)
            left = left.strip()
            right = right.strip()
            if 1 <= len(left) <= 50 and right:
                return {'author': left, 'title': right}

    return {'author': '', 'title': title or stem}




def is_messy_text(text):
    """
    구조 없는 원시 텍스트인지 판별한다.
    - YAML front matter 없음
    - '작가:', '제목:' 같은 레이블 없음
    - 첫 줄이 짧은 제목처럼 생김
    """
    if parse_front_matter_metadata(text).get('title'):
        return False
    # 구분선이 있으면 이미 구조화된 파일 — messy로 보지 않음
    if divider_in_text(text):
        return False
    lines = [l.strip() for l in text.splitlines()[:10] if l.strip()]
    if not lines:
        return False
    # 명시적 레이블이 있으면 structured로 봄
    for line in lines:
        if re.match(r'^(작가|author|제목|title|링크|link|url|tags?|태그)\s*[:：]', line, re.IGNORECASE):
            return False
    return True


# ─────────────────────────────────────────────────────────────────────────────

_DATE_VIEWS_PAT = re.compile(
    r'^(\d{4}[.\-]\s*\d{1,2}[.\-]\s*\d{1,2}\.?)\s*(?:조회\s*([\d,]+))?$'
)
_SHORT_NAME_PAT = re.compile(r'^(?:[가-힣]{2,5}|[A-Za-z][A-Za-z0-9 ]{1,29})$')
_PAIRING_PAT = re.compile(
    r'^[가-힣A-Za-z]{2,10}(?:\s+[가-힣A-Za-z]{2,10})+$'
    r'|^[가-힣A-Za-z]{2,10}\s*[xX×&]\s*[가-힣A-Za-z]{2,10}$'
)
_BGM_PAT = re.compile(r'^.{3,50}\s[-–—]\s.{2,50}$')
_BYLINE_PAT = re.compile(r'^(?:w\.|written\s+by)\s*\.?\s*(.+)$', re.IGNORECASE)
_CHAPTER_MARKER_PAT = re.compile(r'^[-_]*\d{1,3}(?:\.\d+)?[-_]*$|^#+$')


def _messy_header_noise(line: str) -> bool:
    line = str(line or '').strip()
    if not line:
        return True
    if line.startswith('*'):
        return True
    if _CHAPTER_MARKER_PAT.match(line):
        return True
    compact = re.sub(r'\s+', '', line)
    if len(compact) >= 6 and len(set(compact)) <= 2:
        return True
    if re.match(r'^(?:링크|link|url)\s*[:：]?\s*https?://', line, re.IGNORECASE):
        return True
    return False


def _find_byline_position(usable: list) -> tuple[str, int | None]:
    """Scan usable lines for a byline marker ('w. name' / 'written by
    name'). Returns (author, byline_pos) -- byline_pos is a position into
    `usable` (not the original line index), or None if no byline was found."""
    for pos, (idx, line) in enumerate(usable):
        m = _BYLINE_PAT.match(line)
        if m:
            return m.group(1).strip(), pos
    return '', None


def _pick_title(usable: list, non_empty: list, byline_pos: int | None) -> tuple[str, int]:
    """Title is the last usable line before the byline, or the first usable
    line if there's no byline. Returns (title, first_idx) -- first_idx is
    the fallback boundary line used when there's no usable title candidate
    at all."""
    title_pool = usable[:byline_pos] if byline_pos is not None else usable
    if not title_pool:
        return '', non_empty[0][0]
    first_idx, first_line = title_pool[-1] if byline_pos is not None else title_pool[0]
    if len(first_line) <= 80 and not _BYLINE_PAT.match(first_line):
        return first_line, first_idx
    return '', first_idx


def _detect_title_and_byline(usable: list, non_empty: list) -> tuple[str, str, set]:
    """Scan `usable` (noise-filtered header lines) for a byline and pick the
    title. Returns (title, author, consumed_indices) -- consumed_indices
    seeds with every noise line up to the title/byline position plus the
    title/byline lines themselves, since none of those belong in the body."""
    author, byline_pos = _find_byline_position(usable)
    title, first_idx = _pick_title(usable, non_empty, byline_pos)

    boundary_idx = usable[min(byline_pos, len(usable) - 1)][0] if byline_pos is not None and usable else first_idx
    consumed_indices = {
        idx for idx, line in non_empty[:30]
        if _messy_header_noise(line) and idx <= boundary_idx
    }
    if title:
        consumed_indices.update(idx for idx, line in usable if line == title)
    if byline_pos is not None:
        consumed_indices.add(usable[byline_pos][0])

    return title, author, consumed_indices


def _compute_body_start_line(lines: list, consumed_indices: set) -> int:
    """Body starts right after the last consumed header line, skipping any
    trailing noise lines (decorative dividers, bare chapter markers) that
    immediately follow it."""
    if not consumed_indices:
        return 0
    body_start = max(consumed_indices) + 1
    while body_start < len(lines) and _messy_header_noise(lines[body_start].strip()):
        body_start += 1
    return body_start


def _match_byline_field(line: str, idx: int, meta: dict, consumed_indices: set) -> bool:
    m = _BYLINE_PAT.match(line)
    if not m:
        return False
    if not meta['author']:
        meta['author'] = m.group(1).strip()
    consumed_indices.add(idx)
    return True


def _match_date_views_field(line: str, idx: int, meta: dict, consumed_indices: set) -> bool:
    m = _DATE_VIEWS_PAT.match(line)
    if not m:
        return False
    if not meta['date']:
        meta['date'] = m.group(1).strip()
    if m.group(2) and not meta['views']:
        meta['views'] = m.group(2).strip()
    consumed_indices.add(idx)
    return True


def _match_bgm_field(line: str, idx: int, meta: dict, consumed_indices: set) -> bool:
    if meta['bgm'] or not _BGM_PAT.match(line) or len(line) > 80:
        return False
    meta['bgm'] = line
    consumed_indices.add(idx)
    return True


def _match_pairing_field(line: str, idx: int, meta: dict, consumed_indices: set) -> bool:
    if not _PAIRING_PAT.match(line) or len(line) > 40:
        return False
    meta['characters'] = line.split()
    consumed_indices.add(idx)
    return True


def _match_author_candidate_field(line: str, idx: int, meta: dict, consumed_indices: set) -> bool:
    if meta['author'] or not _SHORT_NAME_PAT.match(line) or len(line) > 30:
        return False
    if line == meta['title']:
        return False
    meta['author'] = line
    consumed_indices.add(idx)
    return True


# Tried in order, first match wins -- mirrors the original if/elif chain.
_MESSY_HEADER_FIELD_MATCHERS = (
    _match_byline_field,
    _match_date_views_field,
    _match_bgm_field,
    _match_pairing_field,
    _match_author_candidate_field,
)


def parse_messy_header(text):
    """
    구조 없는 원시 텍스트 상단 20줄에서 메타데이터를 휴리스틱으로 추출한다.

    반환값:
        {
            'title': str | '',
            'author': str | '',
            'date': str | '',
            'views': str | '',
            'characters': [str],   # 커플링/등장인물 → 후보 태그
            'bgm': str | '',
            'body_start_line': int,  # 본문이 시작되는 줄 번호 (0-based)
        }
    """
    lines = text.splitlines()
    meta = {
        'title': '', 'author': '', 'date': '', 'views': '',
        'characters': [], 'bgm': '', 'body_start_line': 0,
    }

    non_empty = [(i, l.strip()) for i, l in enumerate(lines) if l.strip()]
    if not non_empty:
        return meta

    usable = [(i, line) for i, line in non_empty[:30] if not _messy_header_noise(line)]
    meta['title'], meta['author'], consumed_indices = _detect_title_and_byline(usable, non_empty)

    header_range = non_empty[:30]
    for idx, line in header_range:
        # Already consumed as the title or byline (see
        # _detect_title_and_byline) -- must not be re-run through the field
        # matchers below, or a title/byline shaped like a date/BGM/pairing
        # line gets miscaptured into that field (devlogs/TODO.md [Bug]).
        if idx in consumed_indices:
            continue

        if _messy_header_noise(line):
            if idx <= max(consumed_indices or {0}):
                consumed_indices.add(idx)
            continue

        if any(matcher(line, idx, meta, consumed_indices) for matcher in _MESSY_HEADER_FIELD_MATCHERS):
            continue

        # 긴 줄(> 50자) 또는 숫자만 있는 줄이 나오면 여기부터 본문
        if len(line) > 50 and idx not in consumed_indices:
            break

    meta['body_start_line'] = _compute_body_start_line(lines, consumed_indices)
    return meta


