"""Site-specific raw/ text normalization, split out of organize.py.

Handles per-site noise removal and format conversion that runs on raw/ files:
series-nav block stripping, Postype footer cleanup,
CP949->UTF-8 re-encoding, and Joara title normalization. DC Inside YAML-less
import lives in organize_helpers/dc_raw_import.py (split out 2026-08-20 --
same reasoning as the crawl.py/crawl_helpers split: this file was a growing
size-gate offender bundling unrelated per-site concerns). Pure text
transforms plus their own file I/O -- no CLI dispatch here (that stays in
organize.py, same split as crawl.py/crawl_helpers).
"""
from pathlib import Path
import re as _re

from core.merge import parse_existing_output
from core.output import backup_existing_file
from core.output_render import build_output_text
from core.postype_parsing import strip_postype_footer
from core.settings import RAW_DIR
from core.utils import safe_filename


_SERIES_NAV_RE = _re.compile(
    r'\[시리즈\][^\n]*\n(?:[a-zA-Z0-9][^\n]*\.[^\n]*\n)?',
    _re.MULTILINE,
)


def run_fix_series_nav():
    """본문 안에 삽입된 [시리즈] 네비게이션 블록을 제거한다.

    스크래핑 시 각 챕터 앞에 '[시리즈] 제목\n· 제목 N화\n...' 형식으로
    사이트 UI가 포함된 경우를 정리한다.
    """
    out = Path(RAW_DIR)
    changed = skipped = 0

    for p in sorted(out.glob('*.txt')):
        try:
            text = p.read_text(encoding='utf-8', errors='surrogateescape')
        except Exception as e:
            print(f'  읽기 실패 ({p.name}): {e}')
            continue

        if '[시리즈]' not in text:
            skipped += 1
            continue

        new_text = _SERIES_NAV_RE.sub('', text)
        # 연속 빈줄 정리
        new_text = _re.sub(r'\n{4,}', '\n\n\n', new_text)

        if new_text == text:
            skipped += 1
            continue

        removed = text.count('[시리즈]')
        backup_existing_file(p)
        p.write_text(new_text, encoding='utf-8', errors='surrogateescape')
        changed += 1
        print(f'  {p.name}  ({removed}개 블록 제거)')

    print(f'\n  {changed}개 파일 수정 / {skipped}개 해당 없음')


_POSTYPE_FOOTER_QUICK_RE = _re.compile(
    r'후원하기|Wanna\s+support|Image\s+\d+장|구매자\s+전용|님의 창작활동|© \d{4}|댓글 남기기',
    _re.IGNORECASE,
)


def run_fix_postype_footer():
    """output 파일 본문에서 포스타입 후원/창작활동 응원 푸터 노이즈를 제거한다.

    각 챕터 body에 strip_postype_footer를 적용한다.
    추출 당시 제거되지 않은 구형 파일을 정리하기 위한 사후 처리 명령.
    """
    out = Path(RAW_DIR)
    changed = skipped = 0
    for p in sorted(out.glob('*.txt')):
        # 파일 수준 빠른 skip: footer 키워드가 하나도 없으면 parse 자체를 안 한다.
        try:
            raw_text = p.read_text(encoding='utf-8', errors='ignore')
        except Exception:
            skipped += 1
            continue
        if not _POSTYPE_FOOTER_QUICK_RE.search(raw_text):
            skipped += 1
            continue
        try:
            items = parse_existing_output(p)
        except Exception:
            skipped += 1
            continue
        if not items:
            skipped += 1
            continue
        modified = False
        for item in items:
            body = item.get('body') or ''
            # 챕터 수준 빠른 skip: 이 챕터에 키워드가 없으면 regex 건너뜀.
            if not _POSTYPE_FOOTER_QUICK_RE.search(body):
                continue
            cleaned = strip_postype_footer(body)
            if cleaned != body:
                item['body'] = cleaned
                modified = True
        if not modified:
            skipped += 1
            continue
        result, _ = build_output_text(items, output_path=p)
        backup_existing_file(p)
        p.write_text(result, encoding='utf-8')
        changed += 1
        print(f'  {p.name}')
    print(f'\n  {changed}개 파일 수정 / {skipped}개 해당 없음')


def run_fix_encoding():
    """CP949/EUC-KR로 저장된 파일을 UTF-8로 변환한다.

    output/ 디렉토리의 .txt 파일 중 CP949로 디코딩 가능하고 한글이 포함된 파일을
    UTF-8로 재저장한다. 이미 올바른 UTF-8 파일은 건너뛴다.
    """
    out = Path(RAW_DIR)
    changed = skipped = already_utf8 = 0

    for p in sorted(out.glob('*.txt')):
        raw = p.read_bytes()

        # 이미 UTF-8이면 스킵
        try:
            raw.decode('utf-8')
            already_utf8 += 1
            continue
        except UnicodeDecodeError:
            pass

        # CP949로 디코딩 시도
        try:
            text = raw.decode('cp949')
        except UnicodeDecodeError:
            print(f'  건너뜀 (CP949도 실패): {p.name}')
            skipped += 1
            continue

        # 한글 포함 여부 확인 (오탐 방지)
        hangul_count = sum(1 for ch in text if '가' <= ch <= '힣')
        if hangul_count < 10:
            print(f'  건너뜀 (한글 부족): {p.name}')
            skipped += 1
            continue

        backup_existing_file(p)
        p.write_text(text, encoding='utf-8')
        changed += 1
        print(f'  변환 완료: {p.name}')

    print(f'\n  {changed}개 파일 변환 / {already_utf8}개 이미 UTF-8 / {skipped}개 건너뜀')


