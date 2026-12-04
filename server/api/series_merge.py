"""Merge-suggestions routes: GET /api/series/suggestions, POST
/api/series/consolidate-group, POST /api/series/registry-reset, POST
/api/series/suggestions/ignore, GET /api/series/suggestions/ignored (what is hidden) and
POST /api/series/suggestions/unignore (bring one back).

Split out of api/series.py 2026-09-12 (size gate, step 2 of 2 -- step 1
was api/series_index_cache.py). Registers its routes onto api.series's
OWN Blueprint object (imported, not a second one), so every existing
`app.register_blueprint(series_api.bp)` call site -- app.py included --
and every test that does the same keeps working with zero changes.

Every shared cache/helper is reached through `series_mod.<name>`
(module-qualified attribute access on `import api.series as series_mod`,
never `from api.series import <name>`) so a test's existing
`monkeypatch.setattr(series_api, "<name>", ...)` still steers the routes
here -- patching an attribute on a module object is visible to any code
that reads that same attribute off that same module object, however it
got there. This is what let this split land with no test-file changes at
all; see devlogs/DEVLOG-2026-09.md, 2026-09-12, for the full reasoning
and the earlier split (series_index_cache.py) that had to retarget four
test files' monkeypatch targets because it did the opposite.
"""
import time

from flask import jsonify, request

import api.series as series_mod
from api.series import bp


def thread_suggestion_rows(ignored: set, ignored_members: dict) -> list[dict]:
    """Per-author series suggestions for thread books (threads are not index rows, so the builder above never sees them)."""
    from api.library_cache import _get_thread_meta
    from core.merge_suggestions import hidden_by_ignore
    from core.series_registry import file_series_index, get_series
    from core.thread_suggestions import build_thread_suggestions

    registry = file_series_index()
    return build_thread_suggestions(
        _get_thread_meta(set()),
        lambda key, ids: hidden_by_ignore(key, ids, ignored, ignored_members),
        lambda fid: registry.get(fid) or None,
        lambda sid: str((get_series(sid) or {}).get('title') or ''),
    )


def compute_ignored_suggestions() -> list[dict]:
    """The groups the user has ignored, as the suggestion rows they would be (so a mistaken Ignore can be
    undone). Computed with an empty ignore set and filtered to the ignored keys; ignored keys whose group
    no longer exists simply do not appear."""
    from core.library_index import load_library_index
    from core.merge_suggestions import build_consolidate_suggestions, hidden_by_ignore
    from core.overrides import load_merge_ignored, load_merge_ignored_members
    from core.series_registry import file_series_index

    ignored = load_merge_ignored()
    if not ignored:
        return []
    ignored_members = load_merge_ignored_members()
    registry = file_series_index()
    rows = build_consolidate_suggestions(
        load_library_index(), set(), series_mod.LIBRARY_DIR, series_mod._consolidate_reason,
        registry_of=lambda fid: registry.get(fid) or None,
    )
    rows += thread_suggestion_rows(set(), {})
    return [
        sg for sg in rows
        if hidden_by_ignore(sg.get('group_key', ''), sg.get('book_ids') or [], ignored, ignored_members)
    ]


def skipped_summary() -> dict:
    """What the suggestion pass cannot even look at, so it is shown instead of silently missing:
    works whose author is unknown are never suggested for a series (core.schema.is_unknown_author)."""
    from core.library_index import load_library_index
    from core.schema import is_unknown_author

    return {'unknown_author': sum(1 for b in load_library_index() if is_unknown_author(b.get('author')))}


