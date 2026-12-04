"""
BookChive Cloudflare D1 Sync
app.py 시작 시 / 저장 후 호출되는 D1 동기화 클라이언트.

환경변수:
  CF_WORKER_URL  — https://your-domain.example (기본값)
  CF_SYNC_TOKEN  — wrangler secret put SYNC_TOKEN 으로 등록한 값과 동일
"""

import json
import os
import time
import ssl
import threading
import urllib.request
import urllib.error
from pathlib import Path

# Must run before any other import that might print() scraped/library
# content -- see core/console_encoding.py.
from core.console_encoding import ensure_utf8_console
ensure_utf8_console()

from core.settings import LINKS_PLAIN, WEB_READER_STATE_FILE, D1_PULL_STATE_FILE


def _write_sync_status(result: dict) -> None:
    """Persist push_all_books_to_r2()'s result so a background-thread sync
    failure (expired token, R2 quota, a breaking Worker deploy) has some
    visible symptom besides a print() line nobody was watching the console
    for. See devlogs/TODO.md's R2/D1 sync-health-visibility TODO."""
    import time as _time
    from core.settings import R2_SYNC_STATUS_FILE
    from core.library_store import write_text_atomic
    try:
        write_text_atomic(
            R2_SYNC_STATUS_FILE,
            json.dumps({'timestamp': _time.time(), **result}, ensure_ascii=False, indent=2),
        )
    except Exception as exc:
        print(f'[cf_sync] failed to write sync status file: {exc}')

ROOT = Path(__file__).resolve().parent
STATE_FILE = WEB_READER_STATE_FILE

_WORKER_URL = os.getenv('CF_WORKER_URL', 'https://your-domain.example').rstrip('/')
# This module is imported by processes that never loaded .env (the Chrome native
# host); without this the token is empty there and every push is a silent no-op.
from core.env import load_env
load_env()
_SYNC_TOKEN = os.getenv('CF_SYNC_TOKEN', '')
# Cloudflare Access service token: lets this non-browser client pass the Access login wall.
_ACCESS_CLIENT_ID = os.getenv('CF_ACCESS_CLIENT_ID', '')
_ACCESS_CLIENT_SECRET = os.getenv('CF_ACCESS_CLIENT_SECRET', '')
_TIMEOUT = 10  # seconds
_POST_TIMEOUT = 60  # seconds; large image-heavy book payloads can exceed 20 MB.


def _headers():
    headers = {
        'Content-Type': 'application/json',
        'Authorization': f'Bearer {_SYNC_TOKEN}',
        'User-Agent': 'BookChive/1.0 (sync-client)',
    }
    if _ACCESS_CLIENT_ID and _ACCESS_CLIENT_SECRET:
        headers['CF-Access-Client-Id'] = _ACCESS_CLIENT_ID
        headers['CF-Access-Client-Secret'] = _ACCESS_CLIENT_SECRET
    return headers


_LARGE_BODY_BYTES = 4_000_000   # bodies at least this big are uploaded one at a time
_LARGE_BODY_LOCK = threading.Lock()
_LARGE_BODY_RETRY = 1   # a 20MB body that timed out once will not fare better 3 more times
_LARGE_BODY_SECONDS_PER_MB = 15   # extra timeout per MB; ~0.5MB/s worst-case uplink
_MAX_IMAGE_BYTES = 20_000_000   # above this the Worker's base64 decode likely exceeds its 128MB memory
_RETRY = 3   # number of retries on transient failure
_RETRY_WAIT = 2  # base seconds for exponential backoff between retries (see _backoff_seconds)


def _backoff_seconds(attempt: int) -> float:
    """Exponential backoff with jitter for retry `attempt` (0-indexed).

    Was a flat _RETRY_WAIT sleep between every attempt -- under the raw-image
    backfill's 10-way concurrent load (see devlogs/DEVLOG-2026-08.md, this
    date's session), every failed thread woke up and retried at the same
    synchronized instant, which doesn't give a transiently-overloaded
    Cloudflare edge/R2 any real room to recover before the next wave hits it.
    Jitter spreads the 10 threads' retries apart in time instead of
    resynchronizing them.
    """
    import random as _random
    base = _RETRY_WAIT * (2 ** attempt)
    return base + _random.uniform(0, _RETRY_WAIT)


def _is_tls_config_error(exc: Exception) -> bool:
    text = str(exc)
    if 'WRONG_VERSION_NUMBER' in text:
        return True
    reason = getattr(exc, 'reason', None)
    if isinstance(reason, ssl.SSLError) and 'WRONG_VERSION_NUMBER' in str(reason):
        return True
    return False


def _log_tls_config_error(method: str, path: str, exc: Exception) -> None:
    print(
        f'[cf_sync] {method} {path} skipped: Cloudflare SSL/TLS is not serving HTTPS correctly '
        f'({_WORKER_URL}). Set SSL/TLS mode to Flexible or Full, or leave CF_SYNC_TOKEN empty. '
        f'Original error: {exc}'
    )


def _request(method: str, path: str, payload: dict | None = None) -> dict | None:
    """Send one JSON request with retry/backoff.

    Large bodies (image uploads) get a timeout that grows with their size, one
    retry instead of _RETRY, and a global lock so only one is in flight: ten
    workers sharing one uplink made every 15MB+ body miss a flat 60s timeout,
    and 4 attempts of that per file turned a no-change sync into 11+ minutes.
    """
    if not _SYNC_TOKEN:
        return None
    body = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
    if body is not None and len(body) >= _LARGE_BODY_BYTES:
        with _LARGE_BODY_LOCK:
            return _send_with_retry(method, path, body, len(body))
    return _send_with_retry(method, path, body, 0)


def _send_with_retry(method: str, path: str, body: bytes | None, large_bytes: int) -> dict | None:
    import time as _time
    last_exc = None
    if large_bytes:
        timeout = _POST_TIMEOUT + int(_LARGE_BODY_SECONDS_PER_MB * large_bytes / 1_000_000)
        retries = _LARGE_BODY_RETRY
    else:
        timeout = _POST_TIMEOUT if body else _TIMEOUT
        retries = _RETRY
    for attempt in range(1 + retries):
        try:
            req = urllib.request.Request(
                f'{_WORKER_URL}{path}',
                data=body,
                headers=_headers(),
                method=method,
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode())
        except Exception as exc:
            last_exc = exc
            if _is_tls_config_error(exc):
                _log_tls_config_error(method, path, exc)
                return None
            if attempt < retries:
                _time.sleep(_backoff_seconds(attempt))
    print(f'[cf_sync] {method} {path} failed after {1 + retries} attempts: {last_exc}')
    return None


def _get(path: str) -> dict | None:
    """Thin GET wrapper -- see _request() for the shared retry/backoff/TLS-
    short-circuit logic (used to be reimplemented here from scratch)."""
    return _request('GET', path)


