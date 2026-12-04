"""Front-matter fields a thread re-capture must not drop.

`write_thread_file()` writes the header from scratch, so a re-capture lost everything added to the file later
(`uuid`, `fandom`, `pairing` ...): 2026-11-16, reproduced on a copy of a real thread file. Fields the writer
regenerates are skipped here; every other top-level key is carried over with its lines untouched.
"""
from __future__ import annotations

# keys write_thread_file() writes itself on every capture
REGENERATED_KEYS = frozenset({
    'file_id', 'root_tweet_id', 'title', 'author', 'author_handle', 'author_url', 'display_name',
    'source', 'crawl_version', 'tweet_ids', 'stats', 'tweet_stats',
})


def carried_front_matter_lines(existing_text: str, regenerated: frozenset[str] | set[str]) -> list[str]:
    """The key line (plus its indented continuation lines) of every top-level key not in `regenerated`."""
    lines = str(existing_text or '').splitlines()
    if not lines or lines[0].strip() != '---':
        return []
    out: list[str] = []
    keep = False
    for line in lines[1:]:
        if line.strip() == '---':
            break
        if line and not line.startswith((' ', '\t')):
            key = line.split(':', 1)[0].strip()
            keep = ':' in line and key not in regenerated
        if keep:
            out.append(line)
    return out
