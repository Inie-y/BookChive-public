"""Output inventory reporting and header-driven filename rename.

Split out of organize_helpers/structure.py (structure.py grew past the
size gate -- see devlogs/TODO.md structure.py split-plan entry,
2026-08-16). Builds the output/ inventory report and detects/applies
filename renames driven by YAML-header title changes.
"""
import re
import re as _re

from core.archive_format import split_on_divider
from core.file_inventory import text_files
from core.logs import write_missing_log, write_warning_coordinate_log
from core.merge import normalized_match_text, parse_existing_output
from core.normalize import get_part_marker, normalize_series_title
from core.output import backup_existing_file, make_output_filename, verify_result
from core.output_render import build_output_text
from core.settings import LOG_DIR, RAW_DIR
from core.text_parse import (
    LEGACY_UNKNOWN_AUTHOR_KO, _author_from_filename, _title_from_filename, metadata_from_text_header,
)
from core.title_policy import strip_adult_for_compare
from core.utils import read_text_safely, strip_yaml_quotes

from organize_helpers.output_merge import collect_existing_output_series_groups
from organize_helpers.structure import (
    _DASH_STEM_RE, _SMC_SUFFIX_TITLE_RE, organize_has_explicit_episode_marker, organize_normal_episode_no,
)


def output_inventory_item_key(item):
    def format_episode_key(value):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return str(value)
        if number.is_integer():
            return f'{int(number):06d}'
        return f'{int(number):06d}.{str(number).split(".", 1)[1].rstrip("0")}'

    title = item.get('title') or 'Untitled'
    clean = strip_adult_for_compare(title)
    m_range = re.search(r'(\d+)\s*~\s*(\d+)\s*화', clean, flags=re.IGNORECASE)
    if m_range:
        start = int(m_range.group(1))
        end = int(m_range.group(2))
        return f'episode-range:{start:06d}-{end:06d}', f'묶음 {start}~{end}화'
    m_comma_range = re.search(r'(\d+(?:\s*,\s*\d+)+)\s*화?', clean, flags=re.IGNORECASE)
    if m_comma_range:
        nums = [int(x) for x in re.findall(r'\d+', m_comma_range.group(1))]
        if nums:
            return f'episode-range:{min(nums):06d}-{max(nums):06d}', f'묶음 {min(nums)}~{max(nums)}화'
    if organize_has_explicit_episode_marker(title):
        episode_no = organize_normal_episode_no(title)
        if episode_no is None:
            return 'title:' + clean.casefold(), f'번호 없음 | {title}'
        label_no = int(episode_no) if isinstance(episode_no, float) and episode_no.is_integer() else episode_no
        return format_episode_key(episode_no), f'{label_no}화'
    part = get_part_marker(title)
    if part:
        return f'part:{part}', part
    return 'title:' + clean.casefold(), f'번호 없음 | {title}'


def build_output_inventory_report(include_all=False):
    groups = collect_existing_output_series_groups()
    if not groups:
        return '인벤토리를 만들 수 있는 output 파일이 없습니다.'

    lines = [
        '# output 회차 인벤토리',
        '',
        '같은 회차가 여러 파일에 들어 있으면 [중복]으로 표시합니다.',
        '실제 정리 실행 전 원본 파일은 backup 폴더에 복사됩니다.',
        '',
    ]

    series_count = 0
    duplicate_series_count = 0
    duplicate_item_count = 0

    for key, entries in sorted(groups.items(), key=lambda x: x[0]):
        file_count = len(entries)
        episode_map = {}
        total_items = 0

        for entry in entries:
            path = entry['path']
            for item in entry['items']:
                total_items += 1
                inv_key, label = output_inventory_item_key(item)
                bucket = episode_map.setdefault(inv_key, {
                    'label': label,
                    'title': item.get('title') or label,
                    'files': [],
                })
                if path.name not in bucket['files']:
                    bucket['files'].append(path.name)

        duplicate_rows = [row for row in episode_map.values() if len(row['files']) > 1]
        if not include_all and not duplicate_rows and file_count <= 1:
            continue

        series_count += 1
        if duplicate_rows:
            duplicate_series_count += 1
            duplicate_item_count += len(duplicate_rows)

        display_key = key.replace('\0', ' / ')
        lines.append(f'## {display_key}')
        lines.append(f'- 파일: {file_count}개')
        lines.append(f'- 회차 후보: {total_items}개')
        lines.append(f'- 고유 회차: {len(episode_map)}개')
        lines.append(f'- 중복 회차: {len(duplicate_rows)}개')
        lines.append('')

        lines.append('[파일 목록]')
        for entry in entries:
            lines.append(f'- {entry["path"].name} ({len(entry["items"])}개)')
        lines.append('')

        if duplicate_rows:
            lines.append('[중복 회차]')
            duplicate_rows.sort(key=lambda row: output_inventory_item_key({'title': row['title']})[0])
            for row in duplicate_rows[:300]:
                files = ' / '.join(row['files'])
                lines.append(f'- {row["label"]} | {row["title"]} -> {files}')
            if len(duplicate_rows) > 300:
                lines.append(f'- ... 외 {len(duplicate_rows) - 300}개')
            lines.append('')
        elif include_all:
            lines.append('[중복 회차 없음]')
            lines.append('')

    if series_count == 0:
        return '중복으로 보이는 output 회차가 없습니다.'

    lines.insert(4, f'요약: 대상 시리즈 {series_count}개, 중복 있는 시리즈 {duplicate_series_count}개, 중복 회차 {duplicate_item_count}개')
    return '\n'.join(lines).strip()


