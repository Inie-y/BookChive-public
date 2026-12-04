"""Duplicate-chapter cleanup for existing output files.

Split out of organize_helpers/structure.py (structure.py grew past the
size gate -- see devlogs/TODO.md structure.py split-plan entry,
2026-08-16). Used to also contain a cross-file group-merge path
(consolidate_existing_output_groups() and friends) that ran with no
suggestion/review step and no consolidated.flag/absorption-record trail --
removed 2026-08-27 (devlogs/TODO.md, devlogs/DEVLOG-2026-08.md): every
merge of separate library entries must go through the admin-reviewed
scripts/consolidate_series.py::consolidate_by_ids() path now. Only the
within-a-single-file duplicate-chapter cleanup below survives here.
"""
from pathlib import Path

from core.file_inventory import text_files
from core.merge import cleanup_duplicate_chapters
from core.settings import RAW_DIR


def cleanup_all_duplicate_chapters(paths=None, progress_callback=None):
    """output 폴더 전체(또는 paths 목록)에서 중복 챕터를 일괄 정리한다.
    Returns {'fixed': int, 'removed_total': int, 'errors': list}
    """
    targets = [Path(p) for p in paths] if paths else text_files(RAW_DIR)
    fixed = 0
    removed_total = 0
    errors = []
    for i, p in enumerate(targets, 1):
        if progress_callback:
            progress_callback(
                message=f'중복 챕터 정리 중 ({i}/{len(targets)})',
                detail=p.name,
                value=i,
                maximum=len(targets),
            )
        try:
            changed, n, err = cleanup_duplicate_chapters(p)
            if err and not changed:
                continue
            if changed:
                fixed += 1
                removed_total += n
        except Exception as e:
            errors.append(f'{p.name}: {e}')
    return {'fixed': fixed, 'removed_total': removed_total, 'errors': errors}
