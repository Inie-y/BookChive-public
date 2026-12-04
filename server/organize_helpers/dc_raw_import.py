"""Formatting of saved text, kept from the private module. Nothing here fetches a page."""
from __future__ import annotations

from pathlib import Path

import re as _re

from core.utils import safe_filename, strip_yaml_quotes

_RAW_FILENAME_RE = _re.compile(
    r'^(.+?)(?:\([^)]*\))*\s*\+?-+\+?\s*[Ww]\.\s*(.+?)\.txt$',
    _re.IGNORECASE,
)


_RAW_BRACKET_FILENAME_RE = _re.compile(r'^\[([^\]]+)\]\s*(.+?)\.txt$', _re.IGNORECASE)


_RAW_AUTHOR_SUFFIX_RE = _re.compile(r'^(.+?)\s*[-+]\s*[Ww]\.\s*(.+?)\.txt$', _re.IGNORECASE)


_RAW_HEADER_FIELD_RE = _re.compile(
    r'^\s*(작가|author|writer|w\.|제목|title|출처|source|source_type|링크|link|url|source_url|태그|tags?|후보태그|candidate[_ ]tags?|tag_candidates|팬덤|fandom|커플링|pairing|adult|성인)\s*[:：]\s*(.*?)\s*$',
    _re.IGNORECASE,
)


def _raw_tags(value) -> list[str]:
    if isinstance(value, (list, tuple, set)):
        parts = value
    else:
        parts = _re.split(r'[\s,，]+', str(value or '').strip())
    tags = []
    for part in parts:
        tag = strip_yaml_quotes(str(part or '')).strip().lstrip('#')
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def _raw_bool(value) -> bool:
    return str(value or '').strip().casefold() in {'1', 'true', 'yes', 'y', 'adult', '성인', '19', '19+'}


def _raw_source_platform(value, url: str = '') -> str:
    src = strip_yaml_quotes(str(value or '')).strip().lower()
    link = str(url or '').lower()
    if 'postype' in src or 'postype.com' in link:
        return 'postype'
    if src in {'markdown', 'md'}:
        return 'markdown'
    if src in {'image', 'images'}:
        return 'image'
    return src or 'raw'


def _raw_title_author_from_path(path: Path, text: str = '') -> tuple[str, str]:
    name = path.name
    title = ''
    author = ''
    m = _RAW_FILENAME_RE.match(name) or _RAW_AUTHOR_SUFFIX_RE.match(name)
    if m:
        title = m.group(1).strip()
        author = m.group(2).strip()
    else:
        m = _RAW_BRACKET_FILENAME_RE.match(name)
        if m:
            author = m.group(1).strip()
            title = m.group(2).strip()
        else:
            title = path.stem.strip()
            author = 'Unknown'

    for raw in str(text or '').splitlines()[:30]:
        fm = _RAW_HEADER_FIELD_RE.match(raw)
        if not fm:
            continue
        key = fm.group(1).strip().casefold()
        value = strip_yaml_quotes(fm.group(2)).strip()
        if key in {'title', '제목'}:
            title = value or title
        elif key in {'author', 'writer', 'w.', '작가'}:
            author = value or author
    return strip_yaml_quotes(title).strip(), strip_yaml_quotes(author).strip()


def _raw_metadata_from_text(path: Path, text: str = '') -> dict:
    title, author = _raw_title_author_from_path(path, text)
    meta = {
        'title': title,
        'author': author or 'Unknown',
        'source_type': 'raw',
        'source_url': '',
        'tags': [],
        'candidate_tags': [],
        'fandom': '',
        'pairing': [],
        'adult': False,
    }
    for raw in str(text or '').splitlines()[:80]:
        line = raw.strip()
        if not line:
            if meta.get('_seen_header'):
                break
            continue
        m = _RAW_HEADER_FIELD_RE.match(line)
        if not m:
            if meta.get('_seen_header'):
                break
            continue
        meta['_seen_header'] = True
        key = m.group(1).strip().casefold()
        value = strip_yaml_quotes(m.group(2)).strip()
        if key in {'제목', 'title'}:
            meta['title'] = value or meta['title']
        elif key in {'작가', 'author', 'writer', 'w.'}:
            meta['author'] = value or meta['author']
        elif key in {'출처', 'source', 'source_type'}:
            meta['source_type'] = value or meta['source_type']
        elif key in {'링크', 'link', 'url', 'source_url'}:
            meta['source_url'] = value or meta['source_url']
        elif key in {'태그', 'tag', 'tags'}:
            meta['tags'] = _raw_tags(value)
        elif key in {'후보태그', 'candidate tags', 'candidate_tags', 'candidate_tag', 'tag_candidates'}:
            meta['candidate_tags'] = _raw_tags(value)
        elif key in {'팬덤', 'fandom'}:
            meta['fandom'] = value
        elif key in {'커플링', 'pairing'}:
            meta['pairing'] = _raw_tags(value)
        elif key in {'adult', '성인'}:
            meta['adult'] = _raw_bool(value)
    meta.pop('_seen_header', None)
    meta['source_type'] = _raw_source_platform(meta.get('source_type') or '', str(meta.get('source_url') or ''))
    return meta
