"""Run actions and job management."""
import json
import queue
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from flask import Blueprint, request, jsonify, Response
from flask.typing import ResponseReturnValue

from api.cloud_sync import _push_books_if_enabled
from api.jobs import (
    _running_jobs, _running_lock, _cancel_event, _sse_clients, _sse_lock,
    _log_buffer, _MAX_SSE_CLIENTS, _broadcast, _make_progress, _run_job, _queued_jobs,
    get_job_result,
)
from api.auth import _require_admin_for_remote_mutation, _MAX_IMPORT_TEXT
# ManageOpSpec / _MANAGE_OPS / _run_manage_command moved to api/manage_ops.py
# 2026-09-12 (this file was 968 non-blank lines, over the size gate).
# Imported by name so a test monkeypatching api.run._run_manage_command
# still steers _job_manage_op() below.
from api.manage_ops import ManageOpSpec, _MANAGE_OPS, _run_manage_command  # noqa: F401
from core.done_index import rebuild_done_index
from core.enrich import enrich_items_tags
from core.writer import write_items_to_file
def _normalize_text(text):
    """Pasted text as one section, titled by its first line."""
    body = str(text or '').strip()
    return ([{'title': body.splitlines()[0][:80], 'body': body}] if len(body) >= 100 else []), ''
from organize import (
    rename_outputs_from_headers, format_header_rename_summary,
    retag_existing_outputs, format_retag_output_summary,
    fill_fandom_in_outputs, format_fandom_fill_summary,
    write_output_inventory_report,
    prune_old_backups,
    strip_meta_from_outputs, resort_output_chapters,
)
from db import refresh_output_db

bp: Blueprint = Blueprint('run', __name__)


def _cleanup_duplicate_chapters(paths: list[str] | None = None) -> dict[str, Any]:
    from scripts.cleanup_chapters_plan import apply_cleanup_chapters

    book_ids: set[str] | None = None
    if paths:
        book_ids = set()
        for raw_path in paths:
            path = Path(raw_path)
            if path.name == "output.txt" and path.parent.name:
                book_ids.add(path.parent.name)
            elif path.parent.name == "library":
                book_ids.add(path.name)
            else:
                book_ids.add(path.stem)
    changed, removed = apply_cleanup_chapters(book_ids)
    return {"fixed": changed, "removed_total": removed, "errors": []}


# Cache of the last unfiltered consolidation plan, so /apply can reuse the
# groups /preview already discovered instead of re-running _group_entries()
# (a full library/ directory scan + metadata.json parse per entry — ~16s
# with ~1250 entries). TTL matches api/series.py's _SUGGESTIONS_TTL so a
# stale plan can't linger indefinitely if something else changes the library.
_CONSOLIDATION_PLAN_TTL = 30.0
_last_consolidation_plan: tuple[float, dict] | None = None


class _BadRequest(Exception):
    """Raised by a plan-apply/run-action handler's synchronous setup phase to
    signal a 400 response before any background job starts."""


# admin_op_preview / admin_op_apply / the _apply_* family / _BadRequest's
# actual raise sites all moved to api/admin_apply.py 2026-09-15 (size gate,
# step 2 -- api/manage_ops.py was step 1). _last_consolidation_plan /
# _CONSOLIDATION_PLAN_TTL stay defined here (not moved) specifically so
# tests that read/write them as `run_api._last_consolidation_plan = ...`
# keep working unchanged -- admin_apply.py reaches them via
# `run_mod._last_consolidation_plan` (qualified module attribute access,
# see that file's own docstring), not a `from api.run import` copy, so a
# direct assignment here is visible there immediately.


# ── Utility routes ────────────────────────────────────────────────────────────

