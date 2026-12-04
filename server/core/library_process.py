"""Rebuild library/<file_id>/ from raw/ (raw -> pipeline -> output.txt + metadata.json).

Lives in core/ instead of server/db.py because db.py eagerly imports SQLAlchemy
(+ binds an engine and imports mobile_reader) at module load -- ~1.4s that every
fresh browser-extension native-host process paid just to reach this function,
which never touches the ORM. db.py re-exports both names, so every existing
`from db import process_library_file` / `db.process_library_file` caller is
unchanged.
"""
from pathlib import Path


def _holds_merged_content(file_id: str) -> bool:
    from core.file_state import holds_merged_content
    return holds_merged_content(file_id)


def process_library_file(file_id: str, update_index: bool = True, raw_path: Path | None = None) -> bool:
    """raw/{file_id}.txt → 파이프라인 → library/{file_id}/output.txt + metadata.json.

    반환: 처리 성공 여부.
    update_index=False 이면 index.json / library.db 갱신 생략 (일괄 rebuild 시 마지막에 한 번만).
    raw_path를 명시하면 file_id 기준 탐색을 건너뛰고 그 경로를 그대로 쓴다 — library
    폴더명이 raw 파일명과 다른 id 스킴 드리프트 항목(과거 해시 스킴 변경 잔재)을
    처리할 때 쓴다. ([Cleaning] TODO: 예전엔 이 케이스마다 이 함수 내부 7단계
    로직을 통째로 복붙한 별도 스크립트로 우회해야 했음.)
    """
    from core.settings import RAW_DIR
    from core.raw_metadata import load_raw
    from core import book_text
    from core.library_store import discard_unbuilt_entity_dir, ensure_entity_dir
    from core.book_metadata import write_book_metadata

    # Single write-point guard (2026-10-01): regenerating a merged canonical
    # from its single-post raw silently drops every absorbed chapter. Used to
    # be checked by only 4 of 12 callers.
    if _holds_merged_content(file_id):
        print(f'[process_library_file] SKIP {file_id}: holds merged chapters its raw does not '
              f'(core.file_state.holds_merged_content) -- refusing to regenerate from raw')
        return False

    if raw_path is not None:
        if not raw_path.exists():
            print(f'[process_library_file] raw 파일 없음: {raw_path}')
            return False
    else:
        # raw 파일 탐색
        for ext in ('.txt', '.thread.txt'):
            candidate = RAW_DIR / f'{file_id}{ext}'
            if candidate.exists():
                raw_path = candidate
                break
        if raw_path is None:
            print(f'[process_library_file] raw 파일 없음: {file_id}')
            return False

    try:
        load_raw(raw_path)
        entity = ensure_entity_dir(file_id)

        # Assign UUID to source raw file on first processing; keep it stable forever
        try:
            from core.identity import assign_uuid, db_register
            _uuid = assign_uuid(raw_path)
            db_register(_uuid, file_id)
        except Exception as _uuid_exc:
            print(f'[process_library_file] UUID assign skipped ({file_id}): {_uuid_exc}')

        # raw → items → pipeline → output
        from core.merge import parse_existing_output
        from core.output_render import build_output_text
        from core.pipeline import run_pipeline

        items = parse_existing_output(raw_path)
        if not items:
            print(f'[process_library_file] 파싱 실패 (챕터 없음): {file_id}')
            discard_unbuilt_entity_dir(file_id)
            return False

        all_items = run_pipeline(items)

        out_path = entity.output_path
        merged_text, _warnings = build_output_text(all_items, output_path=out_path)
        book_text.write(out_path, merged_text)

        # Apply user edits on top of fresh pipeline output
        from core.patches import apply_patches
        apply_patches(file_id, out_path)

        write_book_metadata(out_path)

        if update_index:
            from core.library_index import write_library_index
            from core.library_search import upsert_search_document
            items_idx = write_library_index()
            indexed_item = next(
                (item for item in items_idx if str(item.get("file_id") or item.get("id") or "") == file_id),
                None,
            )
            if indexed_item:
                upsert_search_document(indexed_item)

        return True
    except Exception as exc:
        print(f'[process_library_file] 오류 {file_id}: {exc}')
        discard_unbuilt_entity_dir(file_id)   # no half-made folder (nothing is removed if output.txt exists)
        return False
