"""What Settings shows about the sync to your-domain.example: is the sync-watch process alive, and when did
its last sync run.

Reads the heartbeat file the sync-watch process rewrites every few seconds
(core.settings.SYNC_WATCH_STATUS_FILE). The liveness rule is core.sync_watch.watcher_health -- the
single source for "alive / stale / failing" -- so this module only adds the last-sync fields.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import TypedDict

from core.sync_watch import watcher_health


class SyncStatus(TypedDict):
    watcher: str                       # never_run | running | failing | stale
    heartbeat_age_seconds: int | None
    last_sync_at: float | None         # epoch seconds of the last finished pass, ok or not
    last_ok: bool | None
    last_reason: str | None
    consecutive_failures: int


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _number(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def sync_status(status_path: Path | str, now: float | None = None) -> SyncStatus:
    path = Path(status_path)
    health = watcher_health(path, now=now)
    data = _read(path)
    last_ok = data.get('last_ok')
    reason = data.get('last_reason')
    failures = data.get('consecutive_failures')
    return {
        'watcher': health['state'],
        'heartbeat_age_seconds': health['age_seconds'],
        'last_sync_at': _number(data.get('last_sync_at')),
        'last_ok': last_ok if isinstance(last_ok, bool) else None,
        'last_reason': reason if isinstance(reason, str) else None,
        'consecutive_failures': failures if isinstance(failures, int) and not isinstance(failures, bool) else 0,
    }
