"""
SCRIPT_CLASS: operational command
DESTRUCTIVE: writes new raw/ files per series; original raw file untouched until --apply
DRY_RUN_DEFAULT: yes (--apply to write)
MANAGE_REGISTERED: yes — manage.py split <file_id> [--apply] [--rebuild]

Joara / 일반 raw 파일 내 혼합 시리즈를 제목 패턴으로 자동 분리.

사용법:
  python scripts/split_series.py <file_id>            # dry-run (미리보기)
  python scripts/split_series.py <file_id> --apply    # 실제 분리 + rebuild

동작:
  1. raw/<file_id>.txt 의 챕터 블록을 파싱
  2. 챕터 제목에서 시리즈명을 추출 (후행 숫자/괄호 제거)
  3. 시리즈별로 raw 파일 생성 (원본 raw 절대 삭제하지 않음)
  4. --apply 시 각 신규 파일 rebuild
"""

import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.book_doc import RULE as CHAPTER_DIVIDER
from core.settings import RAW_DIR


# 제목에서 무시할 prefix 패턴
_NOTICE_RE    = re.compile(r'^\s*\[(?:공지|알림|안내|이벤트|번외)\]')
_BRACKET_RE   = re.compile(r'^\s*\[[^\]]+\]\s*')     # [무엇] 앞 대괄호
_ANGLE_RE     = re.compile(r'^\s*<[^>]+>\s*')         # <완결> 등 꺾쇠

def _series_key(raw_title: str) -> str:
    """챕터 제목 → 시리즈 그룹 키.

    처리 순서:
      1. 공지/꺾쇠/대괄호 prefix 제거
      2. 앞 화수 제거: "10. 어니스트와..." → "어니스트와..."
      3. 후행 패턴 (긴 것 먼저):
         "시리즈 10 부제목 전체" → "시리즈"
         "시리즈(1) 부제"       → "시리즈"
         "시리즈 10화"          → "시리즈"
         "시리즈 52"            → "시리즈"
    """
    t = raw_title.strip()

    if _NOTICE_RE.match(t):
        return "_notices"

    t = _ANGLE_RE.sub("", t)
    t = _BRACKET_RE.sub("", t).strip()
    if not t:
        return "_misc"

    # 앞 화수 번호 제거: "10. 시리즈명" → "시리즈명"
    t = re.sub(r'^\d+\.\s+', '', t)

    # 후행 패턴: 긴 것부터 순서대로 적용 (alternation 순서 버그 회피)
    t = re.sub(r'\s+\d+\s+.+$',   '', t)   # " 10 부제목 전체"
    t = re.sub(r'\s*\(\d+\).*$',  '', t)   # "(1) 부제목"
    t = re.sub(r'\s+\d+화.*$',    '', t)   # " 10화" 또는 " 10화(+리뷰)"
    t = re.sub(r'\s+\d+$',        '', t)   # 끝 단독 숫자

    return t.strip() or raw_title.strip()


def _parse_raw(raw_text: str) -> tuple[str, str, list[tuple[int, str, str]]]:
    """
    raw 파일 파싱.
    반환: (yaml_header, text_header, [(orig_num, title, body), ...])
    """
    # YAML 헤더 분리 (--- ... ---)
    yaml_hdr = ""
    text_hdr = ""
    rest = raw_text

    if raw_text.startswith("---"):
        end = raw_text.find("\n---\n", 3)
        if end >= 0:
            yaml_hdr = raw_text[: end + 5]
            rest = raw_text[end + 5:]

    # 텍스트 헤더 (첫 번째 챕터 구분자 전까지)
    div_pos = rest.find(CHAPTER_DIVIDER)
    if div_pos >= 0:
        text_hdr = rest[:div_pos]
        rest = rest[div_pos:]
    else:
        text_hdr = ""

    # 챕터 블록 분리
    parts = rest.split(CHAPTER_DIVIDER)
    chapters: list[tuple[int, str, str]] = []

    for part in parts:
        part = part.strip()
        if not part:
            continue
        m = re.match(r'^(\d+)\.\s+(.+?)(?:\n|$)', part)
        if not m:
            continue
        orig_num = int(m.group(1))
        title    = m.group(2).strip()
        body     = part[m.end():].strip()
        chapters.append((orig_num, title, body))

    return yaml_hdr, text_hdr, chapters


