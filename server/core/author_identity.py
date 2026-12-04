"""Who is "the same author": one policy for every author-grouping caller.

Identity used to be the display-name string alone, so unrelated authors who
share a name (e.g. several people called "ㅇㅇ") were merged into one author
page and one "other works" list (bug 2026-10-12). The key below prefers a real
identifier and keeps unidentified books in their own per-name bucket instead
of guessing a merge.

Mirrored by design/authorIdentity.ts; both are tested against
tests/fixtures/author_identity_cases.json so they cannot drift.
"""
from __future__ import annotations

from typing import Any, Mapping


def _text(value: Any) -> str:
    return str(value or "").strip()


def _profile_url(book: Mapping[str, Any]) -> str:
    return _text(book.get("author_url") or book.get("authorUrl")).lower().rstrip("/")


def _handle(book: Mapping[str, Any]) -> str:
    return _text(book.get("author_handle") or book.get("authorHandle")).lstrip("@").lower()


def author_key(book: Mapping[str, Any]) -> str:
    """Equal keys <=> same author.

    1. profile url (case/trailing slash ignored), else
    2. platform + handle (a handle is only unique within its platform), else
    3. the display name -- the "unlinked" bucket. Never merged with an
       identified author of the same name: a wrong merge is the bug.
    """
    url = _profile_url(book)
    if url:
        return f"url:{url}"
    handle = _handle(book)
    if handle:
        platform = _text(book.get("source_type") or book.get("sourceType")).lower()
        return f"handle:{platform}:{handle}"
    return f"name:{_text(book.get('author')).lower()}"
