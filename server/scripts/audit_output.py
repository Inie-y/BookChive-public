"""
SCRIPT_CLASS: validation/audit
DESTRUCTIVE: no (read-only; writes no files)
DRY_RUN_DEFAULT: n/a (report-only)
MANAGE_REGISTERED: yes — manage.py audit

output/ 전체 파일 품질 감사 스크립트.
파싱 오류, 메타데이터 누락, 챕터 구조 문제를 분류해서 리포트 출력.

실행: python manage.py audit
      python scripts/audit_output.py
"""

import io
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from core import book_text  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_RANGE_RE = re.compile(r'(\d+)\s*[~～]\s*(\d+)\s*화')
ILLUST_LOCAL_RE = re.compile(r'\[(?:image|삽화): (images/[^\]]+)\]')


def _expected_chapters(stem: str) -> int | None:
    m = _RANGE_RE.search(stem)
    if m:
        return int(m.group(2)) - int(m.group(1)) + 1
    return None


def _record_issue(issues: dict, stats: dict, key: str, message: str) -> None:
    issues[key].append(message)
    stats[key] += 1


def _safe_parse_header(p: Path, name: str, issues: dict, stats: dict, parse_book_header) -> dict | None:
    """Returns the parsed header dict, or None (with a parse_error already
    recorded) if parse_book_header() raised -- callers must `continue` on
    None, exactly like the pre-extraction inline try/except did."""
    try:
        return parse_book_header(p)
    except Exception as e:
        _record_issue(issues, stats, 'parse_error', f'{name}: {e}')
        return None


def _check_metadata_issues(header: dict, name: str, issues: dict, stats: dict) -> None:
    author = header.get('author', '')
    fandom = header.get('fandom', '')
    pairing = header.get('pairing', [])
    tags = header.get('tags', [])
    candidate_tags = header.get('candidateTags', [])

    if not fandom:
        _record_issue(issues, stats, 'no_fandom', name)
    if not pairing:
        _record_issue(issues, stats, 'no_pairing', name)
    if not tags:
        _record_issue(issues, stats, 'no_tags', name)
    if not candidate_tags:
        _record_issue(issues, stats, 'no_candidate_tags', name)
    if author.lower() in ('unknown', 'noname', 'null', ''):
        _record_issue(issues, stats, 'author_unknown', name)


def _safe_parse_chapters(p: Path, name: str, issues: dict, stats: dict, parse_book) -> list | None:
    """Mirror of _safe_parse_header() for the chapter-body parse step --
    kept as a separate function (not merged with the header one) because
    the two try/except blocks record different parse_error messages and
    the metadata checks must run between them even when this one fails."""
    try:
        return parse_book(p)
    except Exception as e:
        _record_issue(issues, stats, 'parse_error', f'{name} (chapter): {e}')
        return None


def _check_chapter_structure(p: Path, chapters: list, name: str, issues: dict, stats: dict) -> None:
    n_chapters = len(chapters)

    if n_chapters == 0:
        _record_issue(issues, stats, 'zero_chapters', name)
        return

    expected = _expected_chapters(p.parent.name)
    if expected and abs(n_chapters - expected) > max(2, expected * 0.1):
        issues['chapter_mismatch'].append(
            f'{name}: 파일명 암시 {expected}화, 실제 {n_chapters}챕터'
        )
        stats['chapter_mismatch'] += 1

    empty = [i for i, ch in enumerate(chapters) if not (ch.body or '').strip()]
    short = [i for i, ch in enumerate(chapters)
             if (ch.body or '').strip() and len((ch.body or '').strip()) < 150]
    if empty:
        issues['has_empty_body'].append(f'{name}: {len(empty)}개 챕터 본문 없음 (idx {empty[:3]})')
        stats['has_empty_body'] += 1
    if short:
        issues['has_short_body'].append(f'{name}: {len(short)}개 챕터 150자 미만 (idx {short[:3]})')
        stats['has_short_body'] += 1


