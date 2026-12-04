"""File-structure cleanup for raw/, split out of organize.py.

Core structural helpers: filename metadata fixes, the anthology
splitter, URL-slug title recovery, and episode/cluster/sort utilities
shared by the other organize_helpers/output_*.py modules (merge-group
resolution, inventory/rename, consolidation) and by organize.py's OPS
dispatch. Pure file/text transforms plus their own I/O -- no CLI
dispatch here (that stays in organize.py, same split as
crawl.py/crawl_helpers).
"""
from pathlib import Path
import re
import re as _re

from core.cluster import cluster_base
from core.merge import normalized_match_text, parse_existing_output
from core.normalize import (
    has_explicit_episode_marker, is_special_title, normal_episode_no,
    normalize_series_title, parse_episode_components,
    parse_episode_components_with_trailing_fallback,
)
from core.output import (
    _invalidate_parse_cache, backup_existing_file, make_output_filename, sort_items_for_output,
)
from core.output_render import build_output_text
from core.postype_parsing import is_generic_postype_series_name, normalize_postype_series_name
from core.settings import RAW_DIR
from core.text_parse import _author_from_filename
from core.title_policy import normalize_episode_number_display, strip_adult_for_compare
from core.utils import safe_filename


def _fix_meta_in_file(path: Path, new_author: str, new_title: str) -> bool:
    """output 파일의 YAML frontmatter와 헤더 메타 줄을 수정하고 필요 시 파일명도 변경한다."""
    try:
        text = path.read_text(encoding='utf-8')
    except Exception as e:
        print(f'  읽기 실패: {e}')
        return False

    # YAML frontmatter 수정
    def _replace_yaml(m):
        block = m.group(0)
        block = _re.sub(r'(?m)^author: .*$', f'author: "{new_author}"', block)
        block = _re.sub(r'(?m)^title: .*$', f'title: "{new_title}"', block)
        return block

    new_text = _re.sub(r'(?s)^---\n.*?\n---\n', _replace_yaml, text, count=1)

    # 헤더 메타 줄 수정 (작가:, 제목: 행)
    new_text = _re.sub(r'(?m)^(Author|작가): .*$', lambda m: f'{m.group(1)}: {new_author}', new_text)
    new_text = _re.sub(r'(?m)^(Title|제목): .*$', lambda m: f'{m.group(1)}: {new_title}', new_text)

    if new_text == text:
        print('  변경사항 없음')
        return False

    backup_existing_file(path)
    path.write_text(new_text, encoding='utf-8')

    # 파일명도 변경
    new_stem = f'[{safe_filename(new_author, fallback="Unknown")}] {safe_filename(new_title)}'
    new_path = path.parent / f'{new_stem}.txt'
    if new_path != path and not new_path.exists():
        path.rename(new_path)
        print(f'  파일명 변경: {path.name} → {new_path.name}')
    else:
        print(f'  메타 수정 완료: {path.name}')
    return True


_SLASH_PART_RE = _re.compile(
    r'^(.+?)\s*/\s*(상|중|하)편?\s*$',
)
_SMC_SUFFIX_TITLE_RE = _re.compile(
    r'^(.+?)\s+(상|중|하|上|中|下)편?\s*$',
    _re.IGNORECASE,
)
# "골목세탁소 - 4부 (완결)", "비를 피하는 방법 - 2부" 같은 패턴
_NUMBERED_PART_ANTHOLOGY_RE = _re.compile(
    r'^(.+?)\s*[-_ ]+\d+\s*부\s*(?:\([^)]*\))?\s*$',
    _re.IGNORECASE,
)
_PART_KO_TO_HAN = {'상': '上', '중': '中', '하': '下', '上': '上', '中': '中', '下': '下'}


