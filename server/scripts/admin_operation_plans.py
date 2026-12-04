"""
SCRIPT_CLASS: internal helper module (not a standalone script)
DESTRUCTIVE: no (builds OperationPlan dicts only; execution is done by callers)
DRY_RUN_DEFAULT: n/a (module only)
MANAGE_REGISTERED: no (imported by api/run.py for Admin operation dispatch)

Structured Admin OperationPlan producers for legacy organize operations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from organize import (
    rename_outputs_from_headers,
    retag_existing_outputs,
)
from scripts.clear_locked_content import process_file_id
from core.settings import RAW_DIR
from core.raw_metadata import split_front_matter
from scripts.clear_locked_content import _is_locked

PLAN_PREVIEW_LIMIT = 200


from scripts._plan_common import plan_item_id as _item_id


def build_rename_plan() -> dict[str, Any]:
    summaries = rename_outputs_from_headers(dry_run=True, max_candidates=PLAN_PREVIEW_LIMIT)
    items = []
    for summary in summaries:
        path = Path(summary["path"])
        target = Path(summary["target"])
        items.append({
            "itemId": _item_id("rename", str(path)),
            "targetId": path.name,
            "title": path.name,
            "summary": f"{path.name} -> {target.name}",
            "before": {"path": str(path), "name": path.name},
            "after": {"target": str(target), "name": target.name, "chapterCount": summary.get("count", 0)},
            "actions": [f"rewrite output using header metadata", f"rename to {target.name}"],
            "warnings": [],
            "applyArgs": {"path": str(path)},
            "status": "pending",
        })
    return {
        "planId": _item_id("rename-plan", "|".join(str(i["before"]["path"]) for i in items)),
        "opId": "rename",
        "title": "Rename from headers",
        "summary": f"{len(items)} rename candidate(s)",
        "risk": "medium",
        "items": items,
        "warnings": [f"preview limited to first {PLAN_PREVIEW_LIMIT} candidate(s)"] if len(items) >= PLAN_PREVIEW_LIMIT else [],
    }


def apply_rename_plan(paths: set[str]) -> int:
    summaries = rename_outputs_from_headers(dry_run=False, include_paths=paths)
    return len(summaries)


def build_retag_plan() -> dict[str, Any]:
    _report_path, reports = retag_existing_outputs(dry_run=True, limit=PLAN_PREVIEW_LIMIT)
    items = []
    for report in reports:
        path = Path(report["path"])
        old_tags = report.get("old_tags") or []
        new_tags = report.get("new_tags") or []
        old_cands = report.get("old_candidate_tags") or []
        new_cands = report.get("new_candidate_tags") or []
        items.append({
            "itemId": _item_id("retag", str(path)),
            "targetId": path.name,
            "title": path.name,
            "summary": f"tags {len(old_tags)}->{len(new_tags)}, candidates {len(old_cands)}->{len(new_cands)}",
            "before": {"path": str(path), "tags": old_tags, "candidateTags": old_cands},
            "after": {"tags": new_tags, "candidateTags": new_cands},
            "actions": ["rewrite generated tags/candidate tags"],
            "warnings": [],
            "applyArgs": {"path": str(path)},
            "status": "pending",
        })
    return {
        "planId": _item_id("retag-plan", "|".join(str(i["before"]["path"]) for i in items)),
        "opId": "retag",
        "title": "Retag outputs",
        "summary": f"{len(items)} file(s) would change",
        "risk": "medium",
        "items": items,
        "warnings": [f"preview limited to first {PLAN_PREVIEW_LIMIT} file(s)"] if len(reports) >= PLAN_PREVIEW_LIMIT else [],
    }


def apply_retag_plan(paths: set[str]) -> int:
    _report_path, reports = retag_existing_outputs(dry_run=False, include_paths=paths)
    return len(reports)


def _locked_targets(file_ids: list[str] | None = None) -> list[str]:
    if file_ids:
        return file_ids
    targets = []
    for raw_path in sorted(RAW_DIR.glob("*.txt")):
        text = raw_path.read_text(encoding="utf-8", errors="replace")
        meta, _ = split_front_matter(text)
        if _is_locked(str(meta.get("body_blocks") or "")):
            fid = raw_path.stem
            if fid.endswith(".thread"):
                fid = fid[:-len(".thread")]
            targets.append(fid)
    return targets


def build_clear_locked_plan(file_ids: list[str] | None = None) -> dict[str, Any]:
    items = []
    warnings = []
    for fid in _locked_targets(file_ids):
        result = process_file_id(fid, apply=False)
        status = result.get("status")
        if status == "ERROR":
            warnings.append(f"{fid}: {result.get('msg')}")
            continue
        if status != "DRY-RUN":
            continue
        items.append({
            "itemId": _item_id("clear-locked-content", fid),
            "targetId": fid,
            "title": fid,
            "summary": str(result.get("msg") or ""),
            "before": {"fileId": fid},
            "after": {"placeholder": "LOCKED CONTENT"},
            "actions": ["backup raw file", "replace wrong locked body with placeholder", "rebuild library entry"],
            "warnings": [],
            "applyArgs": {"fileId": fid},
            "status": "pending",
        })
    return {
        "planId": _item_id("clear-locked-plan", "|".join(i["targetId"] for i in items)),
        "opId": "clear-locked-content",
        "title": "Clear locked content",
        "summary": f"{len(items)} locked raw file(s) can be cleaned",
        "risk": "high",
        "items": items,
        "warnings": warnings,
    }


def apply_clear_locked_plan(file_ids: set[str]) -> tuple[int, int]:
    cleaned = 0
    skipped = 0
    for fid in file_ids:
        result = process_file_id(fid, apply=True)
        if result.get("status") == "CLEANED":
            cleaned += 1
        else:
            skipped += 1
        print(f"[{result.get('status')}] {fid}: {result.get('msg')}")
    if cleaned:
        from core.library_index import write_library_index
        write_library_index()
    return cleaned, skipped


def build_backfill_covers_plan() -> dict[str, Any]:
    from scripts.backfill_covers import build_backfill_covers_plan as _build
    return _build(limit=PLAN_PREVIEW_LIMIT)


def apply_backfill_covers_plan(file_ids: set[str]) -> int:
    from scripts.backfill_covers import apply_backfill_covers
    return apply_backfill_covers(file_ids)


def build_encoding_health_plan() -> dict[str, Any]:
    from core.encoding_health import scan_encoding_health

    issues = scan_encoding_health(limit=PLAN_PREVIEW_LIMIT)
    items = []
    repairable = 0
    for issue in issues:
        actions = []
        warnings = list(issue.reasons)
        if issue.repair == "remove_singleton_question_artifacts":
            repairable += 1
            actions = [
                "remove repeated singleton '?' artifact lines",
                "rebuild this library entry",
            ]
        else:
            actions = ["review manually or recrawl/reimport from source"]
            warnings.append("not auto-repairable")
        items.append({
            "itemId": _item_id("encoding-health", issue.file_id),
            "targetId": issue.file_id,
            "title": issue.file_id,
            "summary": f"{issue.severity}: " + "; ".join(issue.reasons[:2]),
            "before": {
                "path": str(issue.path),
                "preview": issue.preview,
                "repair": issue.repair,
            },
            "after": {"repair": issue.repair or "manual-review"},
            "actions": actions,
            "warnings": warnings,
            "applyArgs": {"fileId": issue.file_id},
            "status": "pending",
        })
    return {
        "planId": _item_id("encoding-health-plan", "|".join(i["targetId"] for i in items)),
        "opId": "encoding-health",
        "title": "Encoding health",
        "summary": f"{len(items)} issue(s), {repairable} auto-repairable",
        "risk": "high" if repairable else "medium",
        "items": items,
        "warnings": [f"preview limited to first {PLAN_PREVIEW_LIMIT} raw file(s)"] if len(issues) >= PLAN_PREVIEW_LIMIT else [],
    }


def apply_encoding_health_plan(file_ids: set[str]) -> tuple[int, int]:
    from core.encoding_health import repair_singleton_question_artifacts
    from db import process_library_file
    from core.library_index import upsert_index_item
    from core.library_search import upsert_search_document

    changed_ids = repair_singleton_question_artifacts(file_ids)
    rebuilt = 0
    for file_id in changed_ids:
        if process_library_file(file_id, update_index=False):
            rebuilt += 1
            item = upsert_index_item(file_id)
            if item:
                upsert_search_document(item)
    skipped = len(file_ids - set(changed_ids))
    return rebuilt, skipped
