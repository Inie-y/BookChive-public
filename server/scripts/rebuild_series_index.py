"""
SCRIPT_CLASS: operational command
DESTRUCTIVE: regenerates series/*.json index files; raw files untouched; safe to re-run
DRY_RUN_DEFAULT: yes (--apply to write)
MANAGE_REGISTERED: yes — manage.py rebuild-series-index [--apply] [--merge]

rebuild_series_index.py — raw/ YAML을 스캔해 series/ 인덱스를 재생성한다.

series/는 raw 파일의 파생 인덱스다. 이 스크립트가 언제든 재생성 가능하면
series/*.json이 오염되거나 삭제돼도 복구할 수 있다.

사용법:
  python scripts/rebuild_series_index.py              # 전체 재생성
  python scripts/rebuild_series_index.py --dry-run    # 변경 없이 출력만
  python scripts/rebuild_series_index.py --merge      # 기존 series/ 유지 + 누락만 추가

순서 결정 우선순위:
  1. raw YAML front-matter의 published_at
  2. body 안 chapters 블록의 published_at (fallback)
  3. 삽입 순서 유지
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from core.raw_metadata import split_front_matter, load_raw
from core.series_registry import _sort_sources
from core.settings import RAW_DIR, SERIES_DIR

_CHAPTER_DATE_RE = re.compile(
    r'published_at\s*:\s*["\']?(\d{4}-\d{2}-\d{2})["\']?',
    re.IGNORECASE,
)


def _extract_published_at_from_body(body: str) -> str:
    """body 텍스트의 chapters 블록에서 첫 번째 published_at을 뽑는다."""
    m = _CHAPTER_DATE_RE.search(body)
    return m.group(1) if m else ""


def _raw_paths() -> list[Path]:
    if not RAW_DIR.exists():
        return []
    return sorted(
        p for p in RAW_DIR.glob("*.txt")
        if not p.name.startswith(".")
    )


def _series_filename(series_id: str) -> Path:
    filename = series_id.replace(":", "_").replace("/", "_") + ".json"
    return SERIES_DIR / filename


def _load_existing(series_id: str) -> dict:
    path = _series_filename(series_id)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def scan_raw_files() -> dict[str, dict]:
    """raw/*.txt를 스캔해 series_id → {meta, sources} 매핑을 만든다."""
    series_map: dict[str, dict] = defaultdict(lambda: {
        "id": "", "title": "", "author": "", "platform": "", "sources": []
    })

    for path in _raw_paths():
        try:
            doc = load_raw(path)
        except Exception as e:
            print(f"  [WARN] {path.name} 읽기 실패: {e}")
            continue

        meta = doc.meta
        series_id = str(meta.get("series_id") or "").strip()
        if not series_id:
            continue

        file_id = str(meta.get("file_id") or path.stem).strip()
        if not file_id:
            continue

        # published_at: front-matter 우선, 없으면 body fallback
        published_at = str(meta.get("published_at") or "").strip()
        if not published_at:
            _, body = split_front_matter(doc.text)
            published_at = _extract_published_at_from_body(body)

        # platform: series_id의 첫 segment (postype:1234 → postype)
        platform = series_id.split(":")[0] if ":" in series_id else ""

        entry = series_map[series_id]
        entry["id"] = series_id
        if not entry["platform"]:
            entry["platform"] = platform
        if not entry["author"] and meta.get("author"):
            entry["author"] = str(meta["author"])
        if not entry["title"] and meta.get("series_title"):
            entry["title"] = str(meta["series_title"])

        # 중복 file_id 방지
        existing_ids = {s["file_id"] for s in entry["sources"]}
        if file_id not in existing_ids:
            entry["sources"].append({
                "file_id":      file_id,
                "published_at": published_at,
            })

    # 각 시리즈 sources를 published_at 기준 정렬
    for entry in series_map.values():
        entry["sources"] = _sort_sources(entry["sources"])

    return dict(series_map)


def rebuild(dry_run: bool = False, merge: bool = False) -> None:
    print(f"raw/ 스캔 중... ({RAW_DIR})")
    scanned = scan_raw_files()
    print(f"  발견된 시리즈: {len(scanned)}개")

    if not dry_run:
        SERIES_DIR.mkdir(parents=True, exist_ok=True)

    written = 0
    skipped = 0

    for series_id, entry in sorted(scanned.items()):
        path = _series_filename(series_id)

        if merge and path.exists():
            # 기존 파일에 누락된 file_id만 추가
            existing = _load_existing(series_id)
            existing_ids = {
                s["file_id"] if isinstance(s, dict) else s
                for s in (existing.get("sources") or existing.get("entries") or [])
            }
            new_sources = list(existing.get("sources") or [])
            added = 0
            for src in entry["sources"]:
                if src["file_id"] not in existing_ids:
                    new_sources.append(src)
                    added += 1
            if added == 0:
                skipped += 1
                continue
            existing["sources"] = _sort_sources(new_sources)
            final = existing
        else:
            final = entry

        print(f"  {'[DRY] ' if dry_run else ''}쓰기: {path.name}  ({len(final.get('sources', []))}개 파일)")
        if not dry_run:
            path.write_text(
                json.dumps(final, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        written += 1

    print(f"\n완료: {written}개 파일 {'생성 예정' if dry_run else '생성'}, {skipped}개 변경 없음")


def main() -> None:
    parser = argparse.ArgumentParser(description="series/ 인덱스 재생성")
    parser.add_argument("--dry-run",  action="store_true", help="변경 없이 출력만")
    parser.add_argument("--merge",    action="store_true", help="기존 series/ 유지 + 누락만 추가")
    args = parser.parse_args()
    rebuild(dry_run=args.dry_run, merge=args.merge)


if __name__ == "__main__":
    main()