@bp.route('/api/progress')
def sse_progress() -> ResponseReturnValue:
    q: queue.Queue[dict[str, Any]] = queue.Queue()
    with _sse_lock:
        if len(_sse_clients) >= _MAX_SSE_CLIENTS:
            return Response('too many connections', status=429)
        _sse_clients.append(q)

    def generate() -> Iterator[str]:
        # Flush a harmless comment immediately, before ever touching the
        # queue -- otherwise the WSGI response produces zero bytes (not even
        # headers) until the first real message arrives or the q.get(timeout)
        # below elapses, so EventSource.readyState sits at CONNECTING for up
        # to that many seconds whenever the panel is opened while idle (see
        # DEVLOG [Admin terminal]: reproduced with Playwright, readyState
        # stayed 0 for the full 20s and only flipped to 1 once the old code's
        # first keepalive fired).
        try:
            yield ': connected\n\n'
            while True:
                try:
                    msg = q.get(timeout=20)
                    yield f'data: {json.dumps(msg, ensure_ascii=False)}\n\n'
                except queue.Empty:
                    yield ': keepalive\n\n'
        finally:
            with _sse_lock:
                try:
                    _sse_clients.remove(q)
                except ValueError:
                    pass

    return Response(
        generate(),
        mimetype='text/event-stream',
        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
    )


@bp.route('/api/log')
def api_log() -> ResponseReturnValue:
    return jsonify({'lines': list(_log_buffer), 'running': bool(_running_jobs)})


@bp.route('/api/jobs/<job_id>/result')
def api_job_result(job_id: str) -> ResponseReturnValue:
    """Terminal state for one job_id (as returned by POST /api/run/<action>).

    Replaces scraping /api/log for a hardcoded label string -- see DEVLOG
    [Cleaning] Part①. status is "pending" (still running/queued, or the
    job_id is unknown -- the two aren't distinguished since a caller
    polling right after the POST can't tell them apart anyway) until the
    job finishes, then "done"/"error"/"cancelled" with the matching payload
    from api.jobs._store_job_result().
    """
    result = get_job_result(job_id)
    if result is None:
        return jsonify({'job_id': job_id, 'status': 'pending'})
    return jsonify({'job_id': job_id, **result})


@bp.route('/api/cancel', methods=['POST'])
def api_cancel() -> ResponseReturnValue:
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    if _running_jobs:
        _cancel_event.set()
        labels = [str(j['label']) for j in _running_jobs.values()]
        return jsonify({'ok': True, 'message': f'Cancel requested: {", ".join(labels)}'})
    return jsonify({'ok': False, 'message': 'No running job'})


@bp.route('/api/force-reset', methods=['POST'])
def api_force_reset() -> ResponseReturnValue:
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    from api.jobs import _capture_thread_ids
    _cancel_event.set()
    with _running_lock:
        _running_jobs.clear()
        _queued_jobs.clear()
        _capture_thread_ids.clear()
    _broadcast({'type': 'force-reset', 'label': 'Force reset', 'job_id': ''})
    return jsonify({'ok': True})


# ── Action dispatcher ─────────────────────────────────────────────────────────

JobFactory = Callable[[dict, Callable], tuple[str, Callable[[], Any]]]
# Each factory below runs synchronously first (validation — may raise
# _BadRequest for a 400 response) and returns (label, fn) where fn is the
# zero-arg callable that becomes the background job body.












def _job_rename(body: dict, progress: Callable) -> tuple[str, Callable[[], Any]]:
    def _run():
        s = rename_outputs_from_headers(dry_run=False)
        return format_header_rename_summary(s) if s else 'No changes'
    return 'Tidy filenames', _run


def _job_retag(body: dict, progress: Callable) -> tuple[str, Callable[[], Any]]:
    def _run():
        rpath, reports = retag_existing_outputs(dry_run=False)
        return format_retag_output_summary(rpath, reports, dry_run=False)
    return 'Recompute tags', _run


def _job_inventory(body: dict, progress: Callable) -> tuple[str, Callable[[], Any]]:
    return 'Chapter inventory', write_output_inventory_report


