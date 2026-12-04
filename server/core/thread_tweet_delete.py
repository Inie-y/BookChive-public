"""Delete a single tweet from within a Twitter/X thread's raw file(s).

Responsibilities:
  - delete_tweet() : remove one tweet (identified by its position in the
    reader's displayed order) from every raw .thread.txt file that holds it

Explicitly NOT here:
  - HTTP routing (api/trash.py)
  - Whole-thread soft-trash (core/trash_ops.py) -- that module moves whole
    files into trash/; this rewrites content *inside* a file in place, a
    different operation
  - Regular-book/chapter logic (core/chapter_delete.py) -- threads have no
    output.txt to splice, and tweets use a different block-boundary
    vocabulary (see core/thread_format.split_thread_blocks) than the
    novel-chapter divider that module splits on
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from core.thread_format import (
    _tweet_block, _tweet_dict_from_block, clean_thread_display_name, split_thread_blocks, thread_collection_title,
)
from core.library_store import write_text_atomic
from core.logs import log_sync_failure

_TWEET_COUNT_LINE_RE = re.compile(r'^(Total tweets|총 트윗):\s*\d+$')
_TWEET_IDS_LINE_RE = re.compile(r'^tweet_ids:\s*\[.*?\]')
_TITLE_LINE_RE = re.compile(r'^(title|Title|제목):\s*(.*?)\s*$')
_DISPLAY_NAME_LINE_RE = re.compile(r'^display_name:\s*(.*?)\s*$')
_TITLE_CUTS = (60, 80)      # how much of the first tweet the capture / the crawl take as the title


@dataclass
class TweetDeleteResult:
    ok: bool
    tweet_id: str = ''
    remaining: int = 0
    message: str = ''
    partial: bool = False


def _title_from(text: str, length: int) -> str:
    return text.replace('\n', ' ')[:length].strip()


def _words(tweet: dict) -> str:
    """What a thread is named after: the post's translation when it has one, else its text."""
    return (tweet.get('translation') or {}).get('text') or tweet['text']


def _replacement_title(front_lines: list[str], deleted: dict, surviving: list[dict]) -> tuple[str, str] | None:
    """(old, new) when the thread is named after the deleted first tweet; None keeps the title (one the user typed, or a
    later tweet was deleted). The new one comes from the first tweet that has text, else the author's name."""
    titles = [m.group(2) for line in front_lines if (m := _TITLE_LINE_RE.match(line))]
    if not titles:
        return None
    old = titles[0].removeprefix('"').removesuffix('"')
    made_from_it = {_title_from(text, n) or '썰' for n in _TITLE_CUTS
                    for text in (deleted['text'], _words(deleted))}
    if old not in made_from_it:
        return None
    for tweet in surviving:
        if new := _title_from(_words(tweet), _TITLE_CUTS[0]):
            return old, new
    names = [m.group(1) for line in front_lines if (m := _DISPLAY_NAME_LINE_RE.match(line))]
    name = clean_thread_display_name(names[0]) if names else ''
    return (old, thread_collection_title(name)) if name else (old, '썰')


def _retitled_line(line: str, titles: tuple[str, str] | None) -> str:
    found = _TITLE_LINE_RE.match(line)
    if not titles or not found or found.group(2).removeprefix('"').removesuffix('"') != titles[0]:
        return line
    return f'title: "{titles[1]}"' if found.group(1) == 'title' else f'{found.group(1)}: {titles[1]}'


