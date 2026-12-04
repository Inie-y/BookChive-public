import json
import logging
import os
import threading
import time
from pathlib import Path

_log = logging.getLogger(__name__)

try:
    from sqlalchemy import (
        create_engine, MetaData, Table, Column, String, Text, Integer, BigInteger,
        select, insert, update, delete, Index
    )
except ImportError as exc:
    raise ImportError(
        'SQLAlchemy is required for database support. Install it with: pip install sqlalchemy'
    ) from exc

from core.settings import RAW_DIR
from core.db_paths import resolve_bookchive_db_path, output_files_id_variants
from core.file_inventory import text_files
from mobile_reader import parse_book, parse_book_header

DATABASE_URL = os.getenv(
    'BOOKCHIVE_DATABASE_URL',
    f'sqlite:///{resolve_bookchive_db_path().as_posix()}'
)

connect_args = {}
if DATABASE_URL.startswith('sqlite:'):
    connect_args['check_same_thread'] = False

engine = create_engine(
    DATABASE_URL,
    future=True,
    echo=False,
    pool_pre_ping=True,
    connect_args=connect_args,
)

metadata = MetaData()
output_files = Table(
    'output_files', metadata,
    Column('id', String(512), primary_key=True),
    Column('file_name', String(1024), nullable=False),
    Column('title', String(1024)),
    Column('author', String(512)),
    Column('tags', Text),
    Column('modified', BigInteger),
    Column('file_size', BigInteger, default=0),
    Column('chapter_count', Integer),
    Column('adult', Integer, default=0),
    Column('path', String(2048), nullable=False),
    Column('fandom', String(512), default=''),
    Column('pairing', Text, default='[]'),
)
Index('idx_output_files_author', output_files.c.author)
Index('idx_output_files_title', output_files.c.title)


def _serialize_tags(tags):
    try:
        return json.dumps(list(tags or []), ensure_ascii=False)
    except Exception:
        return '[]'


def _deserialize_tags(value):
    try:
        return json.loads(value or '[]')
    except Exception:
        return []


def init_db():
    metadata.create_all(engine)
    # 기존 DB에 adult 컬럼이 없으면 추가 (스키마 마이그레이션)
    # ALTER TABLE 성공 = 처음 추가된 것 → 캐시된 행 삭제해서 모든 파일 재파싱 강제
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql('ALTER TABLE output_files ADD COLUMN adult INTEGER DEFAULT 0')
            conn.exec_driver_sql('DELETE FROM output_files')
    except Exception:
        pass  # 이미 컬럼이 존재하면 무시
    for col_sql in (
        "ALTER TABLE output_files ADD COLUMN fandom TEXT DEFAULT ''",
        "ALTER TABLE output_files ADD COLUMN pairing TEXT DEFAULT '[]'",
        "ALTER TABLE output_files ADD COLUMN merge_policy TEXT DEFAULT ''",
        "ALTER TABLE output_files ADD COLUMN merge_policy_reason TEXT DEFAULT ''",
        "ALTER TABLE output_files ADD COLUMN merge_policy_set_at INTEGER DEFAULT 0",
        "ALTER TABLE output_files ADD COLUMN file_size INTEGER DEFAULT 0",
        "ALTER TABLE output_files ADD COLUMN status TEXT DEFAULT ''",
        "ALTER TABLE output_files ADD COLUMN updated_at INTEGER DEFAULT 0",
        "ALTER TABLE output_files ADD COLUMN error_msg TEXT DEFAULT ''",
        "ALTER TABLE output_files ADD COLUMN dirty INTEGER DEFAULT 0",
        "ALTER TABLE output_files ADD COLUMN source_status TEXT DEFAULT ''",
        "ALTER TABLE output_files ADD COLUMN source_checked_at INTEGER DEFAULT 0",
    ):
        try:
            with engine.begin() as conn:
                conn.exec_driver_sql(col_sql)
        except Exception:
            pass

    # bookchive.db tables owned by core/ modules (identity, auth_store)
    try:
        from core.db_schema import ensure_all_tables as _ensure_all
        _ensure_all()
    except Exception as _e:
        _log.warning("ensure_all_tables failed (core/db_schema): %s", _e)