def _anthology_extract(title: str) -> tuple:
    """챕터 제목에서 (normalized_base, 표준화된_전체_제목) 반환.

    "수프 데이즈 / 상편"   → ("수프데이즈", "수프 데이즈 上")
    "골목세탁소 - 4부 (완결)" → ("골목세탁소",   "골목세탁소 - 4부 (완결)")
    "여우의 고집"             → ("늑대의순정",   "여우의 고집")
    """
    t = title.strip()
    m = _SLASH_PART_RE.match(t)
    if m:
        base = m.group(1).strip()
        part = _PART_KO_TO_HAN.get(m.group(2), m.group(2))
        return normalized_match_text(base), f'{base} {part}'
    m = _SMC_SUFFIX_TITLE_RE.match(t)
    if m:
        base = m.group(1).strip()
        part = _PART_KO_TO_HAN.get(m.group(2), m.group(2))
        return normalized_match_text(base), f'{base} {part}'
    m = _NUMBERED_PART_ANTHOLOGY_RE.match(t)
    if m:
        base = m.group(1).strip()
        return normalized_match_text(base), t  # 챕터 제목은 원본 유지
    return normalized_match_text(t), t


def _is_anthology_structurally(items: list) -> bool:
    """파일이 여러 독립 작품이 묶인 모음집인지 감지한다.

    챕터 제목에서 기준 스토리명이 2개 이상 다르고, 적어도 하나가
    '스토리명 / 상편', '스토리명 上', 또는 '스토리명 - N부' 형식일 때 anthology로 판단한다.

    Structural detection over a LIST of chapter items -- distinct from
    scripts/consolidate_series.py::_is_anthology_by_keyword(title), which
    just literal-matches anthology keywords in one title string for merge
    grouping. Different input, different question, no shared caller.
    Renamed apart 2026-09-07 (was both `_is_anthology`).
    """
    has_part_format = False
    bases = set()
    for item in items:
        title = item.get('title', '')
        nbase, _ = _anthology_extract(title)
        bases.add(nbase)
        if (
            _SLASH_PART_RE.match(title.strip())
            or _SMC_SUFFIX_TITLE_RE.match(title.strip())
            or _NUMBERED_PART_ANTHOLOGY_RE.match(title.strip())
        ):
            has_part_format = True
    return has_part_format and len(bases) >= 2


