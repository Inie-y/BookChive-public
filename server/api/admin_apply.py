"""Admin-ops plan preview/apply routes: POST /api/admin/ops/<op>/preview,
POST /api/admin/ops/<op>/apply.

Split out of api/run.py 2026-09-15 (that file was 968 non-blank lines when
the size-gate sweep started -- api/manage_ops.py was step 1, this is step
2). Registers its two routes onto api.run's OWN Blueprint object (imported,
not a second one), so app.py's `from api.run import bp as run_bp` and every
test's `app.register_blueprint(run_api.bp)` keep working with zero changes
-- same pattern api/series_merge.py already established for api/series.py
2026-09-12 (see that file's own docstring).

Every run.py-owned collaborator this file calls -- the admin-auth guard,
the job runner + its locks/queue, the progress broadcaster, and the
cached-consolidation-plan globals -- is reached through `run_mod.<name>`
(module-qualified attribute access on `import api.run as run_mod`, never
`from api.run import <name>`), so a test that does
`monkeypatch.setattr(run_api, "_run_job", ...)` or directly assigns
`run_api._last_consolidation_plan = ...` still steers the routes here --
patching/assigning an attribute on a module object is visible to any code
that reads that same attribute off that same module object, however it got
there. `_normalise_plan_op` / `_collect_applyarg_set` /
`_collect_selected_item_ids` / `_ADMIN_APPLY_HANDLERS` are, conversely,
re-exported BACK into api.run's own namespace (imported by name at the
bottom of run.py, after this module's own `from api.run import bp` has
already resolved) since a few tests and api.run's own `_job_manage_op`
call them directly as plain functions/data -- safe to re-export because
calling a function object doesn't care which module's globals a caller
holds a reference through, unlike the mutable _last_consolidation_plan
global above.
"""
import time
import uuid
from typing import Any, Callable, TypedDict

from flask import request, jsonify
from flask.typing import ResponseReturnValue

import api.run as run_mod
from api.run import bp


def _body_extra_args(body: dict[str, Any]) -> list[str]:
    raw = body.get('extra_args', body.get('extraArgs', []))
    if isinstance(raw, str):
        return [raw] if raw.strip() else []
    return [str(a) for a in raw if str(a).strip()] if isinstance(raw, list) else []


def _normalise_plan_op(op: str) -> str:
    if op.startswith('consolidate'):
        return 'consolidate'
    if op.startswith('split-anthology'):
        return 'split-anthology'
    if op.startswith('split-all'):
        return 'split-all'
    if op.startswith('split'):
        return 'split'
    if op.startswith('clean-dupes'):
        return 'clean-dupes'
    if op.startswith('clean-structure'):
        return 'clean-structure'
    if op.startswith('cleanup-chapters'):
        return 'cleanup-chapters'
    if op == 'rename':
        return 'rename'
    if op == 'retag':
        return 'retag'
    if op.startswith('clear-locked-content'):
        return 'clear-locked-content'
    if op.startswith('backfill-covers'):
        return 'backfill-covers'
    if op.startswith('encoding-health'):
        return 'encoding-health'
    return op


def _consolidate_filters(op: str, body: dict[str, Any]) -> tuple[str | None, str | None]:
    extra = _body_extra_args(body)
    if op == 'consolidate-series':
        return (extra[0].lower() if extra else None), None
    if op == 'consolidate-author-dry':
        return None, (extra[0] if extra else None)
    return None, None


def _split_file_id(body: dict[str, Any]) -> str:
    extra = _body_extra_args(body)
    return str(body.get('fileId') or body.get('targetId') or (extra[0] if extra else '')).strip()


def _optional_book_id(body: dict[str, Any]) -> str:
    extra = _body_extra_args(body)
    return str(body.get('bookId') or body.get('targetId') or (extra[0] if extra else '')).strip()


def _optional_limit(body: dict[str, Any]) -> int:
    raw = body.get('limit')
    if raw in (None, ''):
        return 0
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 0


