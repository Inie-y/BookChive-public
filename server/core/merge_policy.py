"""Single source for the per-book 'merge_policy' (e.g. no_merge) — who writes it
and who reads it.

Before this module, api/series.py hand-wrote the policy to three places
(bookchive.db, library/<id>/no_merge.flag, *.metadata.json) inline in the route
handler, while the actual merge-candidate filter
(scripts/consolidate_series.py) checked the flag file directly with its own
Path.exists() call. apply_merge_policy() keeps the three stores in sync from
one place; is_no_merge() is the one reader consolidate_series.py should use
instead of re-checking the flag file itself. See DEVLOG [Cleaning P17].

NOT the same thing as core/file_state.py, despite both being "*.flag"-shaped
concepts easy to conflate: no_merge.flag is a PRE-merge opt-out policy
("should this file ever be auto-suggested for merging"), while file_state is
POST-merge status ("what actually happened to this file"). A file can be
file_state status=canonical and no_merge-protected simultaneously forever,
with no merge history at all -- they're different axes and never collapse
into one enum. See devlogs/TODO.md "Unified file-state model" (2026-08-28).
"""
from __future__ import annotations

import json
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core.settings import LIBRARY_DIR
from db import set_merge_policy as _db_set_merge_policy


def is_no_merge(entity_dir: Path) -> bool:
    """True if this library entry is flagged not to be merged.

    The flag file is the one thing the actual merge-candidate grouping
    consumes — this is intentionally a thin wrapper (not the DB column or
    metadata.json) so there is exactly one place that answers this question.
    """
    return (entity_dir / "no_merge.flag").exists()


_BULK_PARALLEL_MIN = 24
_BULK_WORKERS = 8


def no_merge_ids(library_dir: Path, file_ids: Iterable[str | None]) -> set[str]:
    """The subset of `file_ids` whose library entry is flagged no_merge: is_no_merge() asked once per distinct id.

    Checking ~6,200 entries one after another cost 5.4 s of `stat` calls on this disk to find 16 flags (the Merge tab's cold
    suggestion build); the calls overlap in a few threads here. The answer still comes from is_no_merge() only."""
    ids = [i for i in dict.fromkeys(file_ids) if i]
    if len(ids) < _BULK_PARALLEL_MIN:
        flags = [is_no_merge(library_dir / i) for i in ids]
    else:
        with ThreadPoolExecutor(max_workers=_BULK_WORKERS) as pool:
            flags = list(pool.map(lambda i: is_no_merge(library_dir / i), ids))
    return {i for i, flagged in zip(ids, flags) if flagged}


def _write_metadata_policy(book_dir: Path, policy: str, reason: str, set_by: str) -> None:
    for meta_path in book_dir.glob("*.metadata.json"):
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            if policy:
                data["merge_policy"] = policy
                data["merge_policy_reason"] = reason or ""
                data["merge_policy_set_by"] = set_by
            else:
                data.pop("merge_policy", None)
                data.pop("merge_policy_reason", None)
                data.pop("merge_policy_set_by", None)
            tmp = meta_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(meta_path)
        except Exception as exc:
            # This copy is informational only (is_no_merge() only ever reads
            # the flag file), so a failure here must not block the DB/flag
            # writes above -- but it must not be silent either.
            from core.logs import log_sync_failure
            log_sync_failure(book_dir.name, f'metadata.json merge_policy write ({meta_path.name})', exc)


def apply_merge_policy(book_id: str, policy: str, reason: str = "", set_by: str = "user") -> None:
    """Set (policy='no_merge') or clear (policy='') the merge policy for one book.

    Writes bookchive.db (query/list UI), library/<book_id>/no_merge.flag (the
    file consolidate_series.py actually checks via is_no_merge()), and
    *.metadata.json (informational) together, so none of the three can drift
    from the others.
    """
    _db_set_merge_policy(book_id, policy=policy, reason=reason)
    book_dir = LIBRARY_DIR / book_id
    flag = book_dir / "no_merge.flag"
    if policy == "no_merge":
        if book_dir.exists():
            flag.write_text(reason or "no_merge", encoding="utf-8")
    else:
        flag.unlink(missing_ok=True)
    _write_metadata_policy(book_dir, policy, reason, set_by)
