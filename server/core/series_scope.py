"""Fields that belong to a SERIES, not to one file: the rating and the comments (한줄평).

User 2026-10-20: "rate the series, not every file" (rating), then the same for the comment. Thread books are the exception
(is_per_file): each thread has its own. Storage is unchanged -- the
per-file override -- so the phone/site sync and every reader keep working; what changes is the WRITE: a value saved for
one file is saved for every file of its series, so they never disagree after the first edit. A file with no series is a
series of one. How a series' value is READ back where members disagree (legacy per-file values) is decided by each field's
owner: core.series_rating (the latest rated member); core.comments.series_comments (the union of the members' comments).
"""
from __future__ import annotations

from typing import Any

from core.comments import canonical_comment_fields
from core.overrides import load_override, save_override
from core.series_registry import file_series_index

SERIES_SCOPED_KEYS = ("rating", "comments")


def is_per_file(file_id: str) -> bool:
    """A thread book keeps its own rating and comments (user 2026-11-17: the threads of a series differ, so a series-wide
    rating / comment means nothing): it is never written to, or read from, the other files of its series."""
    return str(file_id or "").startswith("threads:")


def series_members(file_id: str) -> list[str]:
    """Every file of the series `file_id` belongs to (itself first); just [file_id] without a series or for a thread book."""
    if is_per_file(file_id):
        return [file_id]
    series_of = file_series_index()
    series_id = series_of.get(file_id)
    if not series_id:
        return [file_id]
    others = sorted(fid for fid, sid in series_of.items() if sid == series_id and fid != file_id)
    return [file_id, *others]


def propagate_series_fields(file_id: str, fields: dict[str, Any]) -> list[str]:
    """After `file_id`'s own override was saved with `fields`, write the series-scoped ones (rating, comments) to the OTHER
    files of its series. Members already holding the value are not rewritten. Returns the members written."""
    fields = canonical_comment_fields(fields or {})                # the same `memo` -> `comments` rule the save used
    changes = {key: fields[key] for key in SERIES_SCOPED_KEYS if key in fields and fields[key] is not None}
    if not changes:
        return []
    written: list[str] = []
    for member in series_members(file_id)[1:]:
        current = load_override(member)
        if all(current.get(key) == value for key, value in changes.items()):
            continue
        save_override(member, changes)
        written.append(member)
    return written
