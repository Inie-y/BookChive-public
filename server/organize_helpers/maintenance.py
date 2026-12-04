"""Housekeeping ops for raw/ + links.txt, split out of organize.py.

Handles sync (remove deleted-file URLs from .done + output_index +
links.txt), clean (remove completed URLs from links.txt), prune (delete old
backups), and recover (best-effort re-match missing source URLs). Same split
as crawl.py/crawl_helpers: file/index I/O plus its own logic, no CLI
dispatch here.
"""
import json
from pathlib import Path
import re as _re

from core.backup_prune import prune_configured_backups
from core.cluster import choose_output_title
from core.done_index import load_done_index, rebuild_done_index, url_canonical
from core.file_inventory import text_files
from core.merge import parse_existing_output
from core.settings import LINKS_PLAIN, LOG_DIR, RAW_DIR, load_settings
from core.writer import write_output_group


def _collected_output_urls() -> set:
    """.done 인덱스 + input/+output/ 헤더 스캔으로 완료 URL 집합을 반환한다.

    .done만 쓰면 수동 배치한 파일이나 인덱스 미갱신 파일이 누락된다.
    clean 정확도를 위해 항상 파일 헤더도 추가 스캔한다.
    """
    seen: set = set(load_done_index())
    for p in text_files(RAW_DIR):
        try:
            text = p.read_text(encoding='utf-8', errors='ignore')
        except Exception:
            continue
        m_div = _HEADER_DIVIDER_RE.search(text)
        header = text[:m_div.start()] if m_div else text
        for m in _HEADER_URL_RE.finditer(header):
            raw = m.group().rstrip(')')
            seen.add(url_canonical(raw))
            seen.add(raw)
    return seen


def run_clean_links():
    """완료된 작업의 URL을 links.txt에서 제거한다."""
    links_path = Path(LINKS_PLAIN)
    if not links_path.exists():
        print('  links.txt가 없습니다.')
        return
    done_urls = _collected_output_urls()
    raw_lines = links_path.read_text(encoding='utf-8').splitlines()
    keep, removed = [], []
    for line in raw_lines:
        url = line.strip()
        if url.startswith(('http://', 'https://')) and (url_canonical(url) in done_urls or url in done_urls):
            removed.append(url)
        else:
            keep.append(line)
    if not removed:
        print(f'  제거할 링크 없음 (input/+output/에서 {len(done_urls)}개 URL 확인)')
    else:
        links_path.write_text('\n'.join(keep) + ('\n' if keep else ''), encoding='utf-8')
        remaining = sum(1 for l in keep if l.strip().startswith(('http://', 'https://')))
        print(f'  {len(removed)}개 제거. 남은 URL: {remaining}개')
        for url in removed:
            print(f'    - {url}')


def run_sync_done():
    """삭제된 output 파일의 URL을 .done + output_index.json + links.txt에서 제거한다.

    파일 삭제 → URL 제거 (단방향).
    URL이 실수로 지워져도 파일은 건드리지 않는다.

    skip_existing 판단에 쓰이는 캐시가 두 개다:
      - output/.done        → URL 기반 매칭
      - output_index.json   → 저자+제목 기반 매칭
    둘 다 재생성해야 삭제된 파일이 "이미 존재"로 잡히지 않는다.
    """
    links_path = Path(LINKS_PLAIN)

    # 1. 현재 .done 로드 (재생성 전 스냅샷)
    old_done: set[str] = load_done_index()

    # 2. output/ 실존 파일 기반으로 .done 재생성
    new_count = rebuild_done_index()
    new_done: set[str] = load_done_index()

    # 3. 사라진 URL = 파일이 삭제됨
    removed_urls = old_done - new_done
    if not removed_urls:
        print(f'  삭제된 파일 없음 (.done: {new_count}개 URL)')
        return

    print(f'  삭제된 파일에서 URL {len(removed_urls)}개 감지')
    for u in sorted(removed_urls)[:20]:
        print(f'    - {u}')
    if len(removed_urls) > 20:
        print(f'    ... 외 {len(removed_urls) - 20}개')

    # 5. links.txt에서도 제거
    if links_path.exists():
        raw_lines = links_path.read_text(encoding='utf-8').splitlines()
        keep, cleaned = [], []
        for line in raw_lines:
            url = line.strip()
            if url.startswith(('http://', 'https://')) and (
                url in removed_urls or url_canonical(url) in removed_urls
            ):
                cleaned.append(url)
            else:
                keep.append(line)
        if cleaned:
            links_path.write_text('\n'.join(keep) + ('\n' if keep else ''), encoding='utf-8')
            remaining = sum(1 for l in keep if l.strip().startswith(('http://', 'https://')))
            print(f'  links.txt에서 {len(cleaned)}개 제거. 남은 URL: {remaining}개')
        else:
            print(f'  links.txt에서 제거할 URL 없음 (이미 정리됨)')

    print(f'  .done 재생성 완료: {new_count}개 URL')


_HEADER_DIVIDER_RE = _re.compile(r'(?m)^─{10,}')
_HEADER_URL_RE = _re.compile(r'https?://\S+')


def prune_old_backups(days=None):
    """backup 폴더(하위 폴더 포함)에서 N일 이상 지난 백업을 삭제한다 (core.backup_prune)."""
    return prune_configured_backups(days)