def _job_clean_batch(body: dict, progress: Callable) -> tuple[str, Callable[[], Any]]:
    VALID_OPS = {
        'cleanup-dupes': ('Dedupe chapters', lambda p: _cleanup_duplicate_chapters()),
        'rename':        ('Tidy filenames',        lambda p: format_header_rename_summary(rename_outputs_from_headers(dry_run=False)) or 'No changes'),
        'retag':         ('Recompute tags',         lambda p: format_retag_output_summary(*retag_existing_outputs(dry_run=False), dry_run=False)),
        'fill-fandom':   ('Auto-fill fandom',   lambda p: format_fandom_fill_summary(*fill_fandom_in_outputs(dry_run=False, progress_callback=p), dry_run=False)),
        'prune':         ('Delete old backups',  lambda p: prune_old_backups()),
        'strip-meta':    ('Strip legacy meta lines', lambda p: f"Meta lines stripped: {strip_meta_from_outputs(progress_callback=p)['changed']} files tidied"),
        'resort':        ('Resort chapters',        lambda p: f"Resorted: {resort_output_chapters(progress_callback=p)['changed']} files changed"),
    }
    ops = [o for o in body.get('ops', []) if o in VALID_OPS]
    if not ops:
        raise _BadRequest('No jobs selected')
    selected_paths = body.get('paths', [])

    def _run():
        results = []
        for op in ops:
            if _cancel_event.is_set():
                results.append('⊘ Cancelled')
                break
            label, fn = VALID_OPS[op]
            _broadcast({'type': 'progress', 'message': f'▷ {label}', 'detail': '', 'value': None, 'maximum': None})
            try:
                if op == 'cleanup-dupes':
                    r = _cleanup_duplicate_chapters(selected_paths if selected_paths else None)
                else:
                    r = fn(progress)
                results.append(f'✓ {label}: {r}' if r else f'✓ {label}')
            except Exception as e:
                results.append(f'✗ {label}: {e}')
        return '\n'.join(results)
    return 'Batch cleanup', _run














def _job_prune_backups(body: dict, progress: Callable) -> tuple[str, Callable[[], Any]]:
    def _run():
        n = prune_old_backups()
        return f'Deleted {n} old backups' if n else 'No backups to delete'
    return 'Delete old backups', _run


def _job_rebuild_index(body: dict, progress: Callable) -> tuple[str, Callable[[], Any]]:
    def _run():
        n_done = rebuild_done_index()
        return f'Done index rebuilt: {n_done} URLs'
    return 'Rebuild done index', _run


def _job_rebuild_db(body: dict, progress: Callable) -> tuple[str, Callable[[], Any]]:
    def _run():
        records = refresh_output_db(force=True, progress_callback=progress)
        _push_books_if_enabled()
        return f'Database rebuilt: {len(records)} files cached'
    return 'Rebuild database', _run


def _job_manage_op(body: dict, progress: Callable) -> tuple[str, Callable[[], Any]]:
    op = str(body.get('op') or '').strip()
    spec = _MANAGE_OPS.get(op)
    if not spec:
        raise _BadRequest(f'unknown admin operation: {op}')
    # encoding-health has no manage.py CLI command — it only exists as a
    # plan (build_encoding_health_plan/apply_encoding_health_plan) reached
    # via /api/admin/ops/<op>/preview and /apply. Its 'args' here would
    # subprocess into "python manage.py encoding-health", which manage.py
    # doesn't recognize. That used to fail silently (see DEVLOG workflow
    # audit finding #8: manage.py exited 0 on an unknown command, so the
    # job just showed "done" with nothing done). Reject it up front.
    if admin_apply_mod._normalise_plan_op(op) == 'encoding-health':
        raise _BadRequest(f'{op} must be run via /api/admin/ops/{op}/preview and /apply, not manage-op')
    extra_args = [str(a) for a in body.get('extra_args', []) if str(a).strip()]
    cmd_args = spec['args'] + extra_args

    if op == 'split-all-rebuild':
        def _run() -> str:
            result = _run_manage_command(cmd_args)
            try:
                from api.series import _reset_registry_and_invalidate
                reset_result = _reset_registry_and_invalidate()
                print(f"[series-reset] {reset_result['deleted']} registry files deleted")
            except Exception as e:
                print(f"[series-reset] error: {e}")
            return result
        return spec['label'], _run

    return spec['label'], lambda: _run_manage_command(cmd_args)