def compute_suggestions() -> list[dict]:
    """The merge-suggestion groups for the whole library (~12 s uncached). Shared by the
    GET route below and the sync pass that pushes a snapshot to D1 for your-domain.example."""
    from core.library_index import load_library_index
    from core.overrides import load_merge_ignored, load_merge_ignored_members

    books = load_library_index()
    ignored = load_merge_ignored()
    ignored_members = load_merge_ignored_members()
    suggestions: list[dict] = []

    # Consolidation candidates: separate library entries with the same
    # platform series_id + author. Uses the already-loaded index instead
    # of scanning library/ dirs from disk (was 8+ seconds for 1000+
    # entries). Grouping logic lives in core.merge_suggestions.
    try:
        from core.merge_suggestions import build_consolidate_suggestions
        from core.series_registry import file_series_index

        # Load registry to distinguish between "already done" vs "need to merge" vs "add to existing"
        _registry_lookup = file_series_index()

        suggestions.extend(
            build_consolidate_suggestions(
                books,
                ignored,
                series_mod.LIBRARY_DIR,
                series_mod._consolidate_reason,
                registry_of=lambda fid: _registry_lookup.get(fid) or None,
                ignored_members=ignored_members,
            )
        )
    except Exception as e:
        # Don't break the whole suggestions response if consolidation
        # scan fails, but make the failure observable instead of
        # silently returning fewer suggestions than expected.
        print(f'[WARN] series_suggestions: consolidation candidate scan failed: {e}')

    # The old "verify-consolidated" suggestion kind (already-merged
    # consolidated.flag groups needing human confirm/split) was removed
    # from the web path -- it re-ran plan_group() over every one of the
    # ~306 remaining consolidated.flag dirs on each cache miss. Those legacy
    # entries were all un-merged since (no consolidated.flag is left) and the
    # migration script was deleted. See devlogs/DEVLOG-2026-09.md, 2026-09-06.

    try:
        suggestions.extend(thread_suggestion_rows(ignored, ignored_members))
    except Exception as e:
        print(f'[WARN] series_suggestions: thread suggestions failed: {e}')

    # Attach per-book metadata for the detail view in the UI.
    try:
        book_lookup = series_mod._book_lookup_from_index(series_mod.LIBRARY_DIR)
        for sg in suggestions:
            if 'books_meta' in sg:
                continue
            sg['books_meta'] = series_mod._suggestion_book_meta(sg.get('book_ids') or [], book_lookup)
    except Exception as e:
        # enrichment failure must not break the suggestion list, but must not be silent either
        print(f'[WARN] series_suggestions: book metadata enrichment failed: {e}')
    return suggestions


@bp.route('/api/series/suggestions', methods=['GET'])
def series_suggestions():
    """Return consolidation-candidate groups for the merge tab.

    Separate library entries that share the same platform series_id + author
    (core.merge_suggestions.build_consolidate_suggestions) — accepting one
    registers the group as a core.series_registry series. The old fuzzy
    title/name/subtitle suggestion kind (core.cluster.get_merge_suggestions)
    was removed 2026-09-06 along with its /api/series/suggestions/accept
    apply route — see devlogs/DEVLOG-2026-09.md.
    """
    key = series_mod._suggestions_cache_key()
    cached = series_mod._suggestions_cache
    force = request.args.get('fresh') in ('1', 'true')
    if cached is not None:
        cached_key, cached_at, cached_data = cached
        if cached_key == key and (time.monotonic() - cached_at) < series_mod._SUGGESTIONS_TTL:
            return jsonify({'suggestions': cached_data, 'total': len(cached_data), 'cached': True, 'skipped': skipped_summary()})
        # Stale-while-revalidate: only index.json moved (or the TTL passed) and the registry is the same, so the
        # previous list is still almost right. Answer at once; recompute in the background. A registry change
        # (Merge, series edit) or ?fresh=1 still recomputes before answering.
        if not force and cached_key[0] == key[0]:
            series_mod._refresh_suggestions_in_background()
            return jsonify({'suggestions': cached_data, 'total': len(cached_data), 'cached': True, 'stale': True, 'skipped': skipped_summary()})

    if not force:
        # A warm-up / background refresh is already computing exactly this: wait for it instead of computing a second
        # copy next to it (both used to finish after 21 s instead of one after 14 s).
        waited = series_mod._wait_for_suggestions_refresh()
        if waited is not None:
            return jsonify({'suggestions': waited, 'total': len(waited), 'cached': True, 'skipped': skipped_summary()})

    try:
        suggestions = compute_suggestions()
        series_mod._suggestions_cache = (key, time.monotonic(), suggestions)
        return jsonify({'suggestions': suggestions, 'total': len(suggestions), 'skipped': skipped_summary()})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# The /api/series/candidate-books route (+ _candidate_book_row /
# _detect_platform / _format_modified_date) was removed 2026-09-06 with the
# MergePanel member add/exclude sub-panel it fed. See devlogs/DEVLOG-2026-09.md.


