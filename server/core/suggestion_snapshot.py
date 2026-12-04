"""Push the PC's merge suggestions to D1 so your-domain.example can list them.

The site cannot compute them (a pass over the whole library, ~12 s), so each sync pass sends
ONE snapshot row (the Worker keeps it under reader_state key 'series_suggestions'). sync-watch
runs often, so an unchanged list is not sent again. Accepting / ignoring a suggestion on the
site goes through the web write queue, not through this module.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Callable

_last_pushed_hash: str | None = None


def _default_compute() -> list[dict]:
    from api.series_merge import compute_suggestions
    return compute_suggestions()


def _default_post(path: str, payload: dict):
    from cloudflare_sync import _post
    return _post(path, payload)


def push_suggestions_if_changed(
    *,
    compute: Callable[[], list[dict]] | None = None,
    post: Callable[[str, dict], dict | None] | None = None,
) -> str:
    """Returns 'pushed', 'unchanged' or 'failed'. Never raises."""
    global _last_pushed_hash
    try:
        suggestions = (compute or _default_compute)()
    except Exception as exc:
        print(f'[suggestion_snapshot] computing suggestions failed: {exc}')
        return 'failed'
    digest = hashlib.sha256(json.dumps(suggestions, sort_keys=True, ensure_ascii=False, default=str).encode('utf-8')).hexdigest()
    if digest == _last_pushed_hash:
        return 'unchanged'
    payload = {'series_suggestions': {
        'suggestions': suggestions,
        'total': len(suggestions),
        'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
    }}
    try:
        reply = (post or _default_post)('/api/d1/sync', payload)
    except Exception as exc:
        print(f'[suggestion_snapshot] push failed: {exc}')
        return 'failed'
    if not (reply and reply.get('ok')):
        print('[suggestion_snapshot] Worker did not accept the snapshot; will retry next pass')
        return 'failed'
    _last_pushed_hash = digest
    return 'pushed'
