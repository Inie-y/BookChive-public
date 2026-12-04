"""Which web writes may be queued and replayed on the PC.

Mirrors QUEUEABLE_OPS in server/cloudflare/src/worker.js; both are tested against
tests/fixtures/queueable_ops.json so they cannot drift. The queue is fed from the
internet, so the PC re-checks every op here instead of trusting the Worker.
Deliberately excluded: anything permanent-delete (trash purge-all) and anything
that is not a plain admin write.
"""
from __future__ import annotations

import re

_ALLOWED: list[tuple[str, re.Pattern[str]]] = [
    ("POST", re.compile(r"^/api/books/[^/]+/trash$")),
    ("POST", re.compile(r"^/api/books/[^/]+/chapters/\d+/(?:trash|delete)$")),
    ("POST", re.compile(r"^/api/books/[^/]+/tweets/\d+/delete$")),
    ("PATCH", re.compile(r"^/api/book/chapter$")),
    ("POST", re.compile(r"^/api/series/(?:create|update|delete|merge|group)$")),
    ("POST", re.compile(r"^/api/series/books/(?:add|remove|reorder)$")),
    # Merge inbox: accept registers the group as a registry series (no physical merge any
    # more); ignore records a group_key. registry-reset stays PC-only.
    ("POST", re.compile(r"^/api/series/(?:consolidate-group|suggestions/(?:ignore|unignore))$")),
    ("POST", re.compile(r"^/api/trash/[^/]+/restore$")),
    # The reader's text fix (add / take back) and the Dupes tab's "keep this one": plain JSON writes, safe to replay.
    ("POST", re.compile(r"^/api/overrides/[^/]+/text-patch$")),
    ("DELETE", re.compile(r"^/api/overrides/[^/]+/text-patch$")),
    ("POST", re.compile(r"^/api/dupes/adopt-metadata$")),
    # A link pasted or shared on the phone (core.queued_crawl runs it and waits for the result).
]


def is_allowed(method: str, path: str) -> bool:
    if not isinstance(path, str) or ".." in path or "//" in path:
        return False
    verb = str(method or "").upper()
    return any(m == verb and rx.match(path) for m, rx in _ALLOWED)
