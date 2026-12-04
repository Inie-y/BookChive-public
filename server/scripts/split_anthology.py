"""
SCRIPT_CLASS: operational command
DESTRUCTIVE: writes new raw/ files per split section; original raw file untouched until --apply
DRY_RUN_DEFAULT: yes (--apply to write)
MANAGE_REGISTERED: yes — manage.py split-anthology <file_id> [--apply] [--rebuild]

글회지/연결판매 분리 스크립트.

이름은 같지만 organize.py::run_split_anthology()(`organize.py split-anthology`,
raw/ 전체를 제목 패턴만으로 자동 스캔·분리, file_id 불필요)와는 완전히
다른 도구다: 이쪽은 특정 file_id 하나를 대상으로, 미리 SERIES_DEFS에
계정/제목 매칭 규칙을 하드코딩해둬야만 동작하는 수동 도구 — 제목 패턴만으로는
못 가르는 "여러 계정이 섞인 글회지"를 위한 것. 겹치는 로직 없음 —
devlogs/TODO.md [Cleaning] "split-anthology 명령 이름 충돌" 참고.

사용법:
  python scripts/split_anthology.py 1000007_abababab

기능:
  1. raw/*.txt 파일에서 [챕터 링크] 내 @username 다양성을 감지 (글회지 판별)
  2. SERIES_DEFS 에 정의된 시리즈별로 챕터를 분리
  3. raw/ 에 개별 파일 생성 (원본 raw는 절대 삭제하지 않음)
  4. library 재빌드 (분리된 파일만)

방지 로직:
  detect_multi_author_anthology() 함수는 크롤러/파이프라인에서도 호출 가능.
  챕터 링크에 2개 이상 계정이 섞이면 WARNING 반환.
"""

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.book_doc import RULE as CHAPTER_DIVIDER
from core.settings import RAW_DIR



# ─────────────────────────────────────────────────────────────
# 시리즈 정의 — 새 글회지를 분리할 때 여기에 추가
# account_filter: None 이면 계정 무관, title_match 만 사용
# ─────────────────────────────────────────────────────────────
SERIES_DEFS: dict = {}


# ─────────────────────────────────────────────────────────────
# 글회지 감지 (방지 로직) — 다른 모듈에서 import 가능
# ─────────────────────────────────────────────────────────────
def detect_multi_author_anthology(raw_text: str) -> list[str]:
    """챕터 링크 섹션에서 @username 목록을 추출한다.

    반환값이 2개 이상이면 글회지/연결판매 → 분리 필요.
    """
    pattern = re.compile(
        r'https://www\.postype\.com/@([^/]+)/post/\d+',
        re.IGNORECASE,
    )
    accounts = sorted(set(pattern.findall(raw_text)))
    return accounts


# ─────────────────────────────────────────────────────────────
# 내부 유틸
# ─────────────────────────────────────────────────────────────
def _extract_chapter_link_map(raw_text: str) -> dict[int, str]:
    """챕터 번호 → Postype @username 매핑을 반환."""
    pattern = re.compile(
        r'^\s*(\d+)\.\s+https://www\.postype\.com/@([^/]+)/post/(\d+)',
        re.MULTILINE,
    )
    return {int(m.group(1)): m.group(2) for m in pattern.finditer(raw_text)}


def _extract_chapter_link_entries(raw_text: str) -> dict[int, str]:
    """챕터 번호 → 전체 링크 라인 매핑."""
    pattern = re.compile(
        r'^\s*(\d+)\.\s+(https://www\.postype\.com/@[^\s]+.*)',
        re.MULTILINE,
    )
    return {int(m.group(1)): m.group(2).strip() for m in pattern.finditer(raw_text)}


def _make_file_id(series: str, author: str, source_id: str) -> str:
    key = f"{author}_{series}_{source_id}"
    h = hashlib.md5(key.encode()).hexdigest()[:8]
    safe = re.sub(r'[^\w가-힣]', '_', f"{author}_{series}")
    return f"{safe}_{h}"


def _yaml_header(title: str, author: str, tags: list[str], adult: bool,
                 file_id: str, source_id: str) -> str:
    tags_str = "\n".join(f'  - "{t}"' for t in tags)
    adult_str = "true" if adult else "false"
    return (
        "---\n"
        f'title: "{title}"\n'
        f'author: "{author}"\n'
        f"adult: {adult_str}\n"
        f"tags:\n{tags_str}\n"
        f'file_id: "{file_id}"\n'
        f'source: "postype (글회지 분리 — 원본: {source_id})"\n'
        "crawl_version: 1\n"
        "---\n"
    )


def _text_header(title: str, author: str, tags: list[str], source_id: str) -> str:
    tag_str = " ".join(f"#{t}" for t in tags)
    return (
        f"Author: {author}\n"
        f"Title: {title}\n"
        f"Source: postype (anthology split)\n"
        f"Original file: {source_id}\n"
        f"Tags: {tag_str}\n"
    )