def _make_file_id(series_key: str, source_id: str) -> str:
    key  = f"{source_id}_{series_key}"
    h    = hashlib.md5(key.encode()).hexdigest()[:8]
    safe = re.sub(r'[^\w가-힣]', '_', series_key)[:40]
    return f"{safe}_{h}"


def _write_split_raw(
    dest_path: Path,
    file_id: str,
    series_name: str,
    orig_yaml: str,
    orig_text_hdr: str,
    chapters: list[tuple[int, str, str]],
    source_id: str,
) -> None:
    # YAML 헤더: title/file_id 갱신
    yaml = orig_yaml
    yaml = re.sub(r'^title:\s*".+"', f'title: "{series_name}"', yaml, flags=re.MULTILINE)
    yaml = re.sub(r'^file_id:\s*".+"', f'file_id: "{file_id}"', yaml, flags=re.MULTILINE)
    yaml = re.sub(
        r'^source:\s*".+"',
        f'source: "joara (split from {source_id})"',
        yaml,
        flags=re.MULTILINE,
    )

    # 텍스트 헤더: 제목 갱신
    txt = re.sub(r'^((?:Title|제목):\s*).+', rf'\g<1>{series_name}', orig_text_hdr, flags=re.MULTILINE)
    txt = re.sub(r'\n((?:Original file|원본파일):.+)?\n', f'\nOriginal file: {source_id}\n', txt)

    # 챕터 블록
    blocks = []
    for new_idx, (orig_num, title, body) in enumerate(chapters, 1):
        blocks.append(f"{CHAPTER_DIVIDER}\n\n{orig_num}. {title}\n\n{body}")

    content = yaml + "\n" + txt.rstrip() + "\n\n" + "\n\n".join(blocks) + "\n"
    dest_path.write_text(content, encoding="utf-8")
    print(f"  → {dest_path.name}  ({len(chapters)}화)")


def _load_split_groups(file_id: str) -> tuple[Path | None, str, str, str, dict[str, list[tuple[int, str, str]]]]:
    raw_path = RAW_DIR / f"{file_id}.txt"
    if not raw_path.exists():
        raw_path = RAW_DIR / file_id
    if not raw_path.exists():
        return None, "", "", "", {}

    text = raw_path.read_text(encoding="utf-8")
    yaml_hdr, text_hdr, chapters = _parse_raw(text)
    groups: dict[str, list[tuple[int, str, str]]] = defaultdict(list)
    for ch in chapters:
        key = _series_key(ch[1])
        groups[key].append(ch)

    misc_keys = [k for k, v in groups.items() if len(v) == 1 and k not in ("_notices",)]
    misc_chs: list[tuple[int, str, str]] = []
    for k in misc_keys:
        if k != _series_key(groups[k][0][1]):
            continue
        misc_chs.extend(groups.pop(k))
    if misc_chs:
        groups["_misc"].extend(misc_chs)

    return raw_path, text, yaml_hdr, text_hdr, groups


def _split_item_id(file_id: str, group_key: str) -> str:
    return hashlib.sha1(f"{file_id}\0{group_key}".encode("utf-8")).hexdigest()[:12]


