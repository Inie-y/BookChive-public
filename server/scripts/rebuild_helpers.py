"""
SCRIPT_CLASS: internal helper module (not a standalone script)
DESTRUCTIVE: rebuilds library output files for given file_ids (raw files untouched)
DRY_RUN_DEFAULT: n/a (module only; always applies when called)
MANAGE_REGISTERED: no (imported by split_series.py, split_anthology.py, etc.)

Shared rebuild helpers for scripts that create multiple raw files."""

from __future__ import annotations

from dataclasses import dataclass, field

from core.settings import RAW_DIR


@dataclass(frozen=True)
class RebuildIdsResult:
    changed: int = 0
    indexed_documents: int = 0
    rebuilt: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)


def rebuild_ids(file_ids: list[str], *, force: bool = True, print_progress: bool = True) -> RebuildIdsResult:
    """Rebuild several file_ids and refresh index/search once at the end."""
    if not file_ids:
        return RebuildIdsResult()

    from core.index_ops import sync_library_index
    from scripts.rebuild_library import rebuild_all

    changed_total = 0
    rebuilt: list[str] = []
    skipped: list[str] = []
    failed: dict[str, str] = {}

    if print_progress:
        print(f"\n라이브러리 재빌드: {len(file_ids)}개 파일...")

    for file_id in file_ids:
        if not ((RAW_DIR / f"{file_id}.txt").exists() or (RAW_DIR / f"{file_id}.thread.txt").exists()):
            skipped.append(file_id)
            if print_progress:
                print(f"  [SKIP] {file_id}: raw 없음")
            continue
        try:
            changed = rebuild_all(force=force, file_id=file_id, update_index=False)
            changed_total += changed
            rebuilt.append(file_id)
            if print_progress:
                print(f"  [OK] {file_id}  ({changed}개 변경)")
        except Exception as exc:
            failed[file_id] = str(exc)
            if print_progress:
                print(f"  [FAIL] {file_id}: {exc}")

    indexed_documents = 0
    if rebuilt:
        result = sync_library_index(ids=rebuilt)
        indexed_documents = result.documents
        if print_progress:
            print(f"[INDEX] refreshed once ({result.documents} documents from {result.items} items)")

    return RebuildIdsResult(
        changed=changed_total,
        indexed_documents=indexed_documents,
        rebuilt=rebuilt,
        skipped=skipped,
        failed=failed,
    )
