"""Do two library entries hold the same text? (Admin Dupes tab, for pairs the list-level check cannot decide.)

The Dupes tab first compares what index.json already has: title, author, size, and the first 40 characters. That
misses a real copy whose beginning differs -- a whole-work file that opens with a site banner ("do not share", BGM
list) next to the same work split into 28 chapters (2026-10-17, "불러줘": 394,530 vs 433,705 chars, openings
unrelated). For exactly those candidate pairs (same title, same author, comparable size) this module reads both
texts and compares a position-independent fingerprint.

Fingerprint = the SKETCH_SIZE smallest hashes over every SHINGLE-character window of the letters-and-digits-only
text (bottom-k sketch / winnowing family). Because it is chosen by hash value, not by position, an inserted banner,
chapter headings or a different split shift nothing: the same passages are picked in both copies. Two different works
share (almost) no 24-character windows, so their overlap is ~0.
"""
from __future__ import annotations

import re
import unicodedata
import zlib
from pathlib import Path
from core import book_text

SHINGLE = 24
SKETCH_SIZE = 128
SAME_OVERLAP = 0.6     # share of the smaller sketch found in the other

_NOISE = re.compile(r'[^\w]+', re.UNICODE)


def normalize_text(text: str) -> str:
    """Letters and digits only, NFKC, lower-cased: layout, punctuation, headings' decoration and spacing drop out."""
    return _NOISE.sub('', unicodedata.normalize('NFKC', str(text or '')).lower()).replace('_', '')


def sketch(text: str) -> frozenset[int]:
    """The SKETCH_SIZE smallest shingle hashes of the normalized text (fewer for a short text)."""
    flat = normalize_text(text)
    if len(flat) < SHINGLE:
        return frozenset()
    hashes = {zlib.crc32(flat[i:i + SHINGLE].encode('utf-8')) for i in range(len(flat) - SHINGLE + 1)}
    return frozenset(sorted(hashes)[:SKETCH_SIZE])


def overlap(a: frozenset[int], b: frozenset[int]) -> float:
    """Share of the smaller sketch that the other contains; 0 when either text was too short to fingerprint."""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def same_text(a: str, b: str) -> tuple[bool, float]:
    score = overlap(sketch(a), sketch(b))
    return score >= SAME_OVERLAP, score


def read_entry_text(library_dir: Path, file_id: str) -> str | None:
    """The entry's output.txt, or None when the id is unsafe / the file is missing (the caller reports it)."""
    if not file_id or '/' in file_id or '\\' in file_id or file_id in ('.', '..'):
        return None
    path = library_dir / file_id / 'output.txt'
    return book_text.read(path) if book_text.exists(path) else None