def _post(path: str, payload: dict) -> dict | None:
    """Thin POST wrapper -- see _request() for the shared retry/backoff/TLS-
    short-circuit logic (used to be reimplemented here from scratch)."""
    return _request('POST', path, payload)


# ── 시작 시: D1 pending 항목 pull ────────────────────────────────────────────

def startup_pull() -> dict:
    """
    app.py 시작 시 호출. D1에서 pending 항목을 가져와 로컬에 적용.
    반환값: {'queue': [...], 'meta_edits': [...], 'state_merged': bool, 'annotations': [...]}

    Everything is applied (a full pass); the cursor it leaves behind lets the periodic pull
    (pull_phone_changes, run by sync-watch) continue from here instead of replaying it all.
    """
    data = _get('/api/d1/pending')
    if not data:
        return {'queue': [], 'meta_edits': [], 'state_merged': False, 'annotations': []}
    pull_state = _load_pull_state()
    result = _apply_pending(data, pull_state, full=True)
    _save_pull_state(pull_state)
    return result


def pull_phone_changes() -> dict:
    """What the phone saved while the PC was not looking: highlights / notes / bookmarks, memo / rating / starred,
    reading progress (continue reading, read chapters), crawl-queue links, fandom / pairing edits.

    The Worker keeps all of it in D1 (the PC may be off), but the only thing that ever read it back was app.py's
    STARTUP pull -- so with the PC running, a highlight made on the phone reached the PC only at the next restart
    (user 2026-10-15). sync-watch now calls this every minute. It only applies what CHANGED since the last pass
    (annotations by updated_at, the reading state and the collections by content hash), so an older D1 copy never
    overwrites something just edited on the PC. Returns the apply result, or {'ok': False} when D1 was unreachable."""
    pull_state = _load_pull_state()
    since = int(pull_state.get('annotations_since') or 0)
    data = _get('/api/d1/pending' + (f'?annotations_since={since}' if since else ''))
    if not data:
        return {'ok': False}
    data = scrub_surrogates(data)
    result = _apply_pending(data, pull_state, full=False)
    _save_pull_state(pull_state)
    return {'ok': True, **result}