# The /api/series/suggestions/accept route (+ _resolve_confirmed_series_id /
# _apply_series_id_overrides / _reindex_books / _register_series_if_new) was
# removed 2026-09-06 with the fuzzy suggestion kind it applied. Every merge
# now goes through /api/series/consolidate-group below (register a
# series_registry group). See devlogs/DEVLOG-2026-09.md.


def _accept_thread_group(book_ids: list[str], author: str, series_name: str, before: list | None):
    """Accept a per-author thread suggestion: the threads are registered as one custom series (nothing on disk moves)."""
    from api.cloud_sync import _push_books_if_enabled
    from api.shared import _invalidate_library_cache
    from core.series_registry import file_series_index
    from core.thread_suggestions import register_thread_group

    if not all(b.startswith('threads:') for b in book_ids):
        return jsonify({'error': 'a thread suggestion holds thread books only'}), 400
    registry = file_series_index()
    try:
        result = register_thread_group(book_ids, series_name or f"{author}'s Thread", author, lambda fid: registry.get(fid) or None)
    except (ValueError, LookupError) as e:
        return jsonify({'error': str(e)}), 400
    _invalidate_library_cache()
    series_mod._republish_after_merge(before, set(book_ids))
    _push_books_if_enabled()                              # the phone's thread rows carry the series now
    return jsonify({'ok': True, 'merged': 1, 'already_done': False, 'index_cleanup_failed': False,
                    'partial_failure': False, 'warnings': [], 'series_id': result['series_id']})