def _build_chapter_link_section(link_entries: dict[int, str], indices: list[int]) -> str:
    lines = ["[chapter links]"]
    renumbered = 1
    for orig_idx in sorted(indices):
        entry = link_entries.get(orig_idx, "")
        if entry:
            lines.append(f"  {renumbered}. {entry}")
            renumbered += 1
    return "\n".join(lines)


def _anthology_item_id(file_id: str, series: str, author: str) -> str:
    return hashlib.sha1(f"{file_id}\0{author}\0{series}".encode("utf-8")).hexdigest()[:12]


def _split_raw_into_chapter_blocks(raw_text: str) -> list[tuple[int, str, str]]:
    """raw 본문에서 챕터 블록을 분리.

    반환: [(chapter_1based_index, title, body), ...]
    """
    # 헤더(YAML + 텍스트 메타) 이후 부분만
    # CHAPTER_DIVIDER 로 분리
    divider = CHAPTER_DIVIDER
    parts = raw_text.split(divider)

    results = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        # 챕터 번호·제목 라인: "N. 제목"
        m = re.match(r'^(\d+)\.\s+(.+?)(?:\n|$)', part)
        if not m:
            continue
        idx = int(m.group(1))
        title = m.group(2).strip()
        body = part[m.end():].strip()
        results.append((idx, title, body))

    return results


def _write_series_raw(
    dest_path: Path,
    file_id: str,
    title: str,
    author: str,
    tags: list[str],
    adult: bool,
    source_id: str,
    chapter_blocks: list[tuple[int, str, str]],
    link_entries: dict[int, str],
    orig_indices: list[int],
) -> None:
    yaml_hdr = _yaml_header(title, author, tags, adult, file_id, source_id)
    txt_hdr = _text_header(title, author, tags, source_id)
    link_section = _build_chapter_link_section(link_entries, orig_indices)

    body_parts = []
    for new_idx, (_orig, ch_title, ch_body) in enumerate(chapter_blocks, 1):
        body_parts.append(f"{CHAPTER_DIVIDER}\n\n{new_idx}. {ch_title}\n\n{ch_body}")

    content = (
        yaml_hdr
        + "\n"
        + txt_hdr
        + "\n"
        + link_section
        + "\n\n"
        + "\n\n".join(body_parts)
        + "\n"
    )
    dest_path.write_text(content, encoding="utf-8")
    print(f"  → 작성: {dest_path.name}  ({len(chapter_blocks)}화)")


