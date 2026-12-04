"""Per-tweet engagement numbers (likes, reposts, replies, views) of a thread file.

Kept in the front matter, not in the tweet blocks: every parser that reads a block would have to learn a new marker line
and one that missed it would print the numbers into the text. Format (only tweets with a number appear, only positive values):

    tweet_stats:
      - id: 1000000000000000001
        like: 525
        view: 45678
"""
from __future__ import annotations

import re
from typing import Any, Iterable

FIELDS = ('like', 'retweet', 'reply', 'view')
LONG_NAMES = {'like': 'like_count', 'retweet': 'retweet_count', 'reply': 'reply_count', 'view': 'view_count'}
_MAX = 10 ** 12

_ITEM_RE = re.compile(r'^  - id:\s*(\d+)\s*$')
_FIELD_RE = re.compile(r'^    (like|retweet|reply|view):\s*(\d+)\s*$')


def _count(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        number = int(float(value.replace(',', '').strip())) if isinstance(value, str) else int(float(value))
    except (TypeError, ValueError, OverflowError):
        return 0
    return number if 0 < number <= _MAX else 0


def clean_tweet_stats(raw: Any) -> dict[str, int]:
    """{'like', 'retweet', 'reply', 'view'} with positive ints only; accepts the extension's `*_count` names too."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, int] = {}
    for field in FIELDS:
        number = _count(raw.get(field) if field in raw else raw.get(LONG_NAMES[field]))
        if number:
            out[field] = number
    return out


def merge_tweet_stats(old: Any, new: Any) -> dict[str, int]:
    """Counts move on between captures: a new non-zero value wins, a missing one keeps the old value."""
    merged = clean_tweet_stats(old)
    merged.update(clean_tweet_stats(new))
    return {field: merged[field] for field in FIELDS if field in merged}


def stats_yaml_lines(tweets: Iterable[dict]) -> list[str]:
    """The `tweet_stats:` block for the tweets that have numbers (none -> no lines)."""
    body: list[str] = []
    for tweet in tweets:
        tweet_id = str(tweet.get('tweet_id') or '')
        stats = clean_tweet_stats(tweet.get('stats'))
        if tweet_id.isdigit() and stats:
            body.append(f'  - id: {tweet_id}')
            body.extend(f'    {field}: {number}' for field, number in stats.items())
    return ['tweet_stats:', *body] if body else []


_LEGACY_ROOT_RE = re.compile(r'^  root_(like|retweet|reply|view)_count:\s*(\d+)\s*$')
_ROOT_ID_RE = re.compile(r'^root_tweet_id:\s*"?(\d+)"?\s*$')


def parse_tweet_stats(text: str) -> dict[str, dict[str, int]]:
    """{tweet_id: stats} from the front matter of a thread file; the body is never read.

    Older files only have the root tweet's `stats: root_like_count ...`; those numbers count for the root tweet
    (a `tweet_stats` entry wins per key)."""
    lines = str(text or '').splitlines()
    if not lines or lines[0].strip() != '---':
        return {}
    out: dict[str, dict[str, int]] = {}
    legacy: dict[str, int] = {}
    root_id = ''
    section = ''
    current: dict[str, int] | None = None
    for line in lines[1:]:
        if line.strip() == '---':
            break
        if line and not line.startswith(' '):
            section = line.rstrip() if line.rstrip() in ('tweet_stats:', 'stats:') else ''
            root = _ROOT_ID_RE.match(line)
            if root:
                root_id = root.group(1)
            continue
        if section == 'tweet_stats:':
            item = _ITEM_RE.match(line)
            if item:
                current = out.setdefault(item.group(1), {})
                continue
            field = _FIELD_RE.match(line)
            if field and current is not None:
                current[field.group(1)] = int(field.group(2))
        elif section == 'stats:':
            old = _LEGACY_ROOT_RE.match(line)
            if old and int(old.group(2)) > 0:
                legacy[old.group(1)] = int(old.group(2))
    if root_id and legacy:
        out[root_id] = merge_tweet_stats(legacy, out.get(root_id))
    return {tweet_id: stats for tweet_id, stats in out.items() if stats}


def root_stats_from_text(text: str, root_tweet_id: str) -> dict[str, int]:
    return parse_tweet_stats(text).get(str(root_tweet_id), {})