def write_output_inventory_report(include_all=False):
    report = build_output_inventory_report(include_all=include_all)
    path = LOG_DIR / 'output_inventory.txt'
    path.write_text(report + '\n', encoding='utf-8')
    return path, report


_UNKNOWN_AUTHOR_VALUES = {'Unknown', 'unknown', LEGACY_UNKNOWN_AUTHOR_KO}
_UNKNOWN_TITLE_VALUES = {'Untitled', 'untitled'}
_STEM_RANGE_RE = _re.compile(r'\d+\s*~\s*\d+\s*(?:화|편)?')


def _header_title_extends_or_replaces_known_author(header_author: str, header_title: str, file_author: str, path) -> bool:
    """Rename heuristic: file author is known and matches the header
    author, but the header title genuinely differs from the filename's own
    title -- the header title should win, UNLESS the header title is just
    the file title plus a real spinoff/volume-suffix extension.

    예: file="1000%", header="1000% - 99.99% 외전" → file이 이미 시리즈 기준명
    → rename 불필요."""
    if not (header_author and header_title):
        return False
    file_title = _title_from_filename(path)
    _nmatch = normalized_match_text
    _fn = _nmatch(file_title)
    _hn = _nmatch(normalize_series_title(header_title))
    # "1000%" vs "1000% - 99.99% 외전" 처럼 헤더가 파일명을 확장(spinoff)하는 경우 제외.
    # 단, 확장 부분이 1글자뿐이면 normalization artifact (한자 권호 제거 후 잘린 음절)이므로
    # 제외 대상으로 보지 않는다. 예: file="쉼표 있는 세 上" → _fn="쉼표있는세",
    # header="쉼표 있는 세상" → _hn="쉼표있는세상", extension="상" (1글자) → NOT header_extends_file
    _extension_len = len(_hn) - len(_fn) if _fn and _hn.startswith(_fn) else 0
    _file_has_volume_marker = bool(_SMC_SUFFIX_TITLE_RE.match(file_title.strip()))
    header_extends_file = (
        bool(_fn)
        and _hn.startswith(_fn)
        and _extension_len >= 2
        and not _file_has_volume_marker
    )
    # 파일명에 上/下 등 권호 마커만 붙어 있어 normalized 하면 헤더 제목과 같아지는 경우
    # 예: 파일명 "애상 上", 헤더 title "애상" → _fn == _hn == "애상" → rename 불필요
    titles_normalize_equal = bool(_fn) and bool(_hn) and _fn == _hn
    return (
        header_author.casefold() == file_author.casefold()
        and header_title.casefold() != file_title.casefold()
        and header_title not in _UNKNOWN_TITLE_VALUES
        and not header_extends_file
        and not titles_normalize_equal
    )


def _header_names_different_known_author(header_author: str, header_title: str, file_author: str) -> bool:
    """Rename heuristic: filename has a real (non-Unknown) author, but the
    header names a different real author entirely -- header wins.

    예: [계간희총] 오사카 로마네스크.txt + author: "체크" → [체크] 오사카 로마네스크.txt"""
    return bool(
        header_author and header_title
        and header_author not in _UNKNOWN_AUTHOR_VALUES
        and header_author.casefold() != file_author.casefold()
        and header_title not in _UNKNOWN_TITLE_VALUES
    )


def _chapter_range_marker_mismatches_actual_count(path, file_author: str) -> bool:
    """Rename heuristic: filename claims a chapter range (N~M화) but the
    actually-parsed chapters don't match that range.

    예: [가명하나] 수평선 1~3화.txt에 챕터가 2개 → [가명하나] 수평선 1~2화.txt로 rename"""
    if not _STEM_RANGE_RE.search(path.stem):
        return False
    quick_items = parse_existing_output(path)
    if not quick_items:
        return False
    quick_author = quick_items[0].get('author') or file_author or 'Unknown'
    return make_output_filename(quick_items, quick_author) != path.name


def _dash_stem_author(path) -> str:
    """Rename heuristic: filename is a plain "Author - Title" dash stem
    with both halves non-empty. Returns the extracted author, or '' if the
    stem doesn't match or either half is empty."""
    dash_m = _DASH_STEM_RE.match(path.stem)
    if not dash_m:
        return ''
    dash_author = dash_m.group(1).strip()
    dash_title_from_stem = dash_m.group(2).strip()
    return dash_author if (dash_author and dash_title_from_stem) else ''