# ─────────────────────────────────────────────────────────────
# 메인 분리 실행
# ─────────────────────────────────────────────────────────────
def build_split_anthology_plan(file_id: str) -> dict:
    raw_path: Path | None = None
    for candidate in [RAW_DIR / f"{file_id}.txt", RAW_DIR / file_id]:
        if candidate.exists():
            raw_path = candidate
            break
    warnings: list[str] = []
    if raw_path is None:
        return {
            "planId": hashlib.sha1(file_id.encode("utf-8")).hexdigest()[:16],
            "opId": "split-anthology",
            "title": "Split anthology",
            "summary": f"raw file not found: {file_id}",
            "risk": "high",
            "items": [],
            "warnings": [f"raw file not found: {file_id}"],
        }

    raw_text = raw_path.read_text(encoding="utf-8")
    accounts = detect_multi_author_anthology(raw_text)
    defs = SERIES_DEFS.get(file_id)
    if len(accounts) < 2:
        warnings.append(f"single account file: {accounts}")
    if not defs:
        warnings.append(f"SERIES_DEFS has no entry for {file_id}")
        defs = []

    ch_to_account = _extract_chapter_link_map(raw_text)
    all_blocks = _split_raw_into_chapter_blocks(raw_text)
    items: list[dict] = []
    for defn in defs:
        series = defn["series"]
        author = defn["author"]
        acc_filter = defn.get("account_filter")
        title_match = defn["title_match"]
        matched: list[tuple[int, str, str]] = []
        for orig_idx, ch_title, ch_body in all_blocks:
            account = ch_to_account.get(orig_idx, "unknown")
            if acc_filter and account != acc_filter:
                continue
            if not title_match(ch_title):
                continue
            matched.append((orig_idx, ch_title, ch_body))
        if not matched:
            continue
        matched.sort(key=lambda x: x[0])
        new_id = _make_file_id(series, author, file_id)
        items.append({
            "itemId": _anthology_item_id(file_id, series, author),
            "targetId": new_id,
            "title": f"{series} by {author}",
            "summary": f"{len(matched)} chapters -> raw/{new_id}.txt",
            "before": {
                "sourceId": file_id,
                "sourcePath": raw_path.name,
                "chapterNumbers": [idx for idx, _title, _body in matched],
            },
            "after": {
                "newRawId": new_id,
                "series": series,
                "author": author,
                "chapterCount": len(matched),
                "sampleChapters": [title for _idx, title, _body in matched[:5]],
            },
            "actions": [
                f"create raw/{new_id}.txt",
                "keep original raw unchanged",
            ],
            "warnings": [],
            "applyArgs": {"fileId": file_id, "series": series, "author": author},
            "status": "pending",
        })

    return {
        "planId": hashlib.sha1(json.dumps(
            [(it["itemId"], it["targetId"], it["before"]["chapterNumbers"]) for it in items],
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")).hexdigest()[:16],
        "opId": "split-anthology",
        "title": "Split anthology",
        "summary": f"{len(all_blocks)} chapters -> {len(items)} defined series",
        "risk": "high",
        "items": items,
        "warnings": warnings,
    }


def split_anthology(file_id: str, dry_run: bool = False, include_series: set[str] | None = None) -> list[str]:
    """file_id에 해당하는 raw 파일을 SERIES_DEFS에 따라 분리.

    반환: 생성된 new file_id 목록.
    """
    # raw 파일 경로 탐색
    raw_path: Path | None = None
    for candidate in [
        RAW_DIR / f"{file_id}.txt",
        RAW_DIR / file_id,
    ]:
        if candidate.exists():
            raw_path = candidate
            break
    if raw_path is None:
        print(f"[ERROR] raw 파일을 찾을 수 없습니다: {file_id}")
        return []

    raw_text = raw_path.read_text(encoding="utf-8")

    # 글회지 감지
    accounts = detect_multi_author_anthology(raw_text)
    if len(accounts) < 2:
        print(f"[INFO] 단일 계정 파일입니다 ({accounts}). 분리 불필요.")
        return []

    print(f"글회지 감지: {len(accounts)}개 계정 → {accounts[:6]}{'...' if len(accounts)>6 else ''}")

    defs = SERIES_DEFS.get(file_id)
    if not defs:
        print(f"[ERROR] SERIES_DEFS에 '{file_id}' 정의가 없습니다.")
        print("  scripts/split_anthology.py 의 SERIES_DEFS 에 시리즈 정의를 추가하세요.")
        return []

    # 챕터 링크 맵 (인덱스 → 계정, 인덱스 → 링크 라인)
    ch_to_account = _extract_chapter_link_map(raw_text)
    link_entries = _extract_chapter_link_entries(raw_text)

    # 챕터 블록 파싱
    all_blocks = _split_raw_into_chapter_blocks(raw_text)
    print(f"총 {len(all_blocks)}개 챕터 파싱 완료")

    created = []
    for defn in defs:
        series = defn["series"]
        author = defn["author"]
        if include_series is not None and series not in include_series:
            continue
        acc_filter = defn.get("account_filter")
        title_match = defn["title_match"]
        tags = defn.get("tags", [])
        adult = defn.get("adult", False)

        # 매칭 챕터 수집
        matched: list[tuple[int, str, str]] = []
        matched_orig_indices: list[int] = []
        for orig_idx, ch_title, ch_body in all_blocks:
            account = ch_to_account.get(orig_idx, "unknown")
            if acc_filter and account != acc_filter:
                continue
            if not title_match(ch_title):
                continue
            matched.append((orig_idx, ch_title, ch_body))
            matched_orig_indices.append(orig_idx)

        if not matched:
            print(f"  [{series}] 매칭된 챕터 없음 — 건너뜀")
            continue

        # 챕터를 원본 번호순 정렬
        matched.sort(key=lambda x: x[0])

        file_id_new = _make_file_id(series, author, file_id)
        dest_path = RAW_DIR / f"{file_id_new}.txt"

        print(f"\n  [{series}] by {author}  ({len(matched)}화)")
        print(f"    file_id: {file_id_new}")
        print(f"    챕터 범위: {matched[0][0]}-{matched[-1][0]}")

        if dry_run:
            for orig_idx, title, _ in matched[:3]:
                print(f"      [{orig_idx:03d}] {title}")
            if len(matched) > 3:
                print(f"      ... ({len(matched)-3}개 더)")
            continue

        _write_series_raw(
            dest_path=dest_path,
            file_id=file_id_new,
            title=series,
            author=author,
            tags=tags,
            adult=adult,
            source_id=file_id,
            chapter_blocks=matched,
            link_entries=link_entries,
            orig_indices=matched_orig_indices,
        )
        created.append(file_id_new)

    return created


def rebuild_for_ids(file_ids: list[str]) -> None:
    """분리된 파일들만 library 재빌드."""
    from scripts.rebuild_helpers import rebuild_ids
    rebuild_ids(file_ids)


# ─────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────
def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="글회지 raw 파일을 시리즈별로 분리합니다.")
    parser.add_argument("file_id", help="분리할 raw 파일의 file_id (확장자 제외)")
    parser.add_argument("--dry", action="store_true", help="파일 생성 없이 미리보기만")
    parser.add_argument("--rebuild", action="store_true", help="분리 후 library 재빌드")
    args = parser.parse_args()

    created = split_anthology(args.file_id, dry_run=args.dry)

    if created and not args.dry:
        print(f"\n생성된 파일: {created}")
        if args.rebuild:
            rebuild_for_ids(created)
        else:
            print("재빌드하려면 --rebuild 옵션을 추가하세요.")
            print(f"  python manage.py split-anthology {args.file_id} --rebuild")


if __name__ == "__main__":
    main()
