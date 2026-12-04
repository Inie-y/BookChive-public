"""How much of a thread is already saved, judged per TWEET.

A thread is captured from whatever the page shows (the user may start on a middle tweet, a scan may stop early, one
thread may sit in two files), so the first tweet says nothing about how far it got. Compare the scanned tweet ids with
the `tweet_ids` of every saved thread file instead. Only each file's front matter is read.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

_IDS_RE = re.compile(r'^tweet_ids:\s*\[(.*)\]\s*$')
_TITLE_RE = re.compile(r'^title:\s*"?(.*?)"?\s*$')
_FILE_ID_RE = re.compile(r'^file_id:\s*"?(.*?)"?\s*$')


def _header(path: Path) -> tuple[set[str], str, str]:
    """(tweet ids, title, file id) from the front matter; empty values for a file that is not a thread file."""
    ids: set[str] = set()
    title = file_id = ''
    try:
        with open(path, encoding='utf-8', errors='replace') as handle:
            if handle.readline().strip() != '---':
                return set(), '', ''
            for raw in handle:
                line = raw.rstrip('\r\n')
                if line.strip() == '---':
                    break
                found = _IDS_RE.match(line)
                if found:
                    ids = {part.strip() for part in found.group(1).split(',') if part.strip().isdigit()}
                elif not title and (found := _TITLE_RE.match(line)):
                    title = found.group(1)
                elif not file_id and (found := _FILE_ID_RE.match(line)):
                    file_id = found.group(1)
    except OSError:
        return set(), '', ''
    return ids, title, file_id


def thread_progress(raw_dir: Path, scanned_ids: Iterable[Any]) -> dict[str, Any]:
    """{exists, scanned, saved, new, saved_prefix, files, title, file_id} for the tweet ids just scanned.

    saved = scanned tweets already in some saved thread file (files are added up); new = the rest;
    saved_prefix = how many scanned tweets, from the oldest, are saved before the first one that is not.
    """
    scanned = sorted({str(i) for i in scanned_ids if str(i).isdigit()}, key=int)
    result: dict[str, Any] = {
        'exists': False, 'scanned': len(scanned), 'saved': 0, 'new': len(scanned),
        'saved_prefix': 0, 'files': [], 'title': '', 'file_id': '',
    }
    if not scanned:
        return result
    wanted = set(scanned)
    stored: set[str] = set()
    best_key: tuple[int, float] = (0, 0.0)
    for path in sorted(Path(raw_dir).glob('*.thread.txt')):
        ids, title, file_id = _header(path)
        overlap = len(ids & wanted)
        if not overlap:
            continue
        stored |= ids
        result['files'].append(path.name)
        try:
            key = (overlap, path.stat().st_mtime)
        except OSError:
            key = (overlap, 0.0)
        if key > best_key:           # the file that holds the most of these tweets names the thread
            best_key = key
            result['title'], result['file_id'] = title, file_id
    saved = len(stored & wanted)
    prefix = 0
    for tweet_id in scanned:
        if tweet_id not in stored:
            break
        prefix += 1
    result.update(exists=saved > 0, saved=saved, new=len(scanned) - saved, saved_prefix=prefix)
    return result