def mark_pending_for_file(file_id: str) -> None:
    """output_files 행을 'pending'(재처리 대기)으로 표시.

    output_files.id는 raw 파일명에 확장자가 포함된 값(예: 'X_ae1b1d9e.txt',
    스레드는 '<handle>.thread.txt')인데 호출자는 앱 전역에서 쓰는 확장자
    없는 file_id를 넘긴다 — set_merge_policy()와 동일한 이유로 세 변형
    전부와 매치한다(DEVLOG Architecture P2). 매치되는 행이 없으면(아직
    한 번도 색인 안 된 file_id) 최소 placeholder 행을 새로 만든다 —
    mark_pending_for_file 호출 자체가 "이 id는 재처리 대기 중"이라는
    유일한 기록이 되므로 조용히 버리면 안 된다.
    """
    global _records_cache_signature
    file_id = str(file_id or "").strip()
    if not file_id:
        raise ValueError("file_id is required")

    from core.library_constants import is_wellformed_file_id
    if not is_wellformed_file_id(file_id):
        # A raw title / '[author] title' display string, not a real id --
        # creating a placeholder output_files row under it is how the stale
        # garbage-id rows got there (devlogs/DEVLOG-2026-09.md). Refuse
        # loudly (the caller passed a bad id) rather than write more.
        import sys
        print(
            f"[db] REFUSED mark_pending_for_file: malformed file_id {file_id!r} "
            f"-- not creating a placeholder output_files row",
            file=sys.stderr,
        )
        return

    now_ms = int(time.time() * 1000)
    variants = output_files_id_variants(file_id)
    with engine.begin() as conn:
        result = conn.exec_driver_sql(
            "UPDATE output_files SET status='pending', dirty=1, error_msg='', updated_at=?"
            " WHERE id=? OR id=? OR id=?",
            (now_ms, *variants),
        )
        if result.rowcount == 0:
            conn.exec_driver_sql(
                "INSERT INTO output_files"
                " (id, file_name, title, author, tags, modified, file_size, chapter_count,"
                "  adult, path, fandom, pairing, status, updated_at, error_msg, dirty)"
                " VALUES (?, ?, ?, ?, '[]', 0, 0, 0, 0, '', '', '[]', 'pending', ?, '', 1)",
                (f"{file_id}.txt", f"{file_id}.txt", file_id, "Unknown", now_ms),
            )

    with _records_cache_lock:
        _records_cache_signature = None


def clear_pending_for_file(file_id: str) -> None:
    """mark_pending_for_file()의 역 — 재처리 성공 후 pending/dirty 해제.

    scripts/reprocess_pending.py가 raw/에서 성공적으로 재처리한 직후 호출.
    refresh_output_db()는 디스크 mtime/size만 보고 행을 갱신하며 status/
    dirty 컬럼은 건드리지 않으므로(변경 시 values dict에 포함 안 됨), 이걸
    명시적으로 호출하지 않으면 재처리에 성공해도 pending 표시가 영원히
    안 지워진다.
    """
    global _records_cache_signature
    file_id = str(file_id or "").strip()
    if not file_id:
        raise ValueError("file_id is required")

    with engine.begin() as conn:
        conn.exec_driver_sql(
            "UPDATE output_files SET status='', dirty=0, error_msg=''"
            " WHERE id=? OR id=? OR id=?",
            output_files_id_variants(file_id),
        )

    with _records_cache_lock:
        _records_cache_signature = None


