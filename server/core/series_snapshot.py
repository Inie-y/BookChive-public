"""Push the PC's series list and series details to D1, so your-domain.example can show them while the PC is off.

Without this the phone's Series screen got 503 "offline" for /api/series/list and /api/series/detail (only the merge inbox had
a snapshot). The Worker keeps the list as one row ('series_list') and each series as one row ('series_detail:<id>'); sync-watch
sends only the series whose detail changed since the last accepted push. Writes made on the phone while the PC is off go
through the web write queue, not through this module.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from typing import Any

MAX_DETAIL_BYTES = 1_000_000      # the Worker refuses a row larger than this (worker.js SERIES_DETAIL_MAX_BYTES)
BATCH_BYTES = 2_500_000           # details per /api/d1/sync request, about

_pushed: dict[str, str] = {}      # series id -> digest of the detail the Worker last accepted
_pushed_list: str | None = None


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()


def _default_list() -> list[dict[str, Any]]:
    from api.series import series_list_payload
    return series_list_payload()


def _default_detail(series_id: str) -> dict[str, Any] | None:
    from api.series import series_detail_payload
    return series_detail_payload(series_id)


def _default_post(path: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    from cloudflare_sync import _post
    return _post(path, payload)


def _batches(details: Mapping[str, dict[str, Any]]) -> list[dict[str, dict[str, Any]]]:
    """Group the details so no request carries much more than BATCH_BYTES."""
    out: list[dict[str, dict[str, Any]]] = []
    current: dict[str, dict[str, Any]] = {}
    size = 0
    for series_id, detail in details.items():
        n = len(json.dumps(detail, ensure_ascii=False, default=str))
        if current and size + n > BATCH_BYTES:
            out.append(current)
            current, size = {}, 0
        current[series_id] = detail
        size += n
    if current:
        out.append(current)
    return out


def push_series_if_changed(
    *,
    build_list: Callable[[], list[dict[str, Any]]] | None = None,
    build_detail: Callable[[str], dict[str, Any] | None] | None = None,
    post: Callable[[str, dict[str, Any]], dict[str, Any] | None] | None = None,
) -> str:
    """Returns 'pushed', 'unchanged' or 'failed'. Never raises."""
    global _pushed_list
    try:
        rows = (build_list or _default_list)()
    except Exception as exc:
        print(f"[series_snapshot] building the series list failed: {exc}")
        return "failed"

    ids = [str(r["id"]) for r in rows if r.get("id")]
    changed: dict[str, dict[str, Any]] = {}
    digests: dict[str, str] = {}
    for series_id in ids:
        try:
            detail = (build_detail or _default_detail)(series_id)
        except Exception as exc:
            print(f"[series_snapshot] detail of {series_id} failed: {exc}")
            continue
        if detail is None:
            continue
        if len(json.dumps(detail, ensure_ascii=False, default=str)) > MAX_DETAIL_BYTES:
            print(f"[series_snapshot] {series_id} is too large for the site's copy; skipped")
            continue
        digest = _digest(detail)
        if _pushed.get(series_id) != digest:
            changed[series_id] = detail
            digests[series_id] = digest

    removed = [sid for sid in _pushed if sid not in set(ids)]
    list_digest = _digest(rows)
    list_changed = list_digest != _pushed_list
    if not changed and not removed and not list_changed:
        return "unchanged"

    send = post or _default_post
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    batches = _batches(changed) or [{}]
    for position, batch in enumerate(batches):
        snapshot: dict[str, Any] = {"details": batch, "generated_at": generated_at}
        if position == 0:                       # the list and the removals ride on the first request
            snapshot["remove"] = removed
            if list_changed:
                snapshot["list"] = rows
        try:
            reply = send("/api/d1/sync", {"series_snapshot": snapshot})
        except Exception as exc:
            print(f"[series_snapshot] push failed: {exc}")
            return "failed"
        # `series_snapshot` in the reply = this Worker stored it; an older Worker answers {ok: true} and ignores the key.
        if not (reply and reply.get("ok") and reply.get("series_snapshot")):
            print("[series_snapshot] Worker did not store the snapshot (not deployed yet?); will retry next pass")
            return "failed"
        for series_id in batch:
            _pushed[series_id] = digests[series_id]
        if position == 0:
            for series_id in removed:
                _pushed.pop(series_id, None)
            if list_changed:
                _pushed_list = list_digest
    return "pushed"
