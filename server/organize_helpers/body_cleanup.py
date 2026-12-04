"""Generic (site-agnostic) body noise removal for raw/, split out of
organize.py.

Handles strip-meta (legacy source-link/date/views lines + trailing local
illustration-marker noise), prune-unpurchased (drop payment-UI-only
chapters), and resort (re-sort chapters by episode/volume/part) -- unlike
organize_helpers/site_fixups.py, none of these are tied to a specific
source site. Pure text transforms plus their own file I/O -- no CLI dispatch
here (that stays in organize.py, same split as crawl.py/crawl_helpers).
"""
import re
from pathlib import Path
import re as _re

from core.archive_format import split_on_divider
from core.file_inventory import text_files
from core.merge import parse_existing_output
from core.output import _invalidate_parse_cache, backup_existing_file
from core.output_render import build_output_text
from core.settings import RAW_DIR

from organize_helpers.review_flow import _is_unpurchased_body
from organize_helpers.structure import organize_sort_items_for_output


_ILLUST_LOCAL_RE = _re.compile(r'\[(?:image|삽화): images/[^\]]+\]')


def _strip_trailing_illust_noise(body: str) -> str:
    """챕터 본문 끝의 로컬 삽화 마커와 주변 짧은 크레딧 라인을 제거한다.

    예시 (본문 맨 끝에만 적용):
      [삽화: images/[C+] Cherry.../illust_001.png]
      C, [삽화: images/.../illust_001.png]
      C+.
    """
    lines = body.rstrip('\n').splitlines()
    cut = len(lines)
    found_illust = False
    for i in range(len(lines) - 1, -1, -1):
        stripped = lines[i].strip()
        if not stripped:
            continue  # 빈 줄은 판단 보류
        if _ILLUST_LOCAL_RE.search(stripped):
            found_illust = True
            cut = i
            continue
        # 한글 없고 15자 이하인 짧은 라인 → 크레딧/저작권 후보
        has_korean = any('가' <= c <= '힣' for c in stripped)
        if not has_korean and len(stripped) <= 15:
            cut = i
            continue
        break  # 실제 본문 → 종료
    if not found_illust:
        return body.rstrip('\n')
    return '\n'.join(lines[:cut]).rstrip('\n')


def run_prune_unpurchased():
    """본문이 미구매 결제 UI 텍스트뿐인 챕터를 output 파일에서 제거한다.

    파일별로 미구매 챕터 목록을 보여주고 Y/N 확인 후 제거한다.
    챕터가 모두 제거되면 파일 삭제를 확인한다.
    """
    out = Path(RAW_DIR)
    total_files = 0
    total_chapters = 0

    for p in sorted(out.glob('*.txt')):
        try:
            items = parse_existing_output(p)
        except Exception:
            continue
        if not items:
            continue

        unpurchased = [item for item in items if _is_unpurchased_body(item.get('body') or '')]
        if not unpurchased:
            continue

        total_files += 1
        total_chapters += len(unpurchased)
        remaining = [item for item in items if item not in unpurchased]

        print(f'  {p.name}: 미구매 {len(unpurchased)}개 발견')
        for item in unpurchased:
            print(f'    - {item.get("title") or "(제목 없음)"}')

        if not remaining:
            backup_existing_file(p)
            p.unlink()
            print(f'  → 전체 미구매, 파일 삭제')
        else:
            backup_existing_file(p)
            result, _ = build_output_text(remaining, output_path=p)
            p.write_text(result, encoding='utf-8')
            _invalidate_parse_cache(p)
            print(f'  → {len(unpurchased)}개 제거, {len(remaining)}개 유지')

    if total_files == 0:
        print('  미구매 챕터가 없습니다.')
    else:
        print(f'\n  총 {total_files}개 파일, {total_chapters}개 챕터 처리.')


def strip_meta_from_outputs(progress_callback=None) -> dict:
    """본문에서 구형식 원문 링크/날짜/조회수 줄 및 trailing 삽화 노이즈를 제거한다.
    Returns: {'changed': int, 'skipped': int, 'total': int}
    """
    body_meta_pat = re.compile(r'^(원문 링크|날짜|조회수)\s*:.*$\n?', re.MULTILINE)
    paths = text_files(RAW_DIR)
    changed = skipped = 0
    for i, p in enumerate(paths):
        if progress_callback:
            progress_callback(i, len(paths), p.name)
        try:
            text = p.read_text(encoding='utf-8', errors='ignore')
        except Exception:
            skipped += 1
            continue
        divider_idx = text.find('─' * 10)
        if divider_idx < 0:
            skipped += 1
            continue
        file_header = text[:divider_idx]
        body = text[divider_idx:]

        # 1. 구형식 메타 줄 제거
        new_body = body_meta_pat.sub('', body)
        new_body = re.sub(r'\n{4,}', '\n\n\n', new_body)

        # 2. 챕터별 trailing 삽화 노이즈 제거 (로컬 이미지 마커 + 짧은 크레딧)
        if _ILLUST_LOCAL_RE.search(new_body):
            section_divider = re.compile(
                r'(────────────────────────────────────────)',
            )
            parts = section_divider.split(new_body)
            # parts: [before_first_div, '───...', chapter1, '───...', chapter2, ...]
            cleaned_parts = []
            for j, part in enumerate(parts):
                if section_divider.fullmatch(part):
                    cleaned_parts.append(part)
                else:
                    cleaned_parts.append(_strip_trailing_illust_noise(part))
            new_body = ''.join(cleaned_parts)

        if new_body == body:
            skipped += 1
            continue
        p.write_text(file_header + new_body, encoding='utf-8')
        changed += 1
    return {'changed': changed, 'skipped': skipped, 'total': len(paths)}


def resort_output_chapters(progress_callback=None) -> dict:
    """기존 병합 파일의 챕터 순서를 화/권/부 기준으로 재정렬한다.
    Returns: {'changed': int, 'skipped': int, 'total': int, 'warnings': list}
    """
    paths = text_files(RAW_DIR)
    changed = skipped = 0
    all_warnings: list[str] = []
    for i, p in enumerate(paths):
        if progress_callback:
            progress_callback(i, len(paths), p.name)
        try:
            text = p.read_text(encoding='utf-8', errors='surrogateescape')
        except Exception:
            skipped += 1
            continue
        parts = split_on_divider(text)
        if len(parts) < 2:
            skipped += 1
            continue
        items = parse_existing_output(p)
        if not items:
            skipped += 1
            continue
        sorted_items = organize_sort_items_for_output(items)
        if [x.get('title', '') for x in items] == [x.get('title', '') for x in sorted_items]:
            skipped += 1
            continue
        new_text, warnings = build_output_text(sorted_items)
        if not new_text:
            skipped += 1
            continue
        yaml_end = text.find('\n---\n', 3)
        if yaml_end > 0:
            original_yaml = text[:yaml_end + 5]
            new_yaml_end = new_text.find('\n---\n', 3)
            if new_yaml_end > 0:
                new_text = original_yaml + new_text[new_yaml_end + 5:]
        backup_existing_file(p)
        p.write_text(new_text, encoding='utf-8', errors='surrogateescape')
        changed += 1
        if warnings:
            all_warnings.extend(f'{p.name}: {w}' for w in warnings[:3])
    return {'changed': changed, 'skipped': skipped, 'total': len(paths), 'warnings': all_warnings}