def mark_all_dirty(reason: str = "") -> int:
    """output_files 전체 행을 'pending'으로 일괄 표시(scripts/full_rebuild.py 전용).

    mark_pending_for_file()과 같은 컬럼 세트를 쓰지만 대상이 테이블 전체라
    행마다 루프 도는 대신 단일 벌크 UPDATE로 처리한다. 반환값은 갱신된
    행 수.
    """
    global _records_cache_signature
    now_ms = int(time.time() * 1000)
    with engine.begin() as conn:
        result = conn.exec_driver_sql(
            "UPDATE output_files SET status='pending', dirty=1, error_msg=?, updated_at=?",
            (reason or "", now_ms),
        )
        count = result.rowcount

    with _records_cache_lock:
        _records_cache_signature = None

    return count


def mark_source_status(book_id: str, status: str, error_msg: str = "") -> None:
    """output_files에 source_status / error_msg / source_checked_at 기록.

    output_files.id는 확장자가 붙은 값('X.txt'/'X.thread.txt')인데 호출자
    (scripts/recrawl_from_raw.py)는 확장자 없는 file_id를 넘긴다 —
    set_merge_policy()/mark_pending_for_file()과 동일한 ID 스킴 불일치라
    세 변형 전부와 매치한다(DEVLOG Architecture P2). 이 매칭이 없었을 때는
    WHERE id=?가 프로덕션에서 단 한 번도 매치되지 않아(실측: 1290행 전부
    .txt suffix, source_status가 설정된 행 0개) 재크롤 확인 배지가 항상
    빈 상태였다.
    """
    import time
    try:
        now = int(time.time())
        msg = error_msg[:2000] if error_msg else ""
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "UPDATE output_files SET source_status=?, error_msg=?, source_checked_at=?"
                " WHERE id=? OR id=? OR id=?",
                (status, msg, now, *output_files_id_variants(book_id)),
            )
    except Exception as _e:
        _log.warning("mark_source_status failed for %s: %s", book_id, _e)


def get_source_status_map() -> dict:
    """id → {'status': str, 'msg': str} 반환. ok / 빈 항목은 제외."""
    try:
        with engine.begin() as conn:
            rows = conn.exec_driver_sql(
                "SELECT id, source_status, error_msg FROM output_files"
                " WHERE source_status != '' AND source_status != 'ok'"
            ).fetchall()
        return {r[0]: {'status': r[1], 'msg': r[2] or ''} for r in rows}
    except Exception as _e:
        _log.warning("get_source_status_map failed: %s", _e)
        return {}


def set_merge_policy(book_id: str, policy: str, reason: str = "") -> None:
    """output_files 테이블에 merge_policy 기록. policy='' 이면 해제.

    output_files.id는 raw 파일명에 확장자가 포함된 값(예: 'X_ae1b1d9e.txt')인데
    호출자(api/series.py)는 앱 전역에서 쓰는 확장자 없는 file_id를 넘긴다 —
    두 스킴이 달라 WHERE id=?가 항상 0행 매치라 조용히 아무것도 안 바뀌던
    문제(DEVLOG Architecture P2: ID 스킴 4개 공존 참고). id 자체, '.txt',
    '.thread.txt' 세 변형 전부와 매치하도록 수정.
    """
    import time
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "UPDATE output_files SET merge_policy=?, merge_policy_reason=?, merge_policy_set_at=?"
            " WHERE id=? OR id=? OR id=?",
            (policy, reason, int(time.time()), *output_files_id_variants(book_id)),
        )


def query_merge_policy(policy: str = "no_merge") -> list[dict]:
    """병합 정책이 설정된 항목 조회. policy='' 이면 전체."""
    with engine.begin() as conn:
        if policy:
            rows = conn.exec_driver_sql(
                "SELECT id, title, author, merge_policy, merge_policy_reason, merge_policy_set_at"
                " FROM output_files WHERE merge_policy=? ORDER BY merge_policy_set_at DESC",
                (policy,),
            ).fetchall()
        else:
            rows = conn.exec_driver_sql(
                "SELECT id, title, author, merge_policy, merge_policy_reason, merge_policy_set_at"
                " FROM output_files WHERE merge_policy != '' ORDER BY merge_policy_set_at DESC",
            ).fetchall()
    return [
        {"id": r[0], "title": r[1], "author": r[2],
         "merge_policy": r[3], "reason": r[4], "set_at": r[5]}
        for r in rows
    ]


