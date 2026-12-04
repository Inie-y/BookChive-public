"""Shared helpers for the admin plan/apply scripts (was 4 near-identical
`_item_id` copies, 2026-09-04 -- devlogs/TODO.md [Forked code, P3]).
"""
from __future__ import annotations

import hashlib


def plan_item_id(*parts: str) -> str:
    """A short, stable id for one plan item -- sha1 of the parts joined on
    NUL, first 12 hex chars. Plan item ids are ephemeral (regenerated per
    run, matched only within the same preview/apply pair), so the exact
    hash doesn't need to be stable across code changes. One former copy
    joined on ':' instead of NUL -- unified here."""
    return hashlib.sha1("\0".join(parts).encode("utf-8")).hexdigest()[:12]