@bp.route('/api/admin/ops/<op>/preview', methods=['POST'])
def admin_op_preview(op: str) -> ResponseReturnValue:
    guard = run_mod._require_admin_for_remote_mutation()
    if guard:
        return guard
    body = request.get_json(silent=True) or {}
    plan_op = _normalise_plan_op(op)

    if plan_op == 'consolidate':
        from scripts.consolidate_series import build_consolidation_plan
        filter_series, filter_author = _consolidate_filters(op, body)
        plan = build_consolidation_plan(filter_series=filter_series, filter_author=filter_author)
        if not filter_series and not filter_author:
            run_mod._last_consolidation_plan = (time.monotonic(), plan)
        return jsonify(plan)

    if plan_op == 'split':
        file_id = _split_file_id(body)
        if not file_id:
            return jsonify({'error': 'file_id is required for split preview'}), 400
        from scripts.split_series import build_split_plan
        return jsonify(build_split_plan(file_id))

    if plan_op == 'split-anthology':
        file_id = _split_file_id(body)
        if not file_id:
            return jsonify({'error': 'file_id is required for split-anthology preview'}), 400
        from scripts.split_anthology import build_split_anthology_plan
        return jsonify(build_split_anthology_plan(file_id))

    if plan_op == 'split-all':
        from scripts.split_all_mixed import build_split_all_plan
        return jsonify(build_split_all_plan())

    if plan_op == 'clean-dupes':
        from scripts.clean_duplicate_library import build_duplicate_library_plan
        return jsonify(build_duplicate_library_plan())

    if plan_op == 'cleanup-chapters':
        from scripts.cleanup_chapters_plan import build_cleanup_chapters_plan
        book_id = _optional_book_id(body) or None
        return jsonify(build_cleanup_chapters_plan(book_id, limit=_optional_limit(body)))

    if plan_op == 'rename':
        from scripts.admin_operation_plans import build_rename_plan
        return jsonify(build_rename_plan())

    if plan_op == 'retag':
        from scripts.admin_operation_plans import build_retag_plan
        return jsonify(build_retag_plan())

    if plan_op == 'clear-locked-content':
        from scripts.admin_operation_plans import build_clear_locked_plan
        extra = _body_extra_args(body)
        return jsonify(build_clear_locked_plan(extra or None))

    if plan_op == 'backfill-covers':
        from scripts.admin_operation_plans import build_backfill_covers_plan
        return jsonify(build_backfill_covers_plan())

    if plan_op == 'encoding-health':
        from scripts.admin_operation_plans import build_encoding_health_plan
        return jsonify(build_encoding_health_plan())

    return jsonify({'error': f'preview is not supported for operation: {op}'}), 400


# ── /api/admin/ops/<op>/apply — command registry (see DEVLOG [Cleaning P2]) ──
#
# Every "plan apply" op has the same shape: build the plan /preview just
# computed, filter its items down to whatever the caller selected, and hand
# off to that op's own apply_*_plan() function. These two helpers cover that
# shared shape so each op below is a short, independently readable function
# instead of a ~15-line closure nested inside a ~300-line if/elif chain.

def _collect_applyarg_set(plan: dict, apply_all: bool, selected_ids: set[str], arg_field: str) -> set[str]:
    values: set[str] = set()
    for item in plan.get('items') or []:
        if not apply_all and item.get('itemId') not in selected_ids:
            continue
        args = item.get('applyArgs') or {}
        if args.get(arg_field):
            values.add(str(args[arg_field]))
    return values


def _collect_selected_item_ids(plan: dict, apply_all: bool, selected_ids: set[str]) -> set[str]:
    """Variant for ops that select by itemId directly rather than an applyArgs field."""
    return {
        str(item.get('itemId')) for item in (plan.get('items') or [])
        if apply_all or item.get('itemId') in selected_ids
    }


def _apply_consolidate(body: dict, apply_all: bool, selected_ids: set[str]) -> str:
    from scripts.consolidate_series import build_consolidation_plan, consolidate_by_ids
    # Reuse the plan /preview just computed instead of re-running the ~16s
    # _group_entries() scan — the caller's itemIds/applyArgs came from that
    # same plan a few seconds ago in the same admin session.
    cached = run_mod._last_consolidation_plan
    plan = cached[1] if cached and (time.monotonic() - cached[0]) < run_mod._CONSOLIDATION_PLAN_TTL else build_consolidation_plan()
    applied = 0
    lines: list[str] = []
    for item in plan.get('items') or []:
        if not apply_all and item.get('itemId') not in selected_ids:
            continue
        entry_ids = (item.get('before') or {}).get('entryIds') or []
        if len(entry_ids) < 2:
            continue
        run_mod._broadcast({'type': 'progress', 'message': f"▷ {item.get('title')}", 'detail': '', 'value': None, 'maximum': None})
        # consolidate_by_ids() registers these specific entries into
        # core.series_registry directly — it does not re-scan the library
        # the way consolidate() does, and (2026-09-04) no longer touches
        # any library/raw file: each entry stays independent, only grouped
        # by the registry (devlogs/TODO.md "Retire physical series
        # merging" sub-item 5).
        result = consolidate_by_ids(entry_ids, apply=True)
        applied += result['merged']
        lines.append(f"✓ {item.get('title')}: {result['merged']} series group(s) registered")
    run_mod._last_consolidation_plan = None  # library state changed — force a fresh scan next time
    return '\n'.join(lines) if lines else 'No selected consolidation items matched current plan'