_JOARA_TOC_ENTRY = _re.compile(r'^(\d+)\.\s+(.+)$')
_JOARA_EP_SPLIT  = _re.compile(r'^(.+)\s+(\d+)\.\s+(.+)$')
_JOARA_DOUBLE_EP = _re.compile(r'^\d+\.\s+\d+(?:\.\d+)?\.\s+.+$')
# "N. 시리즈명 97화 제목" 또는 "N. 시리즈명 97화 - 제목" 형식


def _detect_joara_series_prefix(toc_lines: list[str]) -> str | None:
    """조아라 TOC 줄에서 반복되는 시리즈명 접두사를 감지."""
    contents = []
    for line in toc_lines[:8]:
        m = _JOARA_TOC_ENTRY.match(line.strip())
        if m:
            contents.append(m.group(2))
    if len(contents) < 2:
        return None
    prefixes = set()
    for content in contents:
        m = _JOARA_EP_SPLIT.match(content)
        if m:
            prefixes.add(m.group(1))
    if len(prefixes) == 1:
        return prefixes.pop()
    return None


def _guess_joara_series_prefix_from_file(path: Path, text: str) -> str | None:
    stem = _re.sub(r'^\[[^\]]+\]\s*', '', path.stem).strip()
    stem_series = _re.sub(r'\s+\d+(?:\.\d+)?\.\s+.+$', '', stem).strip()
    stem_series = _re.sub(r'\s+\d+(?:\.\d+)?화$', '', stem_series).strip()
    if stem_series and stem_series != stem:
        return stem_series

    title_m = _re.search(r'(?m)^title: "([^"]*)"', text)
    title = title_m.group(1).strip() if title_m else ''
    if title and not _re.match(r'^\d+(?:\.\d+)?\.\s+', title):
        return title

    return stem or None


def _scan_joara_prefix_files() -> list[tuple]:
    """조아라 제목/회차 번호 문제가 있는 파일 목록 반환: [(Path, series_prefix), ...]"""
    out = Path(RAW_DIR)
    if not out.exists():
        return []
    results = []
    for p in sorted(out.glob('*.txt')):
        try:
            text = p.read_text(encoding='utf-8', errors='ignore')
        except Exception:
            continue
        toc_m = _re.search(r'\[(?:contents|목차)\]\n((?:\d+\..+\n?)+)', text)
        if not toc_m:
            continue
        toc_lines = [l.strip() for l in toc_m.group(1).strip().splitlines() if l.strip()]
        if len(toc_lines) < 2:
            continue
        prefix = _detect_joara_series_prefix(toc_lines)
        has_double_episode = any(_JOARA_DOUBLE_EP.match(line) for line in toc_lines)
        guessed_prefix = _guess_joara_series_prefix_from_file(p, text)
        # "N. 시리즈명 97화 제목" 형식 감지 — 전체 TOC 줄 검사 (첫 8줄 밖에도 있을 수 있음)
        has_hwa_episode = False
        if guessed_prefix:
            _pesc = _re.escape(guessed_prefix)
            _hwa_pat = _re.compile(r'^\d+\.\s+' + _pesc + r'\s+\d+(?:\.\d+)?화')
            has_hwa_episode = any(_hwa_pat.match(line) for line in toc_lines)
        if not _re.search(r'(?m)^(?:Source|출처): 조아라', text):
            if not (prefix or has_double_episode or has_hwa_episode):
                continue
            if prefix and guessed_prefix and prefix != guessed_prefix:
                continue
        if not prefix and (has_double_episode or has_hwa_episode):
            prefix = guessed_prefix
        if prefix and (has_double_episode or has_hwa_episode or _detect_joara_series_prefix(toc_lines)):
            results.append((p, prefix))
    return results


def _author_from_output_text_or_name(text: str, path: Path) -> str:
    m = _re.search(r'(?m)^author: "([^"]*)"', text)
    if m:
        return m.group(1).strip() or 'Unknown'
    m = _re.search(r'(?m)^(?:Author|작가):\s*(.+)$', text)
    if m:
        return m.group(1).strip() or 'Unknown'
    m = _re.match(r'^\[([^\]]+)\]', path.stem)
    return (m.group(1).strip() if m else 'Unknown') or 'Unknown'