def _resolve_fallback_author(items: list, dash_author: str, default_fallback_author: str) -> str:
    """If Heuristic E (_dash_stem_author) extracted an author and the
    parsed items are still missing a real one, backfill dash_author onto
    every item missing an author (mutates `items` in place) and return it
    as the fallback; otherwise return the filename-derived default
    unchanged."""
    if dash_author and (not items[0].get('author') or items[0].get('author') in ('Unknown', 'unknown')):
        for it in items:
            if not it.get('author') or it.get('author') in ('Unknown', 'unknown'):
                it['author'] = dash_author
        return dash_author
    return default_fallback_author


def collect_output_header_rename_candidates(max_candidates: int = 0):
    candidates = []
    for path in text_files(RAW_DIR):
        text = read_text_safely(path)
        if not text:
            continue
        header_meta = metadata_from_text_header(split_on_divider(text, maxsplit=1)[0])
        header_author = strip_yaml_quotes(str(header_meta.get('author') or '')).strip().strip('"\'').strip()
        header_title = strip_yaml_quotes(str(header_meta.get('title') or '')).strip().strip('"\'').strip()
        file_author = strip_yaml_quotes(str(_author_from_filename(path) or '')).strip().strip('"\'').strip()
        file_author_is_unknown = not file_author or file_author in _UNKNOWN_AUTHOR_VALUES

        has_confident_header = (
            file_author_is_unknown
            and header_author and header_title
            and header_author not in _UNKNOWN_AUTHOR_VALUES
            and header_title not in _UNKNOWN_TITLE_VALUES
        )
        if not has_confident_header and not file_author_is_unknown:
            has_confident_header = _header_title_extends_or_replaces_known_author(header_author, header_title, file_author, path)
        if not has_confident_header and not file_author_is_unknown:
            has_confident_header = _header_names_different_known_author(header_author, header_title, file_author)
        if not has_confident_header and not file_author_is_unknown:
            has_confident_header = _chapter_range_marker_mismatches_actual_count(path, file_author)

        dash_author = ''
        if file_author_is_unknown and not has_confident_header and not header_meta.get('rename_file'):
            dash_author = _dash_stem_author(path)
            has_confident_header = has_confident_header or bool(dash_author)

        if not has_confident_header and not header_meta.get('rename_file'):
            continue
        items = parse_existing_output(path)
        if not items:
            continue

        fallback_author = _resolve_fallback_author(items, dash_author, _author_from_filename(path) or 'Unknown')
        author = items[0].get('author') or fallback_author
        expected = RAW_DIR / make_output_filename(items, author)
        if expected.name == path.name:
            continue
        candidates.append({
            'path': path,
            'target': expected,
            'items': items,
        })
        if max_candidates and len(candidates) >= max_candidates:
            break
    return candidates


def rename_outputs_from_headers(dry_run=False, include_paths=None, max_candidates: int = 0):
    summaries = []
    for candidate in collect_output_header_rename_candidates(max_candidates=max_candidates):
        path = candidate['path']
        if include_paths is not None:
            wanted = {str(p) for p in include_paths}
            if str(path) not in wanted and path.name not in wanted:
                continue
        target = candidate['target']
        items = candidate['items']

        final_target = target
        if final_target.exists() and final_target.resolve() != path.resolve():
            stem = final_target.stem
            suffix = final_target.suffix
            idx = 2
            while final_target.exists() and final_target.resolve() != path.resolve():
                final_target = final_target.with_name(f'{stem} ({idx}){suffix}')
                idx += 1

        summaries.append({
            'status': 'would_rename' if dry_run else 'renamed',
            'path': path,
            'target': final_target,
            'count': len(items),
        })

        if dry_run:
            continue

        backup_existing_file(path)
        if final_target.exists() and final_target.resolve() == path.resolve():
            result, missing_warnings = build_output_text(items, output_path=path)
            path.write_text(result, encoding='utf-8')
            write_missing_log(path, missing_warnings)
            write_warning_coordinate_log(path, result, verify_result(result) + missing_warnings)
            continue

        result, missing_warnings = build_output_text(items, output_path=final_target)
        final_target.write_text(result, encoding='utf-8')
        write_missing_log(final_target, missing_warnings)
        write_warning_coordinate_log(final_target, result, verify_result(result) + missing_warnings)
        try:
            path.unlink()
        except Exception:
            pass

    return summaries


def format_header_rename_summary(summaries):
    if not summaries:
        return (
            '헤더 기준으로 바꿀 output 파일명이 없습니다.\n\n'
            '파일 안 상단 헤더의 작가/제목이 확실하면 기본 정리 때 파일명도 같이 맞춥니다.'
        )
    lines = []
    for idx, summary in enumerate(summaries, 1):
        label = '예상 변경' if summary['status'] == 'would_rename' else '변경 완료'
        lines.append(
            f'{idx}. {label}: {summary["path"].name} -> {summary["target"].name} '
            f'({summary["count"]}개)'
        )
    return '\n'.join(lines)