def _load_pull_state() -> dict:
    try:
        data = json.loads(D1_PULL_STATE_FILE.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_pull_state(state: dict) -> None:
    try:
        from core.library_store import write_text_atomic
        write_text_atomic(D1_PULL_STATE_FILE, json.dumps(state, ensure_ascii=False, indent=2))
    except OSError as exc:
        print(f'[cf_sync] could not save the pull cursor: {exc}')


def scrub_surrogates(value):
    """Replace lone UTF-16 surrogates (a phone string cut through an emoji) with U+FFFD, recursively.

    One such string crashed every pull at the state hash: the applied-edit marks never went out, the same rating
    edits were re-applied each minute and the library stayed "changed" (2026-11-22)."""
    if isinstance(value, str):
        return ''.join('�' if 0xD800 <= ord(c) <= 0xDFFF else c for c in value)
    if isinstance(value, dict):
        return {k: scrub_surrogates(v) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub_surrogates(v) for v in value]
    return value


def _content_hash(value) -> str:
    import hashlib
    return hashlib.sha1(json.dumps(value, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()


def _apply_pending(data: dict, pull_state: dict, *, full: bool) -> dict:
    """Apply one /api/d1/pending payload to the local files. `full` (app.py startup) applies the reading state
    unconditionally; otherwise it is applied only when D1's copy differs from the one last seen.
    Annotation rows are always applied (the periodic pull only receives the changed ones). `pull_state` is updated
    in place with the new cursor / hashes."""
    result: dict = {'queue': [], 'meta_edits': [], 'state_merged': False, 'annotations': []}

    # 1. 크롤링 큐 → links.txt 에 추가
    queue_items = data.get('queue') or []
    if queue_items:
        existing_urls = set()
        if LINKS_PLAIN.exists():
            existing_urls = {l.strip() for l in LINKS_PLAIN.read_text(encoding='utf-8').splitlines() if l.strip()}
        new_urls = [item['url'] for item in queue_items if item['url'] not in existing_urls]
        if new_urls:
            with LINKS_PLAIN.open('a', encoding='utf-8') as f:
                for url in new_urls:
                    f.write(url + '\n')
            print(f'[cf_sync] 큐 {len(new_urls)}개 → links.txt 추가')
        result['queue'] = queue_items

    # 2. fandom/pairing/memo/rating/starred 수정 사항 → override 에 직접 적용
    meta_edits = data.get('meta_edits') or []
    if meta_edits:
        _apply_meta_edits(meta_edits)
        result['meta_edits'] = meta_edits

    # 3. D1 state(이어보기·읽은 챕터)를 로컬 state와 머지
    d1_state = data.get('state')
    if d1_state and isinstance(d1_state, dict):
        state_hash = _content_hash(d1_state)
        if full or state_hash != pull_state.get('state_hash'):
            _merge_state(d1_state)
            result['state_merged'] = True
        pull_state['state_hash'] = state_hash

    # 4. annotations pull — 하이라이트/노트/북마크 (tombstone 포함)
    annotations = data.get('annotations') or []
    stamps = [int(r.get('updated_at') or 0) for r in annotations]
    if annotations and not any(stamps) and not full:
        # A Worker that does not send updated_at yet (not redeployed) sends EVERY row each time: replaying them
        # every minute would keep overwriting what was just edited on the PC. Apply them only when they changed.
        rows_hash = _content_hash(annotations)
        changed = rows_hash != pull_state.get('annotations_hash')
        pull_state['annotations_hash'] = rows_hash
        annotations = annotations if changed else []
    if any(stamps):
        # The Worker answers `updated_at >= cursor`, so the newest row(s) come back on every pull. Remember what was
        # applied at the cursor and skip it: replaying it would overwrite an edit made on the PC since.
        cursor = max(int(pull_state.get('annotations_since') or 0), max(stamps))
        seen = set(pull_state.get('annotations_at_cursor') or [])
        at_cursor = [_content_hash(r) for r in annotations if int(r.get('updated_at') or 0) == cursor]
        if not full:
            annotations = [r for r in annotations if _content_hash(r) not in seen]
        pull_state['annotations_since'] = cursor
        pull_state['annotations_at_cursor'] = at_cursor
    _merge_annotations(annotations)
    result['annotations'] = annotations

    # 5. 큐 → picked_up (links.txt에 추가됐지만 아직 크롤링 안 됨)
    #    fandom/pairing 수정은 파일에 직접 반영됐으므로 applied 처리
    if queue_items or meta_edits:
        _post('/api/d1/sync', {
            'mark_queue_picked_up': [item['id'] for item in queue_items],
            'mark_meta_applied': [{'book_id': e['book_id'], 'field': e['field']} for e in meta_edits],
        })

    return result


def _canonical_book_id(book_id: str) -> str:
    """Route a row filed under an absorbed book id to its live canonical, so
    a pull never recreates overrides/<absorbed>.json (2026-10-01)."""
    if not book_id:
        return book_id
    from core.identity import absorbed_into
    from core.settings import LIBRARY_DIR

    canonical = absorbed_into(book_id)
    # A stale record (the merge was undone) must not send a live book's rows to a canonical that is gone.
    if not canonical or (LIBRARY_DIR / book_id).exists() or not (LIBRARY_DIR / canonical).exists():
        return book_id
    return canonical


def _merge_annotations(rows: list) -> None:
    """D1 annotations 전체를 로컬 overrides/{book_id}.json에 병합.

    행 하나는 {id, book_id, kind, entry, deleted} — deleted가 참이면 로컬에서도
    해당 id를 제거(진짜 tombstone), 아니면 upsert(같은 id가 있으면 교체).
    See DEVLOG [Sync P1] slice 2c.
    """
    if not rows:
        return
    from core.overrides import annotation_data, save_annotations

    by_book: dict[str, list[dict]] = {}
    for row in rows:
        by_book.setdefault(_canonical_book_id(row.get('book_id', '')), []).append(row)

    for book_id, book_rows in by_book.items():
        if not book_id:
            continue
        items = annotation_data(book_id)
        changed = False
        rerouted: list[dict] = []
        for row in book_rows:
            kind = row.get('kind')
            if kind not in items:
                continue
            item_id = str(row.get('id', ''))
            before = len(items[kind])
            items[kind] = [x for x in items[kind] if str(x.get('id', '')) != item_id]
            if len(items[kind]) != before:
                changed = True
            if row.get('deleted'):
                continue
            try:
                entry = json.loads(row.get('entry') or '{}')
            except (TypeError, ValueError):
                continue
            if not isinstance(entry, dict):
                continue
            if kind == 'highlights':
                # One home per highlight (core.annotation_homes): an old misfiled copy the phone sends again goes to the book its
                # chapter_id names, not back into this one.
                from core.annotation_homes import route_highlight
                home, entry = route_highlight(book_id, entry)
                if home != book_id:
                    rerouted.append({'home': home, 'entry': entry})
                    changed = True
                    continue
            items[kind].append(entry)
            changed = True
        if changed:
            save_annotations(book_id, items)
        for move in rerouted:
            home_items = annotation_data(move['home'])
            home_items['highlights'] = [x for x in home_items['highlights'] if x.get('id') != move['entry'].get('id')] + [move['entry']]
            save_annotations(move['home'], home_items)
            push_annotation(move['home'], 'highlights', move['entry'])
            push_annotation(book_id, 'highlights', {'id': move['entry'].get('id')}, deleted=True)


def mark_queue_done(queue_ids: list[str]):
    """크롤링 성공 후 호출 — D1 큐 항목을 done으로 최종 처리."""
    if not queue_ids:
        return
    def _run():
        _post('/api/d1/sync', {'mark_queue_done': queue_ids})
    threading.Thread(target=_run, daemon=True).start()


def _apply_meta_edits(edits: list):
    """Apply title/author/fandom/pairing/tags/... edits pulled from D1.

    Persists through core.overrides.save_override() so the edit survives a
    library rebuild/recrawl — process_library_file()/write_book_metadata()
    regenerates metadata.json from raw content alone and has no memory of a
    field written directly into it. Previously this wrote straight into
    metadata.json only, so a cloud-pulled edit would silently revert on the
    next rebuild. See DEVLOG workflow audit finding #3.

    Also still patches metadata.json and index.json directly so the edit is
    visible immediately, without waiting on a re-read/override-merge cycle.
    """
    from core import book_meta_store
    from core.library_index import patch_index_book
    from core.overrides import save_override

    by_file: dict[str, dict] = {}
    for e in edits:
        by_file.setdefault(e['book_id'], {})[e['field']] = json.loads(e['value'])

    for book_id, fields in by_file.items():
        try:
            save_override(book_id, fields)
            from core.series_scope import propagate_series_fields   # rating / comment belong to the whole series
            propagate_series_fields(book_id, fields)
        except Exception as exc:
            print(f'[cf_sync] override save failed {book_id}: {exc}')

        if not book_meta_store.exists(book_id):
            print(f'[cf_sync] metadata not found: {book_id}')
            continue

        def apply_fields(data: dict, fields: dict = fields) -> None:
            book = data.get('book') or {}
            for field, value in fields.items():
                book[field] = value
            data['book'] = book

        try:
            book_meta_store.update(book_id, apply_fields)
            patch_index_book(book_id, fields)
            print(f'[cf_sync] meta applied: {book_id} → {list(fields.keys())}')
        except Exception as exc:
            print(f'[cf_sync] meta apply failed {book_id}: {exc}')


def _merge_state(d1_state: dict):
    """D1 state를 로컬 web_reader_state.json 에 머지. 로컬이 없으면 D1 값 사용."""
    local = {}
    if STATE_FILE.exists():
        try:
            local = json.loads(STATE_FILE.read_text(encoding='utf-8'))
        except Exception:
            pass

    # readChapters: 양쪽 모두 보존 (읽은 챕터는 잃으면 안 됨)
    merged = dict(local)
    merged.pop('annotations', None)
    d1_rc = d1_state.get('readChapters') or {}
    local_rc = local.get('readChapters') or {}
    merged_rc = dict(local_rc)
    for book_id, chapters in d1_rc.items():
        merged_rc[book_id] = list(set(merged_rc.get(book_id, []) + chapters))
    merged['readChapters'] = merged_rc

    # current: D1 우선 (클라우드 = 마지막으로 읽은 위치의 공유 진실)
    # PC에 아직 current가 없을 때뿐만 아니라, 폰에서 읽다 PC를 켠 경우에도 동기화.
    # PC에서 읽기 시작하면 그 즉시 push_state()로 D1을 덮어쓰므로 충돌 없음.
    if 'current' in d1_state:
        merged['current'] = d1_state['current']

    # theme/fontScale: D1 값을 우선 (폰에서 바꾼 설정이 PC에도 반영)
    for k in ('theme', 'fontScale'):
        if k in d1_state:
            merged[k] = d1_state[k]

    # recentReads (continue reading): what the phone read joins the PC's list, the newest entry per book wins.
    if isinstance(d1_state.get('recentReads'), list):
        from core.recent_reads import merge_recent_reads
        merged['recentReads'] = merge_recent_reads(local.get('recentReads'), d1_state['recentReads'])

    # tweaks (reader / library settings): whichever side was saved LAST wins, per key (tweaksAt, seconds). A site row
    # with no stamp only fills a PC that has no tweaks yet.
    d1_tweaks = d1_state.get('tweaks')
    if isinstance(d1_tweaks, dict) and d1_tweaks:
        local_tweaks = local.get('tweaks') if isinstance(local.get('tweaks'), dict) else {}
        d1_at = int(d1_state.get('tweaksAt') or 0)
        local_at = int(local.get('tweaksAt') or 0)
        if not local_tweaks or d1_at > local_at:
            merged['tweaks'] = {**local_tweaks, **d1_tweaks}
            merged['tweaksAt'] = max(d1_at, local_at)

    from core.library_store import write_text_atomic
    write_text_atomic(STATE_FILE, json.dumps(merged, ensure_ascii=False, indent=2))
    print('[cf_sync] state 머지 완료')


# ── 저장 후: 로컬 데이터를 D1에 push ─────────────────────────────────────────

def push_state(state: dict):
    """state 변경 후 비동기로 D1 push."""
    def _run():
        _post('/api/d1/sync', {'state': state})
    threading.Thread(target=_run, daemon=True).start()


_CHUNK_SIZE_BOOKS = 200


# ── D1 book list: send only what changed ───────────────────────────────────────────────────────
# Every sync pass used to re-send all ~3,700 rows (`INSERT OR REPLACE` each) and ~20 passes ran per
# day; rows written is the Cloudflare free-plan limit and it ran out on 2026-10-14. We remember the
# hash of every row D1 accepted (core.settings.D1_PUSHED_ROWS_FILE) and send only rows whose hash
# changed. The prune (delete rows that left the library) is sent only when the id set changed. Every
# _D1_FULL_PUSH_EVERY_S everything is sent again, so a row D1 lost cannot stay wrong for long.
_D1_FULL_PUSH_EVERY_S = 6 * 3600


def _row_hash(record: dict) -> str:
    import hashlib
    blob = json.dumps(record, sort_keys=True, ensure_ascii=False, default=str).encode('utf-8')
    return hashlib.sha1(blob).hexdigest()


def _load_d1_state() -> dict:
    from core.settings import D1_PUSHED_ROWS_FILE as _FILE
    try:
        data = json.loads(_FILE.read_text(encoding='utf-8'))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _save_d1_state(state: dict) -> None:
    from core.settings import D1_PUSHED_ROWS_FILE as _FILE
    try:
        _FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _FILE.with_name(_FILE.name + '.tmp')
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
        _replace_with_retry(tmp, _FILE)
    except OSError as exc:                       # memory only: the worst case is a resend
        print(f'[cf_sync] could not save the D1 push memory: {exc}')


def _d1_accepted(result) -> bool:
    return result is not None and bool(result.get('ok', True))


def push_books(records: list, wait: bool = False, only_changed: bool = True):
    """책 목록 변경 후 D1 push. records = load_library_index() 결과.

    라이브러리가 커지면 한 번의 POST로 안 끝날 수 있다(Worker 실행시간 제한
    추정 — 442권이 누락된 사례 확인, DEVLOG [Sync P1] 참고). _CHUNK_SIZE_BOOKS
    단위로 나눠 upsert만 하는 요청을 여러 번 보내고, id 목록이 바뀐 경우에만
    이번에 보낸 전체 id 목록으로 정리(prune) 요청을 한 번 더 보낸다.

    only_changed=True(기본): D1이 마지막으로 받아들인 행과 해시가 같은 행은 보내지
    않는다(없으면 요청 자체가 0개). False면 전부 다시 보낸다(복구용 --full).
    Worker가 받아들이지 않은 묶음은 기억하지 않으므로 다음 번에 다시 간다.

    빈 records는 절대 push하지 않는다 — prune_books_not_in: []을 보내면 Worker가
    D1 books 테이블 전체를 지운다. 빈 리스트는 load_library_index() 일시 실패를
    의미할 가능성이 높지, 라이브러리가 실제로 비었다는 뜻이 아니다.

    wait=False(기본, app.py Flask 컨텍스트용)면 데몬 스레드로 비동기 실행 —
    앱이 계속 떠 있으니 백그라운드에서 끝나도 된다. wait=True(manage.py CLI
    용)는 스레드가 끝날 때까지 블록 — CLI는 명령이 끝나면 프로세스가 바로
    죽어서 데몬 스레드가 다 못 끝내고 함께 죽으므로, 여기선 반드시 기다려야
    실제로 push가 전송된다. See DEVLOG [Sync P1] slice A.
    """
    if not records:
        return

    def _run():
        import hashlib
        state = _load_d1_state() if only_changed else {}
        remembered = dict(state.get('rows') or {})
        full = (not only_changed) or (time.time() - float(state.get('full_at') or 0) > _D1_FULL_PUSH_EVERY_S)
        all_ids = [str(b.get('id') or b.get('name')) for b in records]
        hashes = {book_id: _row_hash(b) for book_id, b in zip(all_ids, records)}
        todo = [(book_id, b) for book_id, b in zip(all_ids, records) if full or remembered.get(book_id) != hashes[book_id]]

        all_ok = True
        for i in range(0, len(todo), _CHUNK_SIZE_BOOKS):
            chunk = todo[i:i + _CHUNK_SIZE_BOOKS]
            if _d1_accepted(_post('/api/d1/sync', {'books': [b for _id, b in chunk]})):
                for book_id, _b in chunk:
                    remembered[book_id] = hashes[book_id]
            else:
                all_ok = False

        ids_hash = hashlib.sha1('\n'.join(sorted(all_ids)).encode('utf-8')).hexdigest()
        prune_ok = True
        if full or ids_hash != state.get('ids_hash'):
            prune_ok = _d1_accepted(_post('/api/d1/sync', {'prune_books_not_in': all_ids}))

        keep = set(all_ids)
        new_state = {
            'rows': {book_id: h for book_id, h in remembered.items() if book_id in keep},
            'ids_hash': ids_hash if prune_ok else state.get('ids_hash'),
            'full_at': time.time() if (full and all_ok and prune_ok) else state.get('full_at', 0),
        }
        _save_d1_state(new_state)

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    if wait:
        thread.join()


def push_annotation(book_id: str, kind: str, entry: dict, deleted: bool = False,
                    wait: bool = False) -> bool | None:
    """주석 생성/삭제 후 비동기로 D1 push.

    별도 D1 sync 엔드포인트를 새로 만들지 않고, slice 2a에서 annotations
    테이블 기반으로 마이그레이션한 worker.js:/api/annotations/:book_id
    POST/DELETE를 그대로 재사용 — 폰이 쓰는 것과 같은 엔드포인트.
    삭제는 deleted=1 tombstone push(진짜 삭제 아님, worker.js가 UPDATE로 처리).
    See DEVLOG [Sync P1] slice 2b.

    wait=True runs the request on the calling thread and returns whether it
    succeeded -- a short-lived CLI exits before a daemon thread finishes,
    same reason push_books() has wait=.
    """
    from urllib.parse import quote
    path = f'/api/annotations/{quote(book_id, safe="")}'

    def _run() -> bool:
        if deleted:
            result = _request('DELETE', path, {'kind': kind, 'id': entry.get('id')})
        else:
            result = _request('POST', path, {'kind': kind, 'entry': entry})
        return result is not None
    if wait:
        return _run()
    threading.Thread(target=_run, daemon=True).start()
    return None


_IMG_EXTS = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.avif', '.mp4', '.webm'}
_IMG_CONTENT_TYPES = {
    '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
    '.webp': 'image/webp', '.gif': 'image/gif', '.avif': 'image/avif',
    '.mp4': 'video/mp4', '.webm': 'video/webm',
}


def _load_pushed_image_manifest() -> dict:
    """Fingerprints (r2_key -> "mtime_ns:size") of images already confirmed
    pushed to R2, so a re-run doesn't re-read/re-encode/re-upload unchanged
    files. See core.settings.R2_PUSHED_IMAGES_FILE."""
    import json
    from core.settings import R2_PUSHED_IMAGES_FILE as _MANIFEST
    try:
        return json.loads(_MANIFEST.read_text(encoding='utf-8'))
    except Exception:
        return {}


_MANIFEST_LOCK = threading.Lock()


def _replace_with_retry(src, dst, attempts: int = 6) -> None:
    """os.replace, retried on PermissionError. On Windows the destination can be
    held open for a moment by another handle (antivirus, indexer, a concurrent
    reader) and replace fails with [WinError 5]; it clears within milliseconds."""
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.05 * (attempt + 1))


def _merge_manifest(manifest_path, entries: dict, label: str) -> None:
    """Merge newly confirmed pushes into an on-disk {key: fingerprint} manifest.

    Workers used to load -> add -> overwrite the whole file, so concurrent
    workers dropped each other's entries, and a read racing a truncating
    write came back as {} and wiped the history (2026-10-12: 4,494 -> a few
    hundred entries, every image re-uploaded forever). Now: lock, re-read the
    CURRENT file, merge only our entries, replace atomically. An unreadable
    file (OSError) is left untouched -- losing these entries costs one
    re-upload, overwriting costs the whole history.
    """
    import json
    if not entries:
        return
    with _MANIFEST_LOCK:
        try:
            try:
                current = json.loads(manifest_path.read_text(encoding='utf-8'))
            except FileNotFoundError:
                current = {}
            except ValueError:
                current = {}  # corrupt content: heal rather than stay stuck
            current.update(entries)
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = manifest_path.with_name(manifest_path.name + '.tmp')
            tmp.write_text(json.dumps(current, ensure_ascii=False), encoding='utf-8')
            _replace_with_retry(tmp, manifest_path)
        except OSError as exc:
            print(f'[cf_sync] {label} manifest update skipped: {exc}')
            try:
                manifest_path.with_name(manifest_path.name + '.tmp').unlink()
            except OSError:
                pass


def _record_pushed_images(entries: dict) -> None:
    from core.settings import R2_PUSHED_IMAGES_FILE as _MANIFEST
    _merge_manifest(_MANIFEST, entries, 'pushed-image')


def _record_pushed_books(entries: dict) -> None:
    from core.settings import R2_PUSHED_BOOKS_FILE as _MANIFEST
    _merge_manifest(_MANIFEST, entries, 'pushed-book')


def _load_pushed_books_manifest() -> dict:
    """{book_id: fingerprint of the library file at its last successful R2 upload}."""
    import json
    from core.settings import R2_PUSHED_BOOKS_FILE as _MANIFEST
    try:
        data = json.loads(_MANIFEST.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _book_fingerprint(book_path) -> str:
    """Identity of the book file's current content (mtime_ns:size). A merge,
    recrawl, chapter edit or delete rewrites output.txt, so this changes."""
    from core import book_text
    st = book_text.stat(book_path)
    return f'{st.st_mtime_ns}:{st.st_size}'


def _image_fingerprint(path) -> str:
    st = path.stat()
    return f'{st.st_mtime_ns}:{st.st_size}'


# Per-process memory (sync-watch runs for days; a one-shot command starts empty):
# - _IMAGE_FAIL_COUNTS["<r2_key>|<fingerprint>"]: failed uploads. After _IMAGE_FAIL_LIMIT the file is
#   left alone until it changes or the process restarts. A 14 MB GIF the Worker could not take was
#   re-encoded, re-uploaded and counted as an error on EVERY pass (2026-10-14), marking each sync
#   "failed" and holding up everything behind it.
# - _IMAGES_VERIFIED[book_id]: the book fingerprint at which ALL its images were confirmed in R2.
#   Walking + stat'ing 1,399 image files of 260 books took 32 s on every no-change pass.
_IMAGE_FAIL_LIMIT = 3
_IMAGE_FAIL_COUNTS: dict[str, int] = {}
_IMAGES_VERIFIED: dict[str, str] = {}


def _skip_oversize_image(path) -> bool:
    """True (and a one-line note) for files too big for the base64-JSON upload
    path. Not an error: retrying cannot succeed, so counting it as one would
    make every run exit 1 forever."""
    size = path.stat().st_size
    if size <= _MAX_IMAGE_BYTES:
        return False
    print(f'[cf_sync] image skipped (> {_MAX_IMAGE_BYTES // 1_000_000}MB, {size / 1e6:.1f}MB): {path.name}')
    return True


def _image_dir_for_book_path(book_path):
    from pathlib import Path as _Path
    try:
        from core.settings import RAW_DIR as _RAW_DIR
    except Exception:
        _RAW_DIR = ROOT / 'raw'
    book_path = _Path(book_path)
    # A library book's output.txt is never directly in raw/: skip the two resolve() calls, which on ~10,000
    # books cost seconds of every sync pass.
    if book_path.name != 'output.txt' and book_path.parent.resolve() == _Path(_RAW_DIR).resolve():
        return _Path(_RAW_DIR) / 'images' / book_path.stem, 'raw'
    return book_path.parent / 'images', 'library'


def _push_book_images(book_id: str, book_path, skip_existing: bool = True) -> tuple[int, int]:
    """Push local media under a book's images directory to R2.

    skip_existing=True (default) skips any file whose (mtime, size)
    fingerprint already matches the last confirmed push recorded in
    core.settings.R2_PUSHED_IMAGES_FILE -- without this, every startup
    re-reads/re-encodes/re-uploads every image for every synced book that
    has one, regardless of whether it changed or the user opened it.

    Returns (uploaded, failed). Skipped files count as neither; an oversize
    file is a deliberate skip, not a failure.
    """
    import base64 as _b64
    img_dir, scope = _image_dir_for_book_path(book_path)
    if not img_dir.exists():
        return 0, 0
    manifest = _load_pushed_image_manifest()
    pushed = 0
    failed = 0
    new_entries: dict[str, str] = {}
    for img_file in img_dir.rglob('*'):
        if not img_file.is_file():
            continue
        if img_file.suffix.lower() not in _IMG_EXTS:
            continue
        rel_name = img_file.relative_to(img_dir).as_posix()
        r2_key = f'raw-images/{rel_name}' if scope == 'raw' else f'images/{book_id}/{rel_name}'
        if _skip_oversize_image(img_file):
            continue
        fingerprint = _image_fingerprint(img_file)
        if skip_existing and manifest.get(r2_key) == fingerprint:
            continue
        fail_key = f'{r2_key}|{fingerprint}'
        if skip_existing and _IMAGE_FAIL_COUNTS.get(fail_key, 0) >= _IMAGE_FAIL_LIMIT:
            continue                                 # given up on: not an upload, not a new failure
        try:
            data_b64 = _b64.b64encode(img_file.read_bytes()).decode()
            ct = _IMG_CONTENT_TYPES.get(img_file.suffix.lower(), 'image/jpeg')
            result = _post('/api/r2/push-image', {
                'file_id': book_id,
                'filename': rel_name,
                'scope': scope,
                'data_b64': data_b64,
                'content_type': ct,
            })
            if result and result.get('ok'):
                pushed += 1
                new_entries[r2_key] = fingerprint
                _IMAGE_FAIL_COUNTS.pop(fail_key, None)
            else:
                failed += 1
                _note_image_failure(fail_key, img_file.name)
        except Exception as exc:
            failed += 1
            print(f'[cf_sync] image push error {img_file.name}: {exc}')
            _note_image_failure(fail_key, img_file.name)
    _record_pushed_images(new_entries)
    return pushed, failed


def _note_image_failure(fail_key: str, name: str) -> None:
    count = _IMAGE_FAIL_COUNTS.get(fail_key, 0) + 1
    _IMAGE_FAIL_COUNTS[fail_key] = count
    if count == _IMAGE_FAIL_LIMIT:
        print(f'[cf_sync] giving up on image {name} after {count} failures; it is retried when the file '
              f'changes or sync-watch restarts')


def _push_images_to_r2(book_id: str, book_path, skip_existing: bool = True) -> int:
    """Number of images uploaded; see _push_book_images for failures."""
    return _push_book_images(book_id, book_path, skip_existing)[0]


def _has_pushable_images(book_path) -> bool:
    img_dir, _scope = _image_dir_for_book_path(book_path)
    if not img_dir.exists():
        return False
    return any(p.is_file() and p.suffix.lower() in _IMG_EXTS for p in img_dir.rglob('*'))


def _push_raw_images_to_r2(workers: int = 10, skip_existing: bool = True) -> tuple[int, int]:
    """Push raw/images/** media for thread/raw readers.

    skip_existing=True (default) skips files already recorded in
    core.settings.R2_PUSHED_IMAGES_FILE with a matching (mtime, size)
    fingerprint -- see _push_images_to_r2 for why this matters.

    Returns (pushed, errors). errors previously vanished after being
    printed -- a transient burst of Cloudflare 503s under this function's
    own concurrent upload load (see devlogs/DEVLOG-2026-08.md, this date's
    session) was invisible anywhere but the console. The caller now folds
    this into the top-level result so R2_SYNC_STATUS_FILE / the admin UI
    reflect a genuinely partial run instead of a flat success.
    """
    import base64 as _b64
    from pathlib import Path as _Path
    from concurrent.futures import ThreadPoolExecutor, as_completed
    try:
        from core.settings import RAW_DIR as _RAW_DIR
    except Exception:
        _RAW_DIR = ROOT / 'raw'
    img_root = _Path(_RAW_DIR) / 'images'
    if not img_root.exists():
        return 0, 0
    files = [
        p for p in img_root.rglob('*')
        if p.is_file() and p.suffix.lower() in _IMG_EXTS
    ]
    if not files:
        return 0, 0

    manifest = _load_pushed_image_manifest()
    pending = []
    for p in files:
        rel_name = p.relative_to(img_root).as_posix()
        r2_key = f'raw-images/{rel_name}'
        if _skip_oversize_image(p):
            continue
        fingerprint = _image_fingerprint(p)
        if skip_existing and manifest.get(r2_key) == fingerprint:
            continue
        pending.append((p, rel_name, r2_key, fingerprint))
    if not pending:
        print(f'[cf_sync] R2 raw image backfill skipped - all {len(files)} file(s) already pushed')
        return 0, 0

    def _upload(item):
        img_file, rel_name, r2_key, fingerprint = item
        try:
            data_b64 = _b64.b64encode(img_file.read_bytes()).decode()
            ct = _IMG_CONTENT_TYPES.get(img_file.suffix.lower(), 'image/jpeg')
            result = _post('/api/r2/push-image', {
                'file_id': 'raw',
                'filename': rel_name,
                'scope': 'raw',
                'data_b64': data_b64,
                'content_type': ct,
            })
            if result and result.get('ok'):
                return r2_key, fingerprint
        except Exception as exc:
            print(f'[cf_sync] raw image push error {img_file.name}: {exc}')
        return None

    print(f'[cf_sync] R2 raw image backfill start - {len(pending)}/{len(files)} new/changed file(s), {workers} workers')
    pushed = 0
    errors = 0
    batch: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_upload, item) for item in pending]
        for done, future in enumerate(as_completed(futures), 1):
            result = future.result()
            if result:
                pushed += 1
                batch[result[0]] = result[1]
            else:
                errors += 1
            if done % 100 == 0 or done == len(pending):
                # Flush progress with every report so an interrupted run
                # keeps what it already uploaded.
                _record_pushed_images(batch)
                batch = {}
                print(f'[cf_sync] raw images {done}/{len(pending)} done (ok={pushed} err={errors})')
    _record_pushed_images(batch)
    return pushed, errors


def push_book_to_r2(book_id: str, book_path, push_images: bool = True) -> bool:
    """Push a single book (content + local images) to R2.

    Non-blocking — call in background thread.
    Returns True on success. Silently returns False if token not set.
    """
    if not _SYNC_TOKEN:
        return False
    from pathlib import Path as _Path
    from dataclasses import asdict as _asdict
    try:
        from mobile_reader import parse_book, parse_book_header
    except Exception:
        return False

    from core import book_text
    book_path = _Path(book_path)
    if not book_text.exists(book_path):
        return False
    try:
        # Taken BEFORE reading: if the file changes mid-upload, the recorded
        # fingerprint is the older one, so the next sync re-pushes it.
        fingerprint = _book_fingerprint(book_path)
        meta = parse_book_header(book_path)
        chapters = [_asdict(ch) for ch in parse_book(book_path)]
        meta['id'] = book_id
        meta['file_id'] = book_id
        result = _post('/api/r2/push-book', {'id': book_id, 'data': {'book': meta, 'chapters': chapters}})
        ok = bool(result and result.get('ok'))
        if ok:
            _record_pushed_books({book_id: fingerprint})
        if ok and push_images:
            _push_images_to_r2(book_id, book_path)
        return ok
    except Exception as exc:
        print(f'[cf_sync] R2 push error for {book_id}: {exc}')
        return False


def prune_r2_orphans(apply: bool = False, limit: int = 0, force: bool = False, workers: int = 8) -> dict:
    """Delete R2 book bodies (`books/<id>.json`) whose id is not a library book.

    Nothing removed an object when a book was merged away, trashed or renamed
    (2026-10-13: 4,142 objects for 1,870 books). Dry-run unless apply=True. It
    refuses when the index looks broken: an empty library index, or an orphan
    count above 90% of R2 (override with force) -- a bad index load must never
    empty the bucket. Images (`images/<id>/...`) are not touched.
    Returns {"orphans": [...], "deleted", "errors", "refused"}.
    """
    from concurrent.futures import ThreadPoolExecutor

    result: dict = {'orphans': [], 'deleted': 0, 'errors': 0, 'refused': ''}
    if not _SYNC_TOKEN:
        return {**result, 'refused': 'no_token'}
    listing = _get('/api/r2/list-ids')
    if not listing or not isinstance(listing.get('ids'), list):
        return {**result, 'refused': 'r2_list_failed'}
    from core.library_index import load_library_index
    library_ids = {str(i.get('file_id') or i.get('id') or '') for i in load_library_index()} - {''}
    if not library_ids:
        return {**result, 'refused': 'empty_library_index'}
    # Thread bodies are books too (virtual ones, not in the index): never orphans while the thread exists.
    try:
        from core.thread_book import list_thread_book_ids
        library_ids |= {book_id for book_id, _ in list_thread_book_ids()}
    except Exception as exc:
        return {**result, 'refused': f'thread_scan_failed: {exc}'}
    r2_ids = [str(i) for i in listing['ids']]
    orphans = sorted(set(r2_ids) - library_ids)
    result['orphans'] = orphans
    if not apply or not orphans:
        return result
    if not force and r2_ids and len(orphans) > 0.9 * len(r2_ids):
        return {**result, 'refused': 'too_many_orphans'}
    targets = orphans[:limit] if limit else orphans

    def _delete(book_id: str) -> bool:
        reply = _post('/api/r2/purge', {'id': book_id})
        return bool(reply and reply.get('ok'))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for ok in pool.map(_delete, targets):
            if ok:
                result['deleted'] += 1
            else:
                result['errors'] += 1
    return result


def _push_thread_books_to_r2(cached_ids: set, pushed_books: dict, workers: int = 10) -> dict:
    """Upload every thread (virtual book, not in the library index) as books/<id>.json.

    Same skip rule as library books: only when R2 already has it AND the content fingerprint
    (all files of the group + text patches) equals the one recorded at the last upload.
    Returns {"pushed", "skipped", "errors"}; never raises."""
    from concurrent.futures import ThreadPoolExecutor
    result = {'pushed': 0, 'skipped': 0, 'errors': 0}
    try:
        from core.thread_book import build_thread_book_payload, list_thread_book_ids, thread_fingerprint
        todo = []
        for book_id, group in list_thread_book_ids():
            fp = thread_fingerprint(group, book_id)
            if book_id in cached_ids and pushed_books.get(book_id) == fp:
                result['skipped'] += 1
            else:
                todo.append((book_id, fp))
    except Exception as exc:
        print(f'[cf_sync] thread scan failed: {exc}')
        return {**result, 'errors': 1}

    def _upload(item):
        book_id, fp = item
        try:
            payload = build_thread_book_payload(book_id)
            if payload is None:
                return False
            reply = _post('/api/r2/push-book', {'id': book_id, 'data': payload})
            if reply and reply.get('ok'):
                _record_pushed_books({book_id: fp})
                return True
        except Exception as exc:
            print(f'[cf_sync] thread push failed {book_id}: {exc}')
        return False

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for ok in pool.map(_upload, todo):
            result['pushed' if ok else 'errors'] += 1
    return result


def push_captured_books(file_ids) -> dict:
    """Make just-captured books visible on the phone: body to R2, then the D1 list row.

    Synchronous and never raises. R2 first and per book: a book whose body
    failed to upload stays out of the D1 list (the list must not outrun the
    body) and is reported in 'failed'. Only these records are upserted -- no
    prune, no full-library chunking -- so this is cheap enough to run after
    every extension capture. Anything missed is healed by `manage.py sync-mobile`.
    """
    result: dict = {'pushed': 0, 'failed': [], 'missing': [], 'reason': 'ok'}
    if not _SYNC_TOKEN:
        return {**result, 'reason': 'no_token'}
    wanted = {str(i) for i in (file_ids or []) if i}
    if not wanted:
        return result
    try:
        from core.library_index import load_library_index
        records = [r for r in load_library_index() if (r.get('file_id') or r.get('id')) in wanted]
    except Exception as exc:
        print(f'[cf_sync] push_captured_books index error: {exc}')
        return {**result, 'reason': 'index_error'}
    result['missing'] = sorted(wanted - {str(r.get('file_id') or r.get('id')) for r in records})
    pushed_records = []
    for rec in records:
        book_id = str(rec.get('file_id') or rec.get('id'))
        if push_book_to_r2(book_id, rec.get('path', '')):
            pushed_records.append(rec)
        else:
            result['failed'].append(book_id)
    if pushed_records:
        if _post('/api/d1/sync', {'books': pushed_records}) is not None:
            result['pushed'] = len(pushed_records)
        else:
            result['failed'].extend(str(r.get('file_id') or r.get('id')) for r in pushed_records)
    return result


def push_all_books_to_r2(limit: int = 0, workers: int = 10, skip_existing: bool = True) -> dict:
    """Push all library books to R2 so they are readable without the local server.

    Thin wrapper around _push_all_books_to_r2_impl() that persists the
    result to R2_SYNC_STATUS_FILE regardless of outcome (including the
    early no_token/import_error/skipped_all paths) -- see _write_sync_status().
    """
    result = _push_all_books_to_r2_impl(limit=limit, workers=workers, skip_existing=skip_existing)
    _write_sync_status(result)
    return result


def _push_all_books_to_r2_impl(limit: int = 0, workers: int = 10, skip_existing: bool = True) -> dict:
    """Reads each book via mobile_reader and uploads to /api/r2/push-book on the Worker.
    Uses a thread pool for parallel uploads. Safe to call from a background thread.

    Args:
        limit:         if > 0, stop after this many books.
        workers:       number of parallel upload threads (default 10).
        skip_existing: if True (default), fetch cached IDs from R2 first and skip
                       books already there. Set False to force re-upload everything.

    Returns:
        dict with keys: attempted, pushed, skipped, errors, raw_images,
                        image_backfilled, reason
    """
    from core import book_text
    _empty = dict(attempted=0, pushed=0, skipped=0, errors=0,
                  raw_images=0, image_backfilled=0)
    if not _SYNC_TOKEN:
        print('[cf_sync] push-r2 skipped: no SYNC_TOKEN configured')
        return {**_empty, 'reason': 'no_token'}
    from pathlib import Path as _Path
    from dataclasses import asdict as _asdict
    from concurrent.futures import ThreadPoolExecutor, as_completed
    import threading as _threading

    try:
        from core.library_index import load_library_index
        from mobile_reader import parse_book, parse_book_header
    except Exception as exc:
        print(f'[cf_sync] push_all_books_to_r2 import error: {exc}')
        return {**_empty, 'reason': 'import_error'}

    # Fetch already-cached IDs so we can skip them
    # The listing takes seconds (the Worker pages through R2), so the local index is read while it runs.
    cached_ids: set[str] = set()
    with ThreadPoolExecutor(max_workers=1) as lister:
        listing = lister.submit(_get, '/api/r2/list-ids') if skip_existing else None

        # "In R2" is not "up to date": a book merged/recrawled/edited after its
        # upload still has its old copy there (2026-10-13: the phone kept serving a
        # 1-chapter copy of an 11-chapter book). Skip only when the file's
        # fingerprint still equals the one recorded at the last successful upload.
        pushed_books = _load_pushed_books_manifest() if skip_existing else {}
        all_items = load_library_index()
        r = listing.result() if listing else None
    if r and isinstance(r.get('ids'), list):
        cached_ids = set(r['ids'])
        print(f'[cf_sync] R2 already cached: {len(cached_ids)} books (skipping)')
    candidates = []
    image_only_candidates = []
    stale = 0
    skipped = 0
    for item in all_items:
        book_id = item.get('file_id') or item.get('id') or ''
        if not book_id:
            continue
        book_path = _Path(item.get('path', ''))
        if not book_text.exists(book_path):
            skipped += 1
            continue
        if book_id in cached_ids:
            fingerprint = _book_fingerprint(book_path)
            if pushed_books.get(book_id) == fingerprint:
                skipped += 1
                if skip_existing and _IMAGES_VERIFIED.get(book_id) == fingerprint:
                    continue                         # images already confirmed for this exact book file
                if _has_pushable_images(book_path):
                    image_only_candidates.append((book_id, book_path))
                continue
            stale += 1
        candidates.append((book_id, book_path))
        if limit and len(candidates) >= limit:
            break

    total = len(candidates)
    if image_only_candidates:
        print(f'[cf_sync] R2 image backfill start - {len(image_only_candidates)} cached books')
    if total or image_only_candidates:
        print(f'[cf_sync] R2 push start - {total} books ({stale} already in R2 but changed or unverified), {workers} workers (skipped {skipped})')
    else:
        print(f'[cf_sync] R2 push skipped - all {skipped} books already cached')
    # Threads and raw/images are not index books: they are checked on every pass, also when no book changed.

    pushed = 0
    image_backfilled = 0
    errors = 0
    _lock = _threading.Lock()

    def _upload(book_id, book_path):
        fingerprint = _book_fingerprint(book_path)   # before reading, see push_book_to_r2
        meta = parse_book_header(book_path)
        chapters = [_asdict(ch) for ch in parse_book(book_path)]
        meta['id'] = book_id
        meta['file_id'] = book_id
        result = _post('/api/r2/push-book', {'id': book_id, 'data': {'book': meta, 'chapters': chapters}})
        ok = bool(result and result.get('ok'))
        if ok:
            _record_pushed_books({book_id: fingerprint})
            _, failed_images = _push_book_images(book_id, book_path, skip_existing=skip_existing)
            if failed_images == 0:
                _IMAGES_VERIFIED[book_id] = fingerprint
            return failed_images == 0
        return ok

    def _upload_images_only(book_id, book_path):
        fingerprint = _book_fingerprint(book_path)
        _, failed_images = _push_book_images(book_id, book_path, skip_existing=skip_existing)
        if failed_images == 0:
            _IMAGES_VERIFIED[book_id] = fingerprint
        return failed_images == 0

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_upload, bid, bpath): ('book', bid) for bid, bpath in candidates}
        futures.update({
            pool.submit(_upload_images_only, bid, bpath): ('images', bid)
            for bid, bpath in image_only_candidates
        })
        done = 0
        for future in as_completed(futures):
            kind, bid = futures[future]
            done += 1
            try:
                result = future.result()
                # _push_book_images never raises for per-file failures; it
                # reports them, and the workers above turn "any image failed"
                # into False so the book is counted as an error.
                ok = bool(result)
            except Exception as exc:
                ok = False
                print(f'[cf_sync] error {bid}: {exc}')
            with _lock:
                if ok and kind == 'images':
                    image_backfilled += 1
                elif ok:
                    pushed += 1
                else:
                    errors += 1
            all_total = total + len(image_only_candidates)
            if done % 100 == 0 or done == all_total:
                print(f'[cf_sync] {done}/{all_total} done (ok={pushed} img={image_backfilled} err={errors})')

    try:
        t = _push_thread_books_to_r2(cached_ids, pushed_books, workers)
        errors += t['errors']
        print(f"[cf_sync] threads: pushed {t['pushed']}, skipped {t['skipped']}, errors {t['errors']}")
    except Exception as exc:
        errors += 1
        print(f'[cf_sync] thread push error: {exc}')

    raw_images = 0
    try:
        raw_images, raw_errors = _push_raw_images_to_r2(workers=workers, skip_existing=skip_existing)
        errors += raw_errors
    except Exception as exc:
        errors += 1
        print(f'[cf_sync] raw image backfill error: {exc}')

    print(f'[cf_sync] R2 push complete - pushed:{pushed} image_backfilled:{image_backfilled} raw_images:{raw_images} skipped:{skipped} errors:{errors}')
    reason = 'ok' if total or image_only_candidates or raw_images or errors else 'skipped_all'
    return dict(attempted=total, pushed=pushed, skipped=skipped, errors=errors,
                raw_images=raw_images, image_backfilled=image_backfilled, reason=reason)