def build_split_plan(file_id: str) -> dict:
    """Return structured split preview data for Admin plan UI."""
    raw_path, text, _yaml_hdr, _text_hdr, groups = _load_split_groups(file_id)
    if raw_path is None:
        return {
            "planId": hashlib.sha1(file_id.encode("utf-8")).hexdigest()[:16],
            "opId": "split",
            "title": "Split mixed series",
            "summary": f"raw file not found: {file_id}",
            "risk": "high",
            "items": [],
            "warnings": [f"raw file not found: {file_id}"],
        }

    total_chapters = sum(len(chs) for chs in groups.values())
    items: list[dict] = []
    for key, chs in sorted(groups.items(), key=lambda x: -len(x[1])):
        chs_sorted = sorted(chs, key=lambda x: x[0])
        series_name = key[1:] if key.startswith("_") else key
        new_id = _make_file_id(series_name, file_id)
        items.append({
            "itemId": _split_item_id(file_id, key),
            "targetId": new_id,
            "title": series_name,
            "summary": f"{len(chs_sorted)} chapters -> raw/{new_id}.txt",
            "before": {
                "sourceId": file_id,
                "sourcePath": raw_path.name,
                "chapterNumbers": [num for num, _title, _body in chs_sorted],
            },
            "after": {
                "newRawId": new_id,
                "chapterCount": len(chs_sorted),
                "sampleChapters": [title for _num, title, _body in chs_sorted[:5]],
            },
            "actions": [
                f"create raw/{new_id}.txt",
                "keep original raw unchanged",
            ],
            "warnings": ["misc bucket requires manual review"] if key == "_misc" else [],
            "applyArgs": {
                "fileId": file_id,
                "groupKey": key,
            },
            "status": "pending",
        })

    plan_seed = [(it["itemId"], it["targetId"], it["before"]["chapterNumbers"]) for it in items]
    return {
        "planId": hashlib.sha1(json.dumps(plan_seed, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16],
        "opId": "split",
        "title": "Split mixed series",
        "summary": f"{total_chapters} chapters -> {len(items)} group(s)",
        "risk": "high",
        "items": items,
    }


def split_series(file_id: str, dry_run: bool = True, include_keys: set[str] | None = None) -> list[str]:
    """
    file_id raw 파일을 시리즈별로 분리.
    반환: 생성된 file_id 목록 (dry_run=True 이면 빈 리스트).
    """
    raw_path, text, yaml_hdr, text_hdr, groups = _load_split_groups(file_id)
    if raw_path is None:
        print(f"[ERROR] raw 파일 없음: {file_id}")
        return []
    if not groups:
        print(f"[ERROR] 챕터 블록을 파싱할 수 없습니다.")
        return []

    total_chapters = sum(len(chs) for chs in groups.values())
    print(f"\n[SPLIT] {file_id}  ({total_chapters}화 → {len(groups)}개 시리즈)\n")

    # 결과 출력
    created: list[str] = []
    for key, chs in sorted(groups.items(), key=lambda x: -len(x[1])):
        if include_keys is not None and key not in include_keys:
            continue
        chs_sorted = sorted(chs, key=lambda x: x[0])
        label = key if not key.startswith("_") else f"({key})"
        print(f"  [{len(chs):3d}화]  {label}")
        for orig_num, title, _ in chs_sorted[:3]:
            print(f"           {orig_num:3d}. {title[:60]}")
        if len(chs) > 3:
            print(f"           ... ({len(chs)-3}화 더)")

        if dry_run:
            continue

        if key.startswith("_"):
            series_name = key[1:]   # "_notices" → "notices"
        else:
            series_name = key

        new_id   = _make_file_id(series_name, file_id)
        dest     = RAW_DIR / f"{new_id}.txt"
        _write_split_raw(dest, new_id, series_name, yaml_hdr, text_hdr, chs_sorted, file_id)
        created.append(new_id)

    if dry_run:
        print(f"\n[DRY-RUN] --apply 를 추가하면 위 {len(groups)}개 파일이 생성됩니다.")
    else:
        print(f"\n[DONE] {len(created)}개 파일 생성 완료.")

    return created


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("file_id")
    parser.add_argument("--apply",   action="store_true")
    parser.add_argument("--rebuild", action="store_true")
    args = parser.parse_args()

    created = split_series(args.file_id, dry_run=not args.apply)

    if created and args.rebuild:
        from scripts.rebuild_helpers import rebuild_ids
        rebuild_ids(created)