def _apply_split(body: dict, apply_all: bool, selected_ids: set[str]) -> str:
    from scripts.split_series import build_split_plan, split_series
    file_id = _split_file_id(body)
    plan = build_split_plan(file_id)
    keys: set[str] = set()
    titles: list[str] = []
    for item in plan.get('items') or []:
        if not apply_all and item.get('itemId') not in selected_ids:
            continue
        group_key = (item.get('applyArgs') or {}).get('groupKey')
        if group_key:
            keys.add(str(group_key))
            titles.append(str(item.get('title') or group_key))
    if not keys:
        return 'No selected split items matched current plan'
    run_mod._broadcast({'type': 'progress', 'message': f"▷ split {file_id}: {', '.join(titles)}", 'detail': '', 'value': None, 'maximum': None})
    created = split_series(file_id, dry_run=False, include_keys=keys)
    return f"Created {len(created)} raw file(s): {', '.join(created)}"


def _apply_split_anthology(body: dict, apply_all: bool, selected_ids: set[str]) -> str:
    from scripts.split_anthology import build_split_anthology_plan, split_anthology
    file_id = _split_file_id(body)
    plan = build_split_anthology_plan(file_id)
    series = _collect_applyarg_set(plan, apply_all, selected_ids, 'series')
    if not series:
        return 'No selected split-anthology items matched current plan'
    created = split_anthology(file_id, dry_run=False, include_series=series)
    return f"Created {len(created)} anthology raw file(s): {', '.join(created)}"


def _apply_split_all(body: dict, apply_all: bool, selected_ids: set[str]) -> str:
    from scripts.split_all_mixed import build_split_all_plan, split_all_mixed
    plan = build_split_all_plan()
    chosen = _collect_selected_item_ids(plan, apply_all, selected_ids)
    if not chosen:
        return 'No selected items matched current plan'
    created = split_all_mixed(dry_run=False, selected_ids=chosen)
    return f"Created {len(created)} raw file(s): {', '.join(created)}"


def _apply_clean_dupes(body: dict, apply_all: bool, selected_ids: set[str]) -> str:
    from scripts.clean_duplicate_library import build_duplicate_library_plan, clean_duplicate_library
    plan = build_duplicate_library_plan()
    keys = _collect_applyarg_set(plan, apply_all, selected_ids, 'key')
    if not keys:
        return 'No selected duplicate groups matched current plan'
    groups, moved = clean_duplicate_library(apply=True, include_keys=keys)
    return f"Moved {moved} duplicate entries from {groups} group(s) to dirty/"


def _apply_cleanup_chapters(body: dict, apply_all: bool, selected_ids: set[str]) -> str:
    from scripts.cleanup_chapters_plan import build_cleanup_chapters_plan, apply_cleanup_chapters
    plan = build_cleanup_chapters_plan(limit=_optional_limit(body))
    book_ids = _collect_applyarg_set(plan, apply_all, selected_ids, 'bookId')
    if not book_ids:
        return 'No selected duplicate-chapter files matched current plan'
    changed, removed = apply_cleanup_chapters(book_ids)
    return f"Cleaned {changed} file(s), removed {removed} duplicate chapter(s)"


def _apply_rename(body: dict, apply_all: bool, selected_ids: set[str]) -> str:
    from scripts.admin_operation_plans import build_rename_plan, apply_rename_plan
    plan = build_rename_plan()
    paths = _collect_applyarg_set(plan, apply_all, selected_ids, 'path')
    if not paths:
        return 'No selected rename items matched current plan'
    changed = apply_rename_plan(paths)
    return f"Renamed {changed} file(s)"


def _apply_retag(body: dict, apply_all: bool, selected_ids: set[str]) -> str:
    from scripts.admin_operation_plans import build_retag_plan, apply_retag_plan
    plan = build_retag_plan()
    paths = _collect_applyarg_set(plan, apply_all, selected_ids, 'path')
    if not paths:
        return 'No selected retag items matched current plan'
    changed = apply_retag_plan(paths)
    return f"Retagged {changed} file(s)"