from core.library_process import _holds_merged_content, process_library_file  # noqa: E402,F401  (re-export)


def _scan_output_files():
    return text_files(RAW_DIR)


_records_cache_lock = threading.Lock()
_records_cache_signature = None
_records_cache_rows = None
_records_cache_checked_at = 0.0
_RECORDS_CACHE_TTL_SECONDS = 3.0


def _output_signature(paths):
    signature = []
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            continue
        signature.append((path.name, stat.st_mtime_ns, stat.st_size))
    return tuple(signature)


def _clone_rows(rows):
    return [dict(row) for row in rows]


def _load_merge_policy_from_metadata(output_path) -> dict | None:
    """output 파일 옆 *.metadata.json에서 merge_policy를 읽는다. 없으면 None."""
    import json as _json
    meta_path = Path(output_path).with_suffix('.metadata.json')
    if not meta_path.exists():
        return None
    try:
        data = _json.loads(meta_path.read_text(encoding='utf-8'))
        policy = str(data.get('merge_policy') or '').strip()
        if not policy:
            return None
        return {'policy': policy, 'reason': str(data.get('merge_policy_reason') or '')}
    except Exception:
        return None


def _collect_file_stats(paths: list) -> dict:
    """(mtime_ns, size) per output/raw path, skipping any that vanish
    mid-scan. Extracted from refresh_output_db() ([Cleaning] devlogs/
    TODO.md, complexity debt, F-48, extracted 2026-08-27)."""
    file_stats = {}
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            continue
        file_stats[path.name] = (stat.st_mtime_ns, stat.st_size)
    return file_stats


def _delete_stale_output_rows(conn, existing: dict, current_id_set: set) -> list:
    """Remove output_files rows whose file no longer exists on disk --
    except pending/dirty rows, which mark_pending_for_file() relies on
    surviving a sync even though they have no raw/ file by definition
    (devlogs/TODO.md [Bug P2], 2026-08-05). Extracted from
    refresh_output_db() ([Cleaning] devlogs/TODO.md, complexity debt,
    2026-08-27)."""
    delete_ids = [file_id for file_id in existing if file_id not in current_id_set]
    if not delete_ids:
        return delete_ids
    placeholders = ",".join("?" for _ in delete_ids)
    pending_ids = {
        row[0]
        for row in conn.exec_driver_sql(
            f"SELECT id FROM output_files WHERE id IN ({placeholders})"
            " AND status='pending' AND dirty=1",
            tuple(delete_ids),
        ).fetchall()
    }
    delete_ids = [file_id for file_id in delete_ids if file_id not in pending_ids]
    if delete_ids:
        conn.execute(delete(output_files).where(output_files.c.id.in_(delete_ids)))
    return delete_ids


def _output_row_values(path: Path, mtime_ns: int, file_size: int) -> dict:
    """Parse one output/raw file into the dict of output_files column
    values to write. Falls back to a minimal placeholder row (Unknown
    author, 0 chapters) if parsing throws, so one bad file can't abort the
    whole DB refresh. Extracted from refresh_output_db() ([Cleaning]
    devlogs/TODO.md, complexity debt, 2026-08-27)."""
    try:
        meta = parse_book_header(path)
        chapters = parse_book(path)
        chapter_count = len(chapters)
        adult = bool(meta.get('adult') or any(getattr(ch, 'adult', False) for ch in chapters))
        # metadata.json에 저장된 merge_policy 복원 (rebuild 후에도 정책 유지)
        _mp = _load_merge_policy_from_metadata(path)
        return {
            'id': path.name,
            'file_name': path.name,
            'title': meta.get('title') or path.stem,
            'author': meta.get('author') or 'Unknown',
            'tags': _serialize_tags(meta.get('tags') or []),
            'modified': mtime_ns,
            'file_size': file_size,
            'chapter_count': chapter_count,
            'adult': 1 if adult else 0,
            'path': str(path),
            'fandom': meta.get('fandom') or '',
            'pairing': _serialize_tags(meta.get('pairing') or []),
            **({'merge_policy': _mp['policy'], 'merge_policy_reason': _mp['reason']} if _mp else {}),
        }
    except Exception as _exc:
        import sys
        print(f'[db] parse 실패 {path.name}: {_exc}', file=sys.stderr)
        return {
            'id': path.name,
            'file_name': path.name,
            'title': path.stem,
            'author': 'Unknown',
            'tags': _serialize_tags([]),
            'modified': mtime_ns,
            'file_size': file_size,
            'chapter_count': 0,
            'adult': 0,
            'path': str(path),
        }