@bp.route('/api/series/consolidate-group', methods=['POST'])
def consolidate_group():
    """Confirm one series suggestion for a specific (author, series_key) group: registers its
    entries as one core.series_registry series (consolidate_by_ids). Every entry keeps its own
    library/raw file -- nothing is merged, rewritten or moved. series_registry_merge()
    (api/series.py) is the other action: it joins two registry records."""
    guard = series_mod._require_admin_for_remote_mutation()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    author = str(data.get('author') or '').strip()
    series_key = str(data.get('series_key') or '').strip()
    if not author or not series_key:
        return jsonify({'error': 'author and series_key required'}), 400
    book_ids = [str(b).strip() for b in (data.get('book_ids') or []) if str(b).strip()]
    if not book_ids:
        # Whole-library auto-scan-and-apply (no explicit book_ids) was removed —
        # see DEVLOG dated log 2026-07-28. Merges must go through a reviewed
        # entryIds list (MergePanel's suggestion accept, or /api/admin/ops/
        # consolidate-dry preview+apply), never an unreviewed re-scan.
        return jsonify({'error': 'book_ids required — review a merge suggestion and pass its entryIds'}), 400
    series_name = str(data.get('series_name') or '').strip()
    before = series_mod._valid_cached_suggestions()      # the list as it was before this write
    if series_key.startswith('thread:'):
        return _accept_thread_group(book_ids, author, series_name, before)
    try:
        from api.shared import _invalidate_library_cache
        from core.library_index import invalidate_index_cache
        from scripts.consolidate_series import consolidate_by_ids

        result = consolidate_by_ids(book_ids, apply=True, title_override=series_name or None)
        merged = result["merged"]
        already_done = result["already_done"]
        index_cleanup_failed = result.get("index_cleanup_failed", False)
        # consolidate_by_ids() now reports non-fatal post-write step failures
        # (UUID pre-collect / DB update / identity absorption / index
        # refresh) instead of only print()ing them -- devlogs/TODO.md
        # [Cleaning], found 2026-08-19, surfaced here 2026-08-27.
        partial_failure = result.get("partial_failure", False)

        # _consolidate_entries() already updated index.json incrementally
        # (remove_index_item for absorbed entries, upsert_index_item for the
        # canonical entry) — no full write_library_index() rescan needed here.
        invalidate_index_cache()
        _invalidate_library_cache()
        if merged or already_done:
            # Drop only the accepted suggestion from the cached list; a full recompute took 5-13 s per Merge.
            series_mod._republish_after_merge(before, set(book_ids))
            # The members' index rows must carry the new series (the phone/reader read them), but the index
            # write runs in the background so the click is not slowed down.
            patched = series_mod._suggestions_cache[2] if series_mod._suggestions_cache else None
            series_mod._refresh_series_index_async(
                list(dict.fromkeys([*book_ids, *result.get("refresh_ids", [])])), keep_suggestions=patched)
        else:
            series_mod._invalidate_suggestions_cache()
        return jsonify({
            'ok': True,
            'merged': merged,
            'already_done': already_done,
            'index_cleanup_failed': index_cleanup_failed,
            'partial_failure': partial_failure,
            'warnings': result.get("warnings", []),
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# The /api/series/consolidated/confirm and /split routes were removed
# (devlogs/DEVLOG-2026-09.md, 2026-09-06). They were the only HTTP callers of
# scripts.rebuild_library.rebuild_all() and re-ran plan_group() over every
# consolidated.flag dir via build_consolidated_review_suggestions() on the
# suggestions route. The legacy consolidated.flag entries they served were all
# un-merged since, so the CLI that did it (migrate_consolidated_flag.py) is gone.


@bp.route('/api/series/registry-reset', methods=['POST'])
def series_registry_reset():
    """Delete all series registry JSON files so consolidation candidates are re-detected fresh."""
    guard = series_mod._require_admin_for_remote_mutation()
    if guard:
        return guard
    return jsonify(series_mod._reset_registry_and_invalidate())


def _group_key_request():
    """(error response or None, the JSON body, its group_key) for a write about one suggestion group."""
    guard = series_mod._require_admin_for_remote_mutation()
    if guard:
        return guard, {}, ''
    data = request.get_json(silent=True) or {}
    group_key = str(data.get('group_key') or '').strip()
    if not group_key:
        return (jsonify({'error': 'group_key required'}), 400), data, ''
    return None, data, group_key


@bp.route('/api/series/suggestions/ignore', methods=['POST'])
def series_suggestions_ignore():
    """User dismissed a merge suggestion. Record the group_key so it won't reappear."""
    problem, data, group_key = _group_key_request()
    if problem:
        return problem
    try:
        from core.overrides import (
            load_merge_ignored, load_merge_ignored_members, save_merge_ignored, save_merge_ignored_members,
        )
        before = series_mod._valid_cached_suggestions()
        keys = load_merge_ignored()
        keys.add(group_key)
        save_merge_ignored(keys)
        # Remember WHICH files were ignored: the group comes back when it gains one (a new chapter, a side story).
        member_ids = [str(i) for i in (data.get('book_ids') or []) if i]
        if not member_ids:
            member_ids = next((list(sg.get('book_ids') or []) for sg in (before or []) if sg.get('group_key') == group_key), [])
        if member_ids:
            snapshots = load_merge_ignored_members()
            snapshots[group_key] = set(member_ids)
            save_merge_ignored_members(snapshots)
        series_mod._drop_cached_suggestion(before, group_key)
        return jsonify({'ok': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bp.route('/api/series/suggestions/ignored', methods=['GET'])
def series_suggestions_ignored():
    """The ignored suggestion groups (title, author, members), for the "Ignored" list on the Merge tab."""
    try:
        rows = compute_ignored_suggestions()
        slim = [
            {k: sg.get(k) for k in ('group_key', 'series_title', 'author', 'kind', 'book_ids', 'titles')}
            for sg in rows
        ]
        return jsonify({'ignored': slim, 'total': len(slim)})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@bp.route('/api/series/suggestions/unignore', methods=['POST'])
def series_suggestions_unignore():
    """Undo an Ignore: the group_key is forgotten, so the group shows up in the suggestions again."""
    problem, data, group_key = _group_key_request()
    if problem:
        return problem
    try:
        from core.overrides import (
            load_merge_ignored, load_merge_ignored_members, save_merge_ignored, save_merge_ignored_members,
        )
        keys = load_merge_ignored()
        was_ignored = group_key in keys
        keys.discard(group_key)
        save_merge_ignored(keys)
        snapshots = load_merge_ignored_members()
        if snapshots.pop(group_key, None) is not None:
            save_merge_ignored_members(snapshots)
        series_mod._invalidate_suggestions_cache()
        return jsonify({'ok': True, 'was_ignored': was_ignored})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