def run_split_anthology():
    """여러 독립 작품이 강제로 묶인 파일을 각각의 파일로 분리한다.

    탐지 기준: 챕터 제목 중 '스토리명 / 상편' 형식이 하나 이상 있고,
              기준 스토리명이 2개 이상 다를 때.

    출력 예:
      [C+] Flavor 上~下.txt (12챕터 9개 스토리)
        → [C+] 수프 데이즈 上~下.txt  (상편 + 하편)
        → [C+] 랜덤 로맨스 上~下.txt    (상편 + 하편)
        → [C+] 여우의 고집.txt           (단편)
        → ... (나머지)

    이름은 같지만 `manage.py split-anthology <file_id>`
    (scripts/split_anthology.py::split_anthology())와는 완전히 다른 도구다:
    이 함수는 raw/ 전체를 스캔해 제목 패턴(상/중/하편, N부)만으로 자동
    감지·분리하고 대상 file_id를 받지 않는다. scripts/ 쪽은 특정 file_id
    하나를 대상으로, 미리 코드에 하드코딩해둔 SERIES_DEFS(계정/제목 매칭
    규칙)가 있어야만 동작하는 수동 도구다(제목 패턴만으로는 계정이 섞인
    "글회지"를 못 갈라서 별도로 존재함). 겹치는 로직 없음 — devlogs/TODO.md
    [Cleaning] "split-anthology 명령 이름 충돌" 참고.
    """
    out = Path(RAW_DIR)
    total_files = 0

    for p in sorted(out.glob('*.txt')):
        try:
            items = parse_existing_output(p)
        except Exception:
            continue
        if len(items) < 2 or not _is_anthology_structurally(items):
            continue

        author = items[0].get('author') or _author_from_filename(p) or 'Unknown'

        # 챕터를 기준 스토리별로 그룹핑 (입력 순서 보존)
        groups: dict = {}   # nbase → [item, ...]
        group_order: list = []
        group_bases: dict = {}  # nbase → 표시용 base 문자열 (첫 출현)

        for item in items:
            nbase, std_title = _anthology_extract(item.get('title', ''))
            if nbase not in groups:
                groups[nbase] = []
                group_order.append(nbase)
                # 표시용 base: 패턴 구분자 이전 부분 ("/" 또는 " - N부" 앞)
                raw = item.get('title', '').strip()
                m = (_SLASH_PART_RE.match(raw)
                     or _SMC_SUFFIX_TITLE_RE.match(raw)
                     or _NUMBERED_PART_ANTHOLOGY_RE.match(raw))
                group_bases[nbase] = m.group(1).strip() if m else raw

            new_item = dict(item)
            new_item['title'] = std_title
            new_item['raw_title'] = std_title
            new_item['series_title'] = group_bases.get(nbase, std_title)
            new_item['order'] = len(groups[nbase]) + 1
            groups[nbase].append(new_item)

        print(f'\n  분리: {p.name}  ({len(group_order)}개 스토리)')

        # 각 스토리별 파일 저장
        created = []
        for nbase in group_order:
            group_items = groups[nbase]
            new_filename = make_output_filename(group_items, author)
            new_path = p.parent / new_filename
            # 파일명 충돌 방지
            if new_path.exists() and new_path.resolve() != p.resolve():
                stem, suffix = new_path.stem, new_path.suffix
                idx = 2
                while new_path.exists():
                    new_path = p.parent / f'{stem} ({idx}){suffix}'
                    idx += 1
            result, _ = build_output_text(group_items, output_path=new_path)
            new_path.write_text(result, encoding='utf-8')
            print(f'    → {new_path.name}  ({len(group_items)}챕터)')
            created.append(new_path)

        # 원본 삭제
        backup_existing_file(p)
        p.unlink()
        _invalidate_parse_cache(p)
        total_files += 1

    if total_files == 0:
        print('  분리 대상 파일이 없습니다.')
    else:
        print(f'\n  총 {total_files}개 파일 분리 완료.')


def _decode_url_slug(title: str) -> str:
    """URL form-encoded slug에서 공백을 복원한다.

    + 가 존재할 때만 URL form-encoded로 판단하고, + 와 - 를 공백으로 변환한다.
    + 없이 - 만 있는 일반 제목(예: '사랑-이야기')은 건드리지 않는다.
    """
    if '+' not in title:
        return title
    result = title.replace('+', ' ').replace('-', ' ')
    return _re.sub(r' +', ' ', result).strip()


def run_fix_url_titles():
    """파일명의 URL form-encoding(+ → 공백, - → 공백)을 복원한다."""
    out = Path(RAW_DIR)
    changed = skipped = 0
    for p in sorted(out.glob('*.txt')):
        m = _re.match(r'^(\[[^\]]+\])\s+(.+)$', p.stem)
        if not m:
            skipped += 1
            continue
        title_part = m.group(2)
        decoded = _decode_url_slug(title_part)
        if decoded == title_part:
            skipped += 1
            continue
        try:
            text = p.read_text(encoding='utf-8', errors='ignore')
        except Exception:
            skipped += 1
            continue
        author_m = _re.search(r'(?m)^author: "([^"]*)"', text)
        author = author_m.group(1) if author_m else _re.sub(r'^\[|\]$', '', m.group(1))
        print(f'  {p.name}')
        print(f'    "{title_part}" → "{decoded}"')
        if _fix_meta_in_file(p, author, decoded):
            changed += 1
        else:
            skipped += 1
    print(f'\n  {changed}개 파일 수정 / {skipped}개 해당 없음')


_DASH_STEM_RE = _re.compile(r'^([^\[\]]{1,30}?) - (.+)$')


_UNKNOWN_EXTRA_EPISODE_SUFFIX_RE = re.compile(
    r'^(.*\S)\s+(\d+(?:\.\d+)?)\s*[-–—]\s*\?\s*$',
    re.IGNORECASE,
)

