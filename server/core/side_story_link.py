"""Join a side story to its main work through the subtitle (user 2026-11-29).

"영차영차 홍길동" carries the subtitle "달려가라 아무개 外": a side story of "달려가라 아무개" by the same author. The two
titles share nothing and only one of them has a platform series id, so no title or id rule can group them.
Used by core.merge_suggestions; the result is only a suggestion the user confirms.
"""
from __future__ import annotations

import re
import unicodedata

from core.schema import is_unknown_author

# The whole subtitle is "<title of the other work> 外 / 外傳 / 외전 / 번외".
_SIDE_STORY_OF_RE = re.compile(r'^(.+?)\s*(?:外傳|番外|外|외전|번외)$')


def _written_title(text: str) -> str:
    """Spacing and case ignored, a leading [tag] dropped; everything else must match exactly."""
    text = unicodedata.normalize('NFKC', str(text or '')).lower()
    return re.sub(r'\s+', '', re.sub(r'^(?:\s*\[[^\]]*\]\s*)+', '', text))


def _author(book: dict) -> str:
    return str(book.get('author') or '').strip()


def referenced_title(subtitle: str) -> str:
    """The other work's title a side-story subtitle names, or "" when the subtitle is not of that form."""
    match = _SIDE_STORY_OF_RE.match(unicodedata.normalize('NFC', str(subtitle or '')).strip())
    return _written_title(match.group(1)) if match else ''


def link_subtitle_side_stories(groups: dict, loose: list[dict]) -> None:
    """Put each side story and the work its subtitle names (same known author, exact title) into ONE group, in place.

    `groups` is {(author, series_key): [book, ...]}; `loose` are books that may be in no group yet. An existing
    group is kept (a platform series id group first), the others involved move into it; when neither book is in a
    group, a `side:` group is opened. Cross-author anthology groups are never involved."""
    def key_of(book: dict):
        return next((key for key, members in groups.items() if any(m is book for m in members)), None)

    pool = [m for members in groups.values() for m in members] + loose
    by_title: dict[tuple[str, str], dict[int, dict]] = {}
    for book in pool:
        if not is_unknown_author(_author(book)):
            by_title.setdefault((_author(book), _written_title(book.get('title'))), {})[id(book)] = book

    for side in list({id(b): b for b in pool}.values()):
        title = referenced_title(side.get('subtitle'))
        if not title or is_unknown_author(_author(side)):
            continue
        mains = [b for b in by_title.get((_author(side), title), {}).values() if b is not side]
        if not mains:
            continue
        involved = [side, *mains]
        keys = {key for key in map(key_of, involved) if key is not None}
        if any(key[0] == '__anthology__' for key in keys):
            continue
        target = min(keys, key=lambda k: (not k[1].startswith('series_id:'), k)) if keys else (_author(side), f'side:{title}')
        members = groups.get(target, [])
        for key in keys - {target}:
            members.extend(groups.pop(key))
        members.extend(b for b in involved if not any(m is b for m in members))
        groups[target] = members