def _rewrite_file_without_tweet(path: Path, target_tweet_id: str) -> bool:
    """Remove the block matching target_tweet_id from one raw file, renumber
    the surviving blocks, and update the 총 트윗/tweet_ids front-matter lines.

    Returns True if the file was rewritten (target_tweet_id was actually
    present in its body), False if not (front-matter said it should be but
    the body didn't parse one -- treated as a no-op, not an error).

    Deliberately does NOT go through write_thread_file(): that function
    recomputes root_tweet_id/filename from tweets[0], which would rename the
    file's identity out from under it if the deleted tweet happened to be
    the thread's root tweet. Every other YAML/header field is preserved
    verbatim by only ever touching the lines that can go stale (tweet count,
    tweet_ids list, and a title taken from a deleted first tweet).
    """
    text = path.read_text(encoding='utf-8')
    lines = text.splitlines()

    divider_idx = next((i for i, line in enumerate(lines) if line.startswith('═')), None)
    if divider_idx is None:
        return False
    front_lines = lines[:divider_idx + 1]
    body_section = '\n'.join(lines[divider_idx + 1:])

    tweets = [
        _tweet_dict_from_block(block, i + 1)
        for i, block in enumerate(split_thread_blocks(body_section))
    ]
    surviving = [tw for tw in tweets if tw.get('tweet_id') != target_tweet_id]
    if len(surviving) == len(tweets):
        return False
    first_deleted = tweets[0].get('tweet_id') == target_tweet_id
    titles = _replacement_title(front_lines, tweets[0], surviving) if first_deleted else None

    new_body_lines = ['']
    for i, tw in enumerate(surviving, start=1):
        new_body_lines.append(_tweet_block(i, tw['text'], tw['images'], tw['date'], tw.get('tweet_id', ''),
                                           tw.get('translation'), tw.get('quote')))
        new_body_lines.append('')

    new_ids = [tw.get('tweet_id', '') for tw in surviving if tw.get('tweet_id')]
    new_front_lines = []
    for line in front_lines:
        count_line = _TWEET_COUNT_LINE_RE.match(line)
        if count_line:
            new_front_lines.append(f'{count_line.group(1)}: {len(surviving)}')
        elif _TWEET_IDS_LINE_RE.match(line):
            new_front_lines.append(f'tweet_ids: [{", ".join(new_ids)}]')
        else:
            new_front_lines.append(_retitled_line(line, titles))

    write_text_atomic(path, '\n'.join(new_front_lines + new_body_lines))
    return True


def delete_tweet(book_id: str, tweet_idx: int) -> TweetDeleteResult:
    """Remove the tweet at tweetIdx (the reader's positional index -- see
    mobile_reader.ordered_tweet_ids_for_group) from a thread, hard/irreversibly.

    A ThreadGroup can span more than one raw file (overlapping re-crawls) --
    every file whose tweet_ids front matter includes the target is rewritten,
    since leaving a stale copy in even one file would let the tweet keep
    showing up on the next merge.
    """
    from mobile_reader import resolve_thread_group, ordered_tweet_ids_for_group, _file_tweet_ids

    group = resolve_thread_group(book_id)
    if group is None:
        return TweetDeleteResult(ok=False, message='book not found')

    ordered = ordered_tweet_ids_for_group(group.paths)
    if tweet_idx < 0 or tweet_idx >= len(ordered):
        return TweetDeleteResult(
            ok=False, remaining=len(ordered),
            message=f'tweet index out of range (0–{len(ordered) - 1})' if ordered else 'thread has no tweets',
        )
    if len(ordered) <= 1:
        return TweetDeleteResult(
            ok=False, remaining=len(ordered),
            message='cannot delete the only tweet in a thread -- delete the whole thread instead',
        )

    target_id = ordered[tweet_idx]

    touched = False
    partial = False
    for path in group.paths:
        if target_id not in _file_tweet_ids(path):
            continue
        try:
            if _rewrite_file_without_tweet(path, target_id):
                touched = True
                # This tweet was the file's last one and the group has other
                # files to carry the thread -- drop the now-empty file
                # rather than leaving an empty husk on disk.
                if not _file_tweet_ids(path) and len(group.paths) > 1:
                    path.unlink(missing_ok=True)
        except Exception as exc:
            partial = True
            log_sync_failure(book_id, f'tweet delete rewrite of {path.name}', exc)

    if not touched:
        return TweetDeleteResult(ok=False, message='tweet not found in any raw file')
    if partial:
        return TweetDeleteResult(
            ok=False, tweet_id=target_id, remaining=len(ordered) - 1, partial=True,
            message='delete partially failed -- some copies of this tweet may remain, see logs/purge_failures.log',
        )
    return TweetDeleteResult(ok=True, tweet_id=target_id, remaining=len(ordered) - 1)