# "고슴도치 관찰일기 01 Magic" → group(1)="고슴도치 관찰일기"
# Leading or padded episode number followed by subtitle word(s).
# Requires at least one non-numeric character after the number (to avoid stripping pure N suffixes
# which are already handled by cluster_base / normalize_series_title).
_EPISODE_WITH_SUBTITLE_RE = re.compile(
    r'^(.*\S)\s+\d{1,3}(?:\.\d+)?\s+(?:\([^)]*\)\s+)?\S.*$',
    re.IGNORECASE,
)


def _unknown_extra_episode_match(title):
    return _UNKNOWN_EXTRA_EPISODE_SUFFIX_RE.match(
        normalize_episode_number_display(strip_adult_for_compare(title or ''))
    )


def organize_cluster_base(title):
    """기존 output 정리용 시리즈 키. 추출기 공용 parser보다 보수적인 병합 정책을 둔다."""
    m = _unknown_extra_episode_match(title)
    if m:
        base = normalize_series_title(m.group(1)) or m.group(1)
        return base.strip(' -_'), True
    base, has_marker = cluster_base(title)
    if has_marker:
        return base, has_marker
    # "시리즈 01 부제", "시리즈 17.1 (JM's gallery) 부제" 등 postype 에피소드+부제 패턴
    clean = normalize_episode_number_display(strip_adult_for_compare(title or ''))
    m2 = _EPISODE_WITH_SUBTITLE_RE.match(clean)
    if m2:
        stripped = (normalize_series_title(m2.group(1)) or m2.group(1)).strip(' -_')
        if stripped and len(stripped) < len(clean) - 2:
            return stripped, True
    return base, has_marker


def organize_parse_episode_components(title):
    """기존 output 정리용 정렬 키. '20-?'는 20화 바로 뒤 추가편으로 둔다."""
    m = _unknown_extra_episode_match(title)
    if not m:
        # Same trailing-bare-number fallback core/output.py's sort key uses
        # -- shared 2026-09-07 so this path and initial-save sort agree.
        return parse_episode_components_with_trailing_fallback(title)
    base_title = f'{m.group(1)} {m.group(2)}'
    part, volume, episode, _ = parse_episode_components(base_title)
    try:
        episode = float(m.group(2)) if '.' in m.group(2) else int(m.group(2))
    except ValueError:
        episode = 999999
    return (part, volume, episode, 10000)


def organize_has_explicit_episode_marker(title):
    return bool(_unknown_extra_episode_match(title)) or has_explicit_episode_marker(title)


def organize_normal_episode_no(title):
    m = _unknown_extra_episode_match(title)
    if m:
        value = m.group(2)
        return float(value) if '.' in value else int(value)
    return normal_episode_no(title)


def _organize_base_title_for_sort(title):
    t = normalize_episode_number_display(strip_adult_for_compare(title))
    t = re.sub(r'^\d+(?:\.\d+)?\s*화\s*[-–—]\s*', '', t).strip()
    t = re.sub(r'\s*[\(\[]\s*\d+\s*[\)\]]\s*$', '', t).strip()
    return t


def _organize_resolve_same_episode_order(items):
    result = []
    i = 0
    while i < len(items):
        episode = organize_parse_episode_components(items[i].get('title', ''))[2]
        group = []
        j = i
        while j < len(items) and organize_parse_episode_components(items[j].get('title', ''))[2] == episode:
            group.append(items[j])
            j += 1

        if len(group) == 1 or episode == 999999:
            result.extend(group)
        else:
            prev_base = _organize_base_title_for_sort(result[-1].get('title', '')) if result else None
            if prev_base:
                continuations = [x for x in group if _organize_base_title_for_sort(x.get('title', '')) == prev_base]
                others = [x for x in group if _organize_base_title_for_sort(x.get('title', '')) != prev_base]
                if continuations:
                    result.extend(continuations + sorted(others, key=lambda x: x.get('order', 0)))
                else:
                    result.extend(group)
            else:
                result.extend(sorted(group, key=lambda x: x.get('order', 0)))
        i = j
    return result


