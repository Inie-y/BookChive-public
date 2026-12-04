"""Shared console helper for scripts/ (was 9 near-identical `_safe_print`
copies, 2026-09-04 -- devlogs/TODO.md [Forked code, P3]).

Windows cp949 (or any narrow console codepage) raises UnicodeEncodeError
when print()-ing a title/author string it can't represent, which has
crashed reports mid-run before their --out file was written. Fall back to
encoding against the *actual* stdout codepage with errors="replace" so the
line still goes out (as '?'-substituted), instead of re-raising.

Note: the two former copies that encoded to hardcoded "utf-8" were broken
-- utf-8 encodes every str, so errors="replace" never fired and print()
re-raised the same UnicodeEncodeError. This version uses the real
sys.stdout.encoding, which is what the other 7 copies already did.
"""
from __future__ import annotations

import sys


def safe_print(text: str) -> None:
    try:
        print(text)
    except UnicodeEncodeError:
        encoding = sys.stdout.encoding or "ascii"
        print(text.encode(encoding, errors="replace").decode(encoding, errors="replace"))