def _joara_episode_label_from_text(text: str) -> str:
    nums = []
    for raw in _re.findall(r'(?m)^(\d+(?:\.\d+)?)\.\s+\S+', text):
        try:
            nums.append(float(raw) if '.' in raw else int(raw))
        except ValueError:
            pass
    nums = sorted(set(nums))
    if not nums:
        return ''

    def fmt(value):
        if isinstance(value, float) and not value.is_integer():
            return str(value).rstrip('0').rstrip('.')
        return str(int(value))

    if len(nums) == 1:
        return f'{fmt(nums[0])}화'
    return f'{fmt(nums[0])}~{fmt(nums[-1])}화'


def _rewrite_joara_series_title(text: str, series_prefix: str) -> str:
    text = _re.sub(r'(?m)^title: "([^"]*)"', f'title: "{series_prefix}"', text, count=1)
    text = _re.sub(r'(?m)^(Title|제목):\s*.+$', lambda m: f'{m.group(1)}: {series_prefix}', text, count=1)
    text = _re.sub(r'(?m)^(Source|출처):[ \t]*.+$', lambda m: f'{m.group(1)}: 조아라', text, count=1)
    return text


def _target_joara_path(path: Path, text: str, series_prefix: str) -> Path:
    author = safe_filename(_author_from_output_text_or_name(text, path), fallback='Unknown')
    title = safe_filename(series_prefix, fallback='untitled')
    label = _joara_episode_label_from_text(text)
    stem = f'[{author}] {title}' + (f' {label}' if label else '')
    return path.with_name(stem + path.suffix)


def _fix_joara_prefix_file(path: Path, series_prefix: str) -> bool:
    """단일 조아라 파일에서 챕터 제목의 시리즈명 접두사 + 중복 화수 번호를 제거."""
    try:
        text = path.read_text(encoding='utf-8', errors='surrogateescape')
    except Exception as e:
        print(f'    읽기 실패: {e}')
        return False

    prefix_esc = _re.escape(series_prefix)
    # "N. 시리즈명 100. 소제목" → "100. 소제목"
    nested_prefixed_pattern = _re.compile(
        r'(?m)^(\d+\.\s+)(\d+\.\s+)' + prefix_esc + r'\s+(\d+\.\s*)'
    )
    new_text = nested_prefixed_pattern.sub(lambda m: m.group(3), text)
    prefixed_pattern = _re.compile(
        r'(?m)^(\d+\.\s+)' + prefix_esc + r'\s+(\d+\.\s*)'
    )
    new_text = prefixed_pattern.sub(lambda m: m.group(2), new_text)
    # "N. 시리즈명 97화 - 소제목" 또는 "N. 시리즈명 97화 소제목" → "97. 소제목"
    hwa_prefixed_pattern = _re.compile(
        r'(?m)^\d+\.\s+' + prefix_esc + r'\s+(\d+(?:\.\d+)?)화\s*(?:-\s*)?(\S.*)'
    )
    new_text = hwa_prefixed_pattern.sub(lambda m: f'{m.group(1)}. {m.group(2)}', new_text)
    # "N. 100. 소제목" → "100. 소제목"
    numbered_pattern = _re.compile(r'(?m)^(\d+\.\s+)(\d+\.\s+)')
    new_text = numbered_pattern.sub(lambda m: m.group(2), new_text)
    new_text = _rewrite_joara_series_title(new_text, series_prefix)

    target = _target_joara_path(path, new_text, series_prefix)
    needs_rename = target != path
    if new_text == text and not needs_rename:
        return False

    backup_existing_file(path)
    path.write_text(new_text, encoding='utf-8', errors='surrogateescape')
    if needs_rename:
        if target.exists():
            print(f'    파일명 충돌, 내용만 수정: {target.name}')
        else:
            path.rename(target)
            print(f'    파일명 변경: {path.name} → {target.name}')
    return True


def run_normalize_joara_titles(auto: bool = False):
    """조아라 파일 챕터 제목에서 반복 시리즈명 접두사를 제거."""
    candidates = _scan_joara_prefix_files()
    if not candidates:
        print('  수정 대상 조아라 파일이 없습니다.')
        return

    by_prefix: dict[str, list[Path]] = {}
    for p, prefix in candidates:
        by_prefix.setdefault(prefix, []).append(p)

    print(f'  감지된 시리즈: {len(by_prefix)}개, 파일 총 {len(candidates)}개\n')
    total_changed = 0

    for prefix, paths in sorted(by_prefix.items()):
        print(f'  시리즈 접두사: "{prefix}"  ({len(paths)}개 파일)')
        for p in paths[:3]:
            print(f'    예시: {p.name}')
        if not auto:
            try:
                ans = input('  이 시리즈 접두사를 제거할까요? [y/N]: ').strip().lower()
            except (KeyboardInterrupt, EOFError):
                print('\n  중단됨')
                return
            if ans not in ('y', 'yes', 'ㅇ', '예'):
                print('  → 건너뜀\n')
                continue

        changed = 0
        for p in paths:
            try:
                ok = _fix_joara_prefix_file(p, prefix)
                if ok:
                    changed += 1
                    print(f'    수정: {p.name}')
            except Exception as e:
                print(f'    오류 ({p.name}): {e}')

        print(f'  → {changed}개 파일 수정 완료\n')
        total_changed += changed

    print(f'  전체 {total_changed}개 파일 수정.')