def organize_sort_items_for_output(items):
    """기존 output consolidation 전용 정렬. 일반 저장 정렬은 text_extractor.py에 둔다."""
    if not any(_unknown_extra_episode_match(item.get('title', '')) for item in items):
        return sort_items_for_output(items)

    normal = [x for x in items if not is_special_title(x.get('title', '')) and not x.get('_subtitle_source')]
    special = [x for x in items if is_special_title(x.get('title', '')) or x.get('_subtitle_source')]
    normal_numbered = [x for x in normal if organize_has_explicit_episode_marker(x.get('title', ''))]
    normal_unnumbered = [x for x in normal if not organize_has_explicit_episode_marker(x.get('title', ''))]

    def _ep_key(x):
        return (organize_parse_episode_components(x.get('title', '')), x.get('order', 0))

    if normal_unnumbered and len(normal_numbered) < len(normal_unnumbered):
        normal_sorted = sorted(normal, key=lambda x: x.get('order', 0))
    elif normal_unnumbered:
        normal_sorted = sorted(normal_numbered, key=_ep_key) + sorted(normal_unnumbered, key=lambda x: x.get('order', 0))
    else:
        normal_sorted = sorted(normal, key=_ep_key)

    special_sorted = sorted(special, key=_ep_key)
    return _organize_resolve_same_episode_order(normal_sorted) + special_sorted


def _is_diverse_anthology(items) -> bool:
    """챕터 제목의 클러스터 베이스가 다양하면 True (앤솔로지 = 관련 없는 단편 모음).

    조건: 4개 이상 아이템 AND 고유 베이스가 3개 이상 AND 전체 아이템의 40% 초과.
    이 경우 series key override를 막아 다른 파일과의 잘못된 병합을 방지한다.
    """
    if len(items) < 4:
        return False
    bases: set[str] = set()
    for item in items:
        base, _ = organize_cluster_base(item.get('title', ''))
        if base:
            bases.add(base.casefold())
    return len(bases) >= 3 and len(bases) > len(items) * 0.4


def output_series_key_for_existing_file(path, items):
    if not items:
        return ''
    author = _author_from_filename(path) or items[0].get('author') or 'Unknown'
    for item in items:
        item.setdefault('author', author)
        if not item.get('author'):
            item['author'] = author
    stem = Path(path).stem
    stem_title = re.sub(r'^\[[^\]]+\]\s*', '', stem).strip()
    _lc_m = re.match(r'^(.+?) - .+? - \d+ - 소설(?:\s*-.*)?$', stem_title)
    if _lc_m:
        stem_title = _lc_m.group(1)
    title, _stem_has_marker = organize_cluster_base(stem_title)

    series_titles = [
        normalize_postype_series_name(item.get('series_title', ''))
        for item in items
        if normalize_postype_series_name(item.get('series_title', ''))
    ]
    # series_title이 전 챕터 동일하고 의미 있는 이름이면 그걸 시리즈 키로 사용
    # 포스타입·조아라 모두 적용 (기존에는 조아라만 적용하던 버그 수정)
    if (
        series_titles
        and not is_generic_postype_series_name(series_titles[0])
    ):
        # series_title에서 trailing 화수 제거 후 비교 — "Build Me Up 1" vs "Build Me Up 2"가
        # 같은 시리즈로 인식되도록 cluster_base로 정규화한다.
        cleaned = [organize_cluster_base(t)[0] or t for t in series_titles]
        if len({x.casefold() for x in cleaned}) == 1:
            title = cleaned[0]

    # series_title이 없을 때만 챕터 제목으로 보완 (조아라/포스타입 무관)
    if not series_titles:
        chapter_title_key, _chapter_has_marker = organize_cluster_base(items[0].get('title', ''))
        if chapter_title_key and chapter_title_key != title:
            if len(chapter_title_key) <= len(title) + 2 and not _is_diverse_anthology(items):
                title = chapter_title_key

    if not title:
        return ''

    return f'[{safe_filename(author, fallback="Unknown")}] {safe_filename(title)}'.casefold()