def _apply_clear_locked_content(body: dict, apply_all: bool, selected_ids: set[str]) -> str:
    from scripts.admin_operation_plans import build_clear_locked_plan, apply_clear_locked_plan
    plan = build_clear_locked_plan(_body_extra_args(body) or None)
    file_ids = _collect_applyarg_set(plan, apply_all, selected_ids, 'fileId')
    if not file_ids:
        return 'No selected locked-content items matched current plan'
    cleaned, skipped = apply_clear_locked_plan(file_ids)
    return f"Cleaned {cleaned} locked file(s), skipped {skipped}"


def _apply_backfill_covers(body: dict, apply_all: bool, selected_ids: set[str]) -> str:
    from scripts.admin_operation_plans import build_backfill_covers_plan, apply_backfill_covers_plan
    plan = build_backfill_covers_plan()
    file_ids = _collect_applyarg_set(plan, apply_all, selected_ids, 'fileId')
    if not file_ids:
        return 'No selected cover backfill items matched current plan'
    updated = apply_backfill_covers_plan(file_ids)
    return f"Backfilled covers for {updated} book(s)"


def _apply_encoding_health(body: dict, apply_all: bool, selected_ids: set[str]) -> str:
    from scripts.admin_operation_plans import build_encoding_health_plan, apply_encoding_health_plan
    plan = build_encoding_health_plan()
    file_ids = _collect_applyarg_set(plan, apply_all, selected_ids, 'fileId')
    if not file_ids:
        return 'No selected encoding-health items matched current plan'
    rebuilt, skipped = apply_encoding_health_plan(file_ids)
    return f"Repaired/rebuilt {rebuilt} file(s), skipped {skipped}"


class AdminApplySpec(TypedDict):
    label: str
    handler: Callable[[dict, bool, set[str]], str]


_ADMIN_APPLY_HANDLERS: dict[str, AdminApplySpec] = {
    'consolidate':          {'label': 'Apply consolidate plan', 'handler': _apply_consolidate},
    'split':                {'label': 'Apply split plan', 'handler': _apply_split},
    'split-anthology':      {'label': 'Apply anthology-split plan', 'handler': _apply_split_anthology},
    'split-all':            {'label': 'Apply split-all plan', 'handler': _apply_split_all},
    'clean-dupes':          {'label': 'Apply duplicate-file plan', 'handler': _apply_clean_dupes},
    'cleanup-chapters':     {'label': 'Apply chapter-dedupe plan', 'handler': _apply_cleanup_chapters},
    'rename':               {'label': 'Apply rename plan', 'handler': _apply_rename},
    'retag':                {'label': 'Apply retag plan', 'handler': _apply_retag},
    'clear-locked-content': {'label': 'Apply locked-content plan', 'handler': _apply_clear_locked_content},
    'backfill-covers':      {'label': 'Apply cover-backfill plan', 'handler': _apply_backfill_covers},
    'encoding-health':      {'label': 'encoding health repair plan apply', 'handler': _apply_encoding_health},
}


@bp.route('/api/admin/ops/<op>/apply', methods=['POST'])
def admin_op_apply(op: str) -> ResponseReturnValue:
    guard = run_mod._require_admin_for_remote_mutation()
    if guard:
        return guard
    body = request.get_json(silent=True) or {}
    plan_op = _normalise_plan_op(op)
    item_ids = body.get('itemIds')
    apply_all = bool(body.get('all', False))
    selected_ids = {str(i) for i in item_ids} if isinstance(item_ids, list) else set()
    if not apply_all and not selected_ids:
        return jsonify({'error': 'itemIds or all=true is required'}), 400

    spec = _ADMIN_APPLY_HANDLERS.get(plan_op)
    if not spec:
        return jsonify({'error': f'apply is not supported for operation: {op}'}), 400
    # split/split-anthology need a file_id up front — validate before the job
    # starts rather than inside the handler (which would otherwise turn a
    # missing file_id into an async job error instead of a 400 response).
    if plan_op in ('split', 'split-anthology') and not _split_file_id(body):
        return jsonify({'error': f'file_id is required for {plan_op} apply'}), 400

    job_id = uuid.uuid4().hex[:8]
    handler = spec['handler']
    ok, msg = run_mod._run_job(spec['label'], lambda: handler(body, apply_all, selected_ids), action=f'admin-plan-{plan_op}', job_id=job_id)

    if not ok:
        return jsonify({'error': msg}), 409
    with run_mod._running_lock:
        queued = any(str(item.get('job_id')) == job_id for item in run_mod._queued_jobs)
    return jsonify({'ok': True, 'job_id': job_id, 'queued': queued})
