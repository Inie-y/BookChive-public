"""PC side of the command queue (see core/ops_whitelist.py and the Worker's /api/ops).

run_pending_ops() claims whitelisted writes that were queued from the web while no
local server was reachable, replays each through the SAME Flask handler the web UI
would have hit (in-process, no server), and reports done/failed back. Running the
real handler keeps the policy in one place (rule: shared policy single source).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Callable

from core.ops_whitelist import is_allowed

_RESULT_MAX = 400

# A delete of something that is already gone has met its goal. 117 of ~300 queued deletes answered
# 404 "book not found" on 2026-10-14 (the book had been removed another way first) and showed up as
# red "Failed" rows. Only deletes: a 404 on a re-extract, restore or merge is a real failure.
_DELETE_LIKE = re.compile(r"^/api/books/[^/]+/(?:trash|chapters/\d+/(?:trash|delete)|tweets/\d+/delete)$")


def _already_gone(op: dict, code: int) -> bool:
    return code == 404 and str(op.get("method", "")).upper() == "POST" and bool(_DELETE_LIKE.match(str(op.get("path", ""))))


_REASON_MAX = 80


def short_reason(result: str | None) -> str:
    """One short line for the sync-watch log: '409 {"error": "Some files ..."}' -> '409: Some files ...'.

    The log used to say only `-> failed`; the reason lived only in the Worker's D1 (2026-11-14: a 409 from
    /api/series/books/add had to be fetched with GET /api/ops?status=failed). The full result still goes to the
    Worker unchanged; this only shortens what is printed."""
    text = str(result or "").strip()
    if not text:
        return "no details"
    match = re.match(r"^(\d{3})\s+([\s\S]*)$", text)
    if match:
        code, body = match.group(1), match.group(2).strip()
        detail = body
        try:
            parsed = json.loads(body)
            message = parsed.get("error") or parsed.get("message") if isinstance(parsed, dict) else None
            if isinstance(message, str) and message:
                detail = message
        except ValueError:
            pass                                   # not JSON (plain text, an HTML error page): keep the text
        detail = next((line.strip() for line in detail.splitlines() if line.strip()), "")
        text = f"{code}: {detail}" if detail else code
    else:
        text = next((line.strip() for line in text.splitlines() if line.strip()), text)
    return text if len(text) <= _REASON_MAX else text[: _REASON_MAX - 1].rstrip() + "…"


@dataclass
class OpOutcome:
    id: str
    status: str      # "done" | "failed"
    result: str


_app: Any = None


def _load_app() -> Any:
    """The real Flask app, imported once (slow: ~13s), only when an op needs it."""
    global _app
    if _app is None:
        import app as bookchive_app
        _app = bookchive_app.app
    return _app


def execute_via_flask(op: dict, app: Any = None) -> tuple[int, str]:
    """Replay one queued request through a Flask app. Returns (status, body)."""
    client = (app or _load_app()).test_client()
    resp = client.open(
        f"{op['path']}{op.get('search') or ''}",
        method=op["method"],
        data=op.get("body") or "",
        content_type="application/json",
    )
    return resp.status_code, resp.get_data(as_text=True)


def execute_op(op: dict) -> tuple[int, str]:
    """Every queued write is replayed through its Flask handler."""
    return execute_via_flask(op)


def run_pending_ops(
    post: Callable[[str, dict], dict | None] | None = None,
    execute: Callable[[dict], tuple[int, str]] | None = None,
    limit: int = 10,
    log: Callable[..., None] = print,
) -> list[OpOutcome]:
    """One pass: claim, replay, report. Never raises; a bad op is reported failed."""
    if post is None:
        from cloudflare_sync import _post as post
    reply = post("/api/ops/claim", {"limit": limit})
    ops = (reply or {}).get("ops") or []
    outcomes: list[OpOutcome] = []
    for op in ops:
        op_id = str(op.get("id", ""))
        if not is_allowed(op.get("method", ""), op.get("path", "")):
            status, result = "failed", "not allowed: this write cannot be queued"
        else:
            try:
                code, text = (execute or execute_op)(op)
                status = "done" if 200 <= code < 300 or _already_gone(op, code) else "failed"
                result = f"{'already gone: ' if _already_gone(op, code) else ''}{code} {text}"
            except Exception as exc:  # report it; never end the watcher over one op
                status, result = "failed", f"error: {exc}"
        result = result[:_RESULT_MAX]
        reason = f" ({short_reason(result)})" if status == "failed" else ""
        log(f"[ops] {op.get('method')} {op.get('path')} -> {status}{reason}")
        post("/api/ops/complete", {"id": op_id, "status": status, "result": result})
        outcomes.append(OpOutcome(op_id, status, result))
    return outcomes