def _sync_output_row(conn, path: Path, file_stats: dict, existing: dict, force: bool) -> None:
    """Skip / cheaply update / fully reparse-and-write one file's row:
    unchanged (same mtime+size) -> skip; same mtime but different size (a
    metadata-only touch) -> update file_size/path only; anything else ->
    full reparse via _output_row_values(). `force` bypasses both cheap
    paths, matching the original inline branches this was extracted from
    ([Cleaning] devlogs/TODO.md, complexity debt, 2026-08-27)."""
    mtime_ns, file_size = file_stats.get(path.name, (0, 0))
    existing_stat = existing.get(path.name)
    if not force and existing_stat == (mtime_ns, file_size):
        return
    if not force and existing_stat and existing_stat[0] == mtime_ns:
        conn.execute(
            update(output_files)
            .where(output_files.c.id == path.name)
            .values(file_size=file_size, path=str(path))
        )
        return
    values = _output_row_values(path, mtime_ns, file_size)
    if path.name in existing:
        conn.execute(update(output_files).where(output_files.c.id == path.name).values(**values))
    else:
        conn.execute(insert(output_files).values(**values))


def refresh_output_db(force: bool = False, progress_callback=None):
    global _records_cache_signature, _records_cache_rows, _records_cache_checked_at

    init_db()
    now = time.monotonic()
    with _records_cache_lock:
        if (
            not force
            and _records_cache_rows is not None
            and now - _records_cache_checked_at < _RECORDS_CACHE_TTL_SECONDS
        ):
            return _clone_rows(_records_cache_rows)

    paths = _scan_output_files()
    signature = _output_signature(paths)

    with _records_cache_lock:
        _records_cache_checked_at = now
        if not force and _records_cache_signature == signature and _records_cache_rows is not None:
            return _clone_rows(_records_cache_rows)

    current_id_set = {p.name for p in paths}
    file_stats = _collect_file_stats(paths)

    with engine.begin() as conn:
        existing_rows = conn.execute(select(output_files)).all()
        existing_records = [dict(row._mapping) for row in existing_rows]
        existing = {
            row['id']: (
                int(row.get('modified') or 0),
                int(row.get('file_size') or 0),
            )
            for row in existing_records
        }

        delete_ids = _delete_stale_output_rows(conn, existing, current_id_set)

        is_current = (
            not force
            and not delete_ids
            and len(existing) == len(file_stats)
            and all(existing.get(file_id) == stat for file_id, stat in file_stats.items())
        )
        if is_current:
            records = sorted(existing_records, key=lambda row: str(row.get('file_name') or ''))
            with _records_cache_lock:
                _records_cache_signature = signature
                _records_cache_rows = _clone_rows(records)
                _records_cache_checked_at = time.monotonic()
            return _clone_rows(records)

        total = len(paths)
        for idx, path in enumerate(paths):
            if progress_callback:
                try:
                    progress_callback(
                        message='재구축 중',
                        detail=path.stem,
                        value=idx,
                        maximum=total,
                    )
                except Exception:
                    pass
            _sync_output_row(conn, path, file_stats, existing, force)

        rows = conn.execute(select(output_files).order_by(output_files.c.file_name)).all()
    records = [dict(row._mapping) for row in rows]

    with _records_cache_lock:
        _records_cache_signature = signature
        _records_cache_rows = _clone_rows(records)
        _records_cache_checked_at = time.monotonic()

    return records