def _job_cleanup_dupes(body: dict, progress: Callable) -> tuple[str, Callable[[], Any]]:
    return 'Dedupe chapters', lambda: _cleanup_duplicate_chapters()


def _job_import_text(body: dict, progress: Callable) -> tuple[str, Callable[[], Any]]:
    text = body.get('text', '').strip()
    override_title  = body.get('title', '').strip()
    override_author = body.get('author', '').strip()
    override_url    = body.get('url', '').strip()
    if len(text) < 100:
        raise _BadRequest('Text is too short (100+ characters required)')
    if len(text) > _MAX_IMPORT_TEXT:
        raise _BadRequest(f'Text is too long ({_MAX_IMPORT_TEXT:,} characters max)')
    if override_url and not override_url.startswith(('http://', 'https://')):
        raise _BadRequest('URL must start with http:// or https://')
    def _run():
        items, detected_author = _normalize_text(text)
        if not items:
            raise RuntimeError('Could not extract body text (100+ chars, structure not recognized)')
        author = override_author or detected_author or 'Unknown'
        for item in items:
            if override_title:
                item['title'] = override_title
                item['raw_title'] = override_title
            if override_author:
                item['author'] = author
            if override_url:
                item['url'] = override_url
                item.setdefault('source_url', override_url)
        enrich_items_tags(items)
        saved, count, warnings = write_items_to_file(items, fallback_author=author)
        names = [s['path'].name for s in saved]
        warn_str = f'\n⚠ {warnings[0]}' if warnings else ''
        return f'Saved {count} sections → {", ".join(names)}{warn_str}'
    return 'Save text directly', _run


_RUN_ACTIONS: dict[str, JobFactory] = {
    'rename': _job_rename,
    'retag': _job_retag,
    'inventory': _job_inventory,
    'clean-batch': _job_clean_batch,
    'prune-backups': _job_prune_backups,
    'rebuild-index': _job_rebuild_index,
    'rebuild-db': _job_rebuild_db,
    'manage-op': _job_manage_op,
    'cleanup-dupes': _job_cleanup_dupes,
    'import-text': _job_import_text,
}


@bp.route('/api/run/<action>', methods=['POST'])
def run_action(action: str) -> ResponseReturnValue:
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    body = request.get_json(silent=True) or {}
    job_id = uuid.uuid4().hex[:8]
    progress = _make_progress(job_id)

    make_job = _RUN_ACTIONS.get(action)
    if not make_job:
        return jsonify({'error': f'Unknown action: {action}'}), 404

    try:
        label, fn = make_job(body, progress)
    except _BadRequest as e:
        return jsonify({'error': str(e)}), 400

    ok, msg = _run_job(label, fn, action=action, job_id=job_id)
    if not ok:
        return jsonify({'error': msg}), 409
    return jsonify({'ok': True, 'job_id': job_id})









# api/admin_apply.py needs `bp` (defined above) to already exist -- see its
# own module docstring. Importing it here, at the bottom, avoids that
# ordering problem (same pattern api/series.py uses for api/series_merge.py)
# and triggers its @bp.route('/api/admin/ops/<op>/preview'|'/apply')
# registration. Also re-exports the handful of names _job_manage_op (above)
# and a few tests still reach as plain api.run attributes -- safe to
# re-export because calling a function or reading a dict doesn't care which
# module's globals a caller holds the reference through, unlike the mutable
# _last_consolidation_plan global (kept in this file for that reason; see
# admin_apply.py's docstring).
import api.admin_apply as admin_apply_mod  # noqa: E402
from api.admin_apply import (  # noqa: E402,F401
    _collect_applyarg_set, _collect_selected_item_ids, _ADMIN_APPLY_HANDLERS, _normalise_plan_op,
)