def _check_dead_illustrations(p: Path, name: str, issues: dict, stats: dict) -> None:
    try:
        raw = book_text.read(p)
        dead = [m.group(1) for m in ILLUST_LOCAL_RE.finditer(raw)
                if not (p.parent / m.group(1)).exists()]
        if dead:
            issues['has_dead_illust'].append(f'{name}: {len(dead)}개 ({dead[0]}…)')
            stats['has_dead_illust'] += 1
    except Exception:
        pass


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')  # type: ignore[attr-defined]
    except Exception:
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

    from mobile_reader import parse_book_header, parse_book
    from core.settings import LIBRARY_DIR

    OUTPUT = LIBRARY_DIR

    issues: dict[str, list[str]] = defaultdict(list)
    stats = {
        'total': 0,
        'parse_error': 0,
        'no_fandom': 0,
        'no_pairing': 0,
        'no_tags': 0,
        'no_candidate_tags': 0,
        'author_unknown': 0,
        'zero_chapters': 0,
        'chapter_mismatch': 0,
        'has_empty_body': 0,
        'has_short_body': 0,
        'has_dead_illust': 0,
    }

    def section(title: str, key: str, show_all: bool = False) -> None:
        items = issues[key]
        if not items:
            return
        print(f'\n{"─"*W}')
        print(f'  [{key}]  {title}  ({len(items)}개)')
        print(f'{"─"*W}')
        limit = len(items) if show_all else 20
        for line in items[:limit]:
            print(f'  · {line}')
        if len(items) > limit:
            print(f'  … 외 {len(items) - limit}개')

    # library/ 구조: library/<id>/output.txt
    output_files = sorted(OUTPUT / bid / 'output.txt' for bid in book_text.library_ids())
    stats['total'] = len(output_files)

    for p in output_files:
        name = p.parent.name  # file_id

        header = _safe_parse_header(p, name, issues, stats, parse_book_header)
        if header is None:
            continue

        _check_metadata_issues(header, name, issues, stats)

        chapters = _safe_parse_chapters(p, name, issues, stats, parse_book)
        if chapters is None:
            continue

        _check_chapter_structure(p, chapters, name, issues, stats)
        _check_dead_illustrations(p, name, issues, stats)

    W = 70
    print('=' * W)
    print('  BookChive library/ 품질 감사 리포트')
    print('=' * W)
    print(f'  총 파일: {stats["total"]}개')
    print()
    print(f'  파싱 오류          : {stats["parse_error"]:>4}개')
    print(f'  챕터 0개           : {stats["zero_chapters"]:>4}개')
    print(f'  챕터 수 불일치     : {stats["chapter_mismatch"]:>4}개')
    print(f'  빈 챕터 본문       : {stats["has_empty_body"]:>4}개')
    print(f'  짧은 챕터 (150자↓) : {stats["has_short_body"]:>4}개')
    print(f'  fandom 없음        : {stats["no_fandom"]:>4}개')
    print(f'  pairing 없음       : {stats["no_pairing"]:>4}개')
    print(f'  태그 없음          : {stats["no_tags"]:>4}개')
    print(f'  후보태그 없음      : {stats["no_candidate_tags"]:>4}개')
    print(f'  작가 미상          : {stats["author_unknown"]:>4}개')
    print(f'  죽은 삽화 마커     : {stats["has_dead_illust"]:>4}개')

    section('파싱 오류', 'parse_error')
    section('챕터 0개 (구조 인식 실패 의심)', 'zero_chapters')
    section('챕터 수 불일치', 'chapter_mismatch')
    section('빈 본문 챕터 포함', 'has_empty_body')
    section('150자 미만 챕터 포함', 'has_short_body')
    section('죽은 삽화 마커', 'has_dead_illust')
    section('fandom 없음 (상위 20개)', 'no_fandom')
    section('작가 미상 (Unknown/noname/null)', 'author_unknown')

    print(f'\n{"="*W}')
    print('  보강 포인트 요약')
    print(f'{"="*W}')
    if stats['zero_chapters']:
        print('  -> organize.py: 챕터 미인식 파일 감지 + 경고 플래그')
    if stats['chapter_mismatch']:
        print('  -> organize.py: 파일명 화수 힌트 vs 실제 챕터 수 불일치 감지')
    if stats['has_empty_body']:
        print('  -> organize.py: 빈 본문 챕터 자동 제거 (prune-empty-chapters)')
    if stats['has_short_body']:
        print('  -> organize.py: 150자 미만 챕터 목록 출력 + 수동 검토 플래그')
    if stats['has_dead_illust']:
        print('  -> organize.py: prune-dead-images 실행 대상 확인')
    if stats['no_fandom']:
        print('  -> organize.py: fandom이 비어있는 파일에 자동 추론 강화')
    if stats['author_unknown']:
        print('  -> crawl.py: Unknown/noname 작가 파일 추출 시 작가 인식 강화')
    print()

    # Machine-readable summary for the Admin web UI -- the human-oriented
    # print()s above are a fixed-width report table meant for a terminal, and
    # none of them match parseLine()'s done/warn/error keyword heuristics
    # (worse: "파싱 오류" always contains "오류" and gets misread as an error
    # line even when the count is 0). See DEVLOG [Cleaning P15].
    print('[AUDIT_JSON]' + json.dumps({
        'total': stats['total'],
        'parseError': stats['parse_error'],
        'zeroChapters': stats['zero_chapters'],
        'chapterMismatch': stats['chapter_mismatch'],
        'hasEmptyBody': stats['has_empty_body'],
        'hasShortBody': stats['has_short_body'],
        'noFandom': stats['no_fandom'],
        'noPairing': stats['no_pairing'],
        'noTags': stats['no_tags'],
        'noCandidateTags': stats['no_candidate_tags'],
        'authorUnknown': stats['author_unknown'],
        'hasDeadIllust': stats['has_dead_illust'],
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()