def refresh_output_file(path: Path):
    """Refresh one edited output file without scanning the whole library."""
    global _records_cache_signature, _records_cache_rows, _records_cache_checked_at

    init_db()
    from core import book_text
    path = Path(path)
    stat = book_text.stat(path)
    meta = parse_book_header(path)
    chapters = parse_book(path)
    merge_policy = _load_merge_policy_from_metadata(path)
    values = {
        'id': path.name,
        'file_name': path.name,
        'title': meta.get('title') or path.stem,
        'author': meta.get('author') or 'Unknown',
        'tags': _serialize_tags(meta.get('tags') or []),
        'modified': stat.st_mtime_ns,
        'file_size': stat.st_size,
        'chapter_count': len(chapters),
        'adult': 1 if bool(meta.get('adult') or any(getattr(ch, 'adult', False) for ch in chapters)) else 0,
        'path': str(path),
        'fandom': meta.get('fandom') or '',
        'pairing': _serialize_tags(meta.get('pairing') or []),
        **({'merge_policy': merge_policy['policy'], 'merge_policy_reason': merge_policy['reason']} if merge_policy else {}),
    }

    with engine.begin() as conn:
        exists = conn.execute(select(output_files.c.id).where(output_files.c.id == path.name)).first()
        if exists:
            conn.execute(update(output_files).where(output_files.c.id == path.name).values(**values))
        else:
            conn.execute(insert(output_files).values(**values))

    with _records_cache_lock:
        if _records_cache_rows is not None:
            rows = [row for row in _records_cache_rows if row.get('id') != path.name]
            rows.append(dict(values))
            _records_cache_rows = sorted(rows, key=lambda row: str(row.get('file_name') or ''))
        # The next normal refresh recomputes the global signature after its short TTL.
        _records_cache_signature = None
        _records_cache_checked_at = time.monotonic()

    return dict(values)


def load_output_records(q: str = '', tag: str = '', fandom: str = ''):
    rows = refresh_output_db()
    q = (q or '').strip().lower()
    tag = (tag or '').strip().lower()
    fandom = (fandom or '').strip().lower()
    result = []

    for row in rows:
        tags = [t for t in _deserialize_tags(row.get('tags', '[]'))]
        pairing = _deserialize_tags(row.get('pairing', '[]'))
        modified_ns = int(row.get('modified') or 0)
        modified_seconds = int(modified_ns / 1_000_000_000) if modified_ns > 10_000_000_000 else modified_ns
        row_fandom = str(row.get('fandom') or '').strip().lower()
        if q and not (
            q in str(row.get('file_name', '')).lower() or
            q in str(row.get('title', '')).lower() or
            q in str(row.get('author', '')).lower() or
            q in row_fandom or
            any(q in p.lower() for p in pairing)
        ):
            continue
        if tag and tag != 'all' and tag not in [t.casefold() for t in tags]:
            continue
        if fandom and fandom not in row_fandom:
            continue
        result.append({
            'id': row['id'],
            'name': row['file_name'],
            'fileName': row['file_name'],
            'path': row['path'],
            'title': row['title'],
            'author': row['author'],
            'tags': tags,
            'fandom': row.get('fandom') or '',
            'pairing': pairing,
            'modified': modified_seconds,
            'modifiedNs': modified_ns,
            'chapterCount': row['chapter_count'],
            'adult': bool(row.get('adult', 0)),
        })
    return result


def search_output_chapters(q: str, limit: int = 50) -> list:
    """Fallback full-text search over output records when library search is unavailable."""
    q_lower = q.lower()
    records = load_output_records()
    results = []
    for r in records:
        if q_lower in (r.get('title') or '').lower() or q_lower in (r.get('author') or '').lower():
            results.append(r)
            if len(results) >= limit:
                break
    return results
