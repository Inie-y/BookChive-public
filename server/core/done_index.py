"""저장 완료 URL 인덱스 (.done) 관리.

raw/.done: 저장 성공한 URL을 한 줄씩 기록.
clean/중복 체크 시 전체 raw/ 스캔 대신 이 인덱스를 사용한다.
"""
from __future__ import annotations

import re
import threading
from pathlib import Path

from core.library_store import write_text_atomic
from core.settings import DONE_INDEX, RAW_DIR

_done_lock = threading.Lock()
_done_cache: set[str] | None = None


def _load_done_index_unlocked() -> set[str]:
    global _done_cache
    if _done_cache is None:
        if DONE_INDEX.exists():
            _done_cache = set(DONE_INDEX.read_text(encoding='utf-8').splitlines())
        else:
            _done_cache = set()
    return _done_cache


def url_canonical(url: str) -> str:
    """URL을 정규화된 비교 키로 변환한다.

    Joara viewer URL은 cid 파라미터가 세션마다 바뀌므로
    bookCode+sortno 조합으로만 비교한다.
    """
    url = url.strip().rstrip('/')
    if re.search(r'joara\.com/viewer', url, re.IGNORECASE):
        bc = re.search(r'bookCode=(\d+)', url)
        sn = re.search(r'sortno=(\d+)', url)
        if bc and sn:
            return f'joara:{bc.group(1)}:{sn.group(1)}'
    return url


def _append_done_urls(items: list) -> None:
    """items의 url 필드를 canonical 형태로 .done에 추가한다."""
    urls = [
        url_canonical(item.get('url', '').strip())
        for item in items
        if (item.get('url') or '').strip().startswith(('http://', 'https://'))
    ]
    if not urls:
        return
    with _done_lock:
        existing = _load_done_index_unlocked()
        new_entries = [u for u in urls if u not in existing]
        if new_entries:
            with DONE_INDEX.open('a', encoding='utf-8') as f:
                for u in new_entries:
                    f.write(u + '\n')
            existing.update(new_entries)


def load_done_index() -> set[str]:
    """저장 완료 URL canonical 키 집합을 반환한다."""
    with _done_lock:
        return set(_load_done_index_unlocked())


def clean_links_file(links_path) -> tuple[int, int]:
    """links_path에서 .done에 있는 URL을 제거한다. (removed, remaining) 반환."""
    links_path = Path(links_path)
    if not links_path.exists():
        return 0, 0
    done = load_done_index()
    if not done:
        lines = [
            l for l in links_path.read_text(encoding='utf-8').splitlines()
            if l.strip().startswith(('http://', 'https://'))
        ]
        return 0, len(lines)
    raw = links_path.read_text(encoding='utf-8').splitlines()
    keep, removed = [], 0
    for line in raw:
        url = line.strip()
        if url.startswith(('http://', 'https://')) and (url_canonical(url) in done or url in done):
            removed += 1
        else:
            keep.append(line)
    if removed:
        write_text_atomic(links_path, '\n'.join(keep) + ('\n' if keep else ''))
    remaining = sum(1 for l in keep if l.strip().startswith(('http://', 'https://')))
    return removed, remaining


def rebuild_done_index() -> int:
    """raw/ front-matter + 구 input/output/ 헤더를 스캔해 .done을 재생성하고 URL 수를 반환한다."""
    import os as _os
    seen: set[str] = set()

    # raw/ front-matter의 source: 필드에서 URL 수집 (새 포맷)
    # 커버/썸네일 이미지 CDN URL은 제외 — 플랫폼 URL만 수집
    _CONTENT_URL_PAT = re.compile(
        r'^source:\s*"?(https?://(?:www\.postype\.com|[a-z0-9-]+\.postype\.com'
        r'|www\.joara\.com|dcinside\.com|arca\.live|naver\.com)[^"\s]*)"?\s*$'
    )
    if RAW_DIR.exists():
        # os.scandir avoids per-file stat that glob triggers on Windows
        with _os.scandir(RAW_DIR) as it:
            entries = [e.path for e in it if e.is_file() and e.name.endswith('.txt')]
        for path_str in entries:
            try:
                # Read only first 1 KB — YAML front-matter fits well within that
                with open(path_str, encoding='utf-8', errors='ignore') as fh:
                    head = fh.read(1024)
            except Exception:
                continue
            lines = head.splitlines()
            if not lines or lines[0].strip() != '---':
                continue
            for line in lines[1:]:
                if line.strip() == '---':
                    break
                m = _CONTENT_URL_PAT.match(line)
                if m:
                    seen.add(url_canonical(m.group(1)))
                    break

    with _done_lock:
        DONE_INDEX.write_text(
            '\n'.join(sorted(seen)) + ('\n' if seen else ''), encoding='utf-8'
        )
        global _done_cache
        _done_cache = set(seen)
    return len(seen)
