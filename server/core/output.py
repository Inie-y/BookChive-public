"""출력 파일 빌드·저장·검증 헬퍼.

text_extractor.py에서 이관됨.
core/writer.py의 lazy import를 이 모듈로 교체한다.
"""
from __future__ import annotations

import re
import threading
import time
from collections import Counter
from pathlib import Path

from core import book_text
from core.cluster import cluster_base
from core.normalize import (
    _resolve_same_화_order,
    _SMC_SUFFIX_RE,
    has_explicit_episode_marker,
    is_special_title,
    normalize_series_title,
    parse_episode_components,
    parse_episode_components_with_trailing_fallback,
)
from core.postype_parsing import (
    detect_postype_access_error,
    is_generic_postype_series_name,
    normalize_postype_series_name,
)
from core.settings import BACKUP_DIR, backups_enabled, load_settings
from core.title_policy import normalize_episode_number_display, strip_adult_for_compare
from core.utils import safe_filename

# ── 상수 ───────────────────────────────────────────────────────────────────────

NOISE_KEYWORDS = [
    '포스트 후원하기', '여기서부터는',
    '구매자만', '추천 포스트', '구독자', '댓글',
    '실베추공유스크랩신고', '전체 댓글',
    '마우스 커서를 올리면', '이미지 순서를 ON/OFF 할 수 있습니다',
]

# ── 파일 백업 ─────────────────────────────────────────────────────────────────

def backup_existing_file(path) -> None:
    path = Path(path)
    if not book_text.exists(path) or not backups_enabled():
        return
    ts = time.strftime('%Y%m%d_%H%M%S')
    target = BACKUP_DIR / f'{path.stem}_{ts}{path.suffix}'
    counter = 2
    while target.exists():
        target = BACKUP_DIR / f'{path.stem}_{ts}_{counter}{path.suffix}'
        counter += 1
    book_text.copy_to(path, target)


# ── 파싱 캐시 무효화 ───────────────────────────────────────────────────────────

_parse_cache: dict[str, tuple[float, list]] = {}
_parse_cache_lock = threading.Lock()


def _invalidate_parse_cache(path) -> None:
    with _parse_cache_lock:
        _parse_cache.pop(str(path), None)


# ── 결과 검증 ─────────────────────────────────────────────────────────────────

def verify_result(text: str) -> list[str]:
    return [kw for kw in NOISE_KEYWORDS if kw in text]


# ── 저장 전 품질 검사 ─────────────────────────────────────────────────────────

def is_unknown_metadata_item(item: dict) -> bool:
    title = str(item.get('title') or '').strip()
    return not title or title in ('Untitled', 'untitled', '제목 없음')


def quality_warnings_for_item(item: dict) -> list[str]:
    body = str(item.get('body') or '')
    warnings = []
    if len(body.strip()) <= 100:
        warnings.append('본문이 너무 짧음')
    blocked = detect_postype_access_error(body, body)
    if blocked:
        warnings.append(blocked)
    noisy_lines = [
        '성인용 콘텐츠입니다', '본인 인증 및 성인물 열람 설정',
        '이전 포스트가 없어요', '다음 포스트가 없어요',
        '포스트 후원하기', '추천 포스트',
    ]
    for line in noisy_lines:
        if line in body:
            warnings.append(f'메타/안내 문구 잔류: {line}')
    return warnings


def validate_items_before_save(items: list) -> None:
    settings = load_settings()
    problems = []
    if settings.get('reject_unknown_metadata', True):
        for item in items:
            if is_unknown_metadata_item(item):
                problems.append(
                    f'메타데이터 불명확: 작가={item.get("author") or ""}, 제목={item.get("title") or ""}'
                )
    if settings.get('strict_quality_check', True):
        for item in items:
            for warning in quality_warnings_for_item(item):
                problems.append(f'{item.get("title") or "Untitled"} - {warning}')
    if problems:
        raise RuntimeError('저장 전 품질 검사 실패:\n' + '\n'.join(f'- {p}' for p in problems[:20]))


# ── 파일 분할 ─────────────────────────────────────────────────────────────────

def split_items_by_output_size(items: list, max_chars: int) -> list[list]:
    # 파일 분할 비활성화 — 리더에서 챕터 단위로 나뉘므로 파일 레벨 분할 불필요.
    return [items]


# ── 파일명 생성 ───────────────────────────────────────────────────────────────

def range_label_already_in_title(title_part: str, label: str) -> bool:
    if not label:
        return False
    title_compact = re.sub(r'\s+', '', str(title_part))
    label_compact = re.sub(r'\s+', '', str(label))
    if not label_compact:
        return False
    if label_compact in title_compact:
        return True
    if label_compact.endswith('화') and label_compact[:-1] in title_compact:
        return True
    return False


def title_range_label(items: list) -> str:
    nums: list[tuple[int, str]] = []
    part_nums: list[int] = []
    parts: list[int | None] = []
    part_rank = {'상': 1, '上': 1, '중': 2, '中': 2, '하': 3, '下': 3}
    rank_part = {1: '上', 2: '中', 3: '下'}

    for item in items:
        title = normalize_episode_number_display(strip_adult_for_compare(item.get('title', '')))

        m_part_no = re.search(r'(\d+)\s*부\b', title, flags=re.IGNORECASE)
        if m_part_no:
            part_nums.append(int(m_part_no.group(1)))

        m_leading = re.match(r'^(\d+)(?:\.\d+)?\.\s+\S+', title)
        if m_leading:
            nums.append((int(m_leading.group(1)), '화'))
            continue

        if is_special_title(title):
            continue

        m_range = re.search(
            r'(\d+)\s*~\s*(\d+)\s*(화|편)?(?:\s*(?:完|완결|끝|end))?', title, flags=re.IGNORECASE
        )
        if m_range:
            unit = (m_range.group(3) or '').lower()
            nums.append((int(m_range.group(1)), unit))
            nums.append((int(m_range.group(2)), unit))
        else:
            m_comma = re.search(r'(\d+(?:\s*,\s*\d+)+)\s*(화)?', title, flags=re.IGNORECASE)
            if m_comma:
                unit = (m_comma.group(2) or '').lower()
                nums.extend((int(x), unit) for x in re.findall(r'\d+', m_comma.group(1)))
                continue
            m_done = re.search(r'(\d+)\s*(?:完|완결|끝|end)\s*$', title, flags=re.IGNORECASE)
            if m_done:
                nums.append((int(m_done.group(1)), '화'))
                continue
            m_angle = re.search(r'<(\d+)>', title)
            if m_angle:
                nums.append((int(m_angle.group(1)), '화'))
                continue
            for pat, unit in [
                (r'(\d+)\s*화', '화'), (r'(\d+)\s*편', '편'),
                (r'제?\s*(\d+)\s*장', '장'), (r'ep\.?\s*(\d+)', 'ep'),
                (r'episode\s*(\d+)', 'ep'), (r'\s(\d+)$', ''),
            ]:
                m = re.search(pat, title, flags=re.IGNORECASE)
                if m:
                    nums.append((int(m.group(1)), unit))
                    break

        m_smc = _SMC_SUFFIX_RE.search(title)
        if m_smc:
            parts.append(part_rank.get(m_smc.group(1) or m_smc.group(2)))

    if nums:
        sorted_nums = sorted(set(n for n, _ in nums))
        explicit_units = [u for _, u in nums if u]
        unit = explicit_units[0] if explicit_units else '화'
        if len(sorted_nums) == 1:
            return f'{sorted_nums[0]}{unit}' if unit else str(sorted_nums[0])
        return f'{sorted_nums[0]}~{sorted_nums[-1]}{unit}' if unit else f'{sorted_nums[0]}~{sorted_nums[-1]}'

    if part_nums:
        part_nums = sorted(set(part_nums))
        if len(part_nums) == 1:
            return f'{part_nums[0]}부'
        return f'{part_nums[0]}~{part_nums[-1]}부'

    if parts:
        valid = sorted(set(x for x in parts if x))
        if len(valid) == 1:
            return rank_part[valid[0]]
        return f'{rank_part[valid[0]]}~{rank_part[valid[-1]]}'

    return ''


def _agreeing_series_titles(items: list) -> list:
    """Non-empty normalize_postype_series_name() of every item's
    series_title."""
    return [
        n for item in items
        if (n := normalize_postype_series_name(item.get('series_title', '')))
    ]


def _is_joara_group(items: list) -> bool:
    source_types = {str(item.get('source_type') or '').casefold() for item in items}
    return '조아라' in source_types or any(
        str(item.get('series_id') or '').startswith('joara:') for item in items
    )


def _dominant_cluster_base(series_titles: list) -> str | None:
    """The cluster_base that >= half of `series_titles` share, or None."""
    bases = [cluster_base(t)[0] for t in series_titles]
    most_common_base, count = Counter(bases).most_common(1)[0]
    if count >= len(series_titles) * 0.5 and most_common_base:
        return most_common_base
    return None


def _series_title_from_agreeing_metadata(items: list) -> str | None:
    """The two series_title-based title strategies for base_output_filename:
    (A) one agreed, non-generic series_title across all items (or a joara
    single item), else (B) the most-common cluster_base across disagreeing
    series_titles when it covers >= half of them. None if neither applies.
    """
    series_titles = _agreeing_series_titles(items)
    if not series_titles:
        return None
    if (
        (len(items) > 1 or _is_joara_group(items))
        and len({x.casefold() for x in series_titles}) == 1
        and not is_generic_postype_series_name(series_titles[0])
    ):
        return series_titles[0]
    if len(items) > 1:
        return _dominant_cluster_base(series_titles)
    return None


def _common_leading_words(chapter_titles: list) -> str:
    """Longest run of identical leading space-separated words shared by every
    chapter title. "고슴도치 관찰일기 01 Magic" + "고슴도치 관찰일기 02 나 요즘"
    -> "고슴도치 관찰일기". "" when the first words already differ.
    """
    word_lists = [t.split() for t in chapter_titles]
    common = list(word_lists[0])
    for wl in word_lists[1:]:
        new_common = []
        for a, b in zip(common, wl):
            if a == b:
                new_common.append(a)
            else:
                break
        common = new_common
        if not common:
            break
    return ' '.join(common).strip()


def _tighten_title_by_chapter_prefix(title: str, items: list) -> str:
    """Strategy C: replace `title` with the common leading words shared by
    every chapter title, but only for a multi-chapter group and only when
    that prefix is a meaningfully tighter (2 < len < current) name.
    """
    if len(items) <= 1:
        return title
    chapter_titles = [
        strip_adult_for_compare(it.get('title', ''))
        for it in items if it.get('title')
    ]
    if len(chapter_titles) < 2:
        return title
    derived = _common_leading_words(chapter_titles)
    if derived and len(derived) > 2 and len(derived) < len(title):
        return derived
    return title


def base_output_filename(items: list, fallback_author: str = 'Unknown') -> tuple[str, str]:
    first = sort_items_for_output(items)[0]
    title = strip_adult_for_compare(first.get('title', 'untitled'))
    title = _series_title_from_agreeing_metadata(items) or title
    title = _tighten_title_by_chapter_prefix(title, items)

    normalized = normalize_series_title(title)
    title_part = safe_filename(normalized or title)
    author_part = safe_filename(first.get('author') or fallback_author or 'Unknown', fallback='Unknown')
    return author_part, title_part


def output_filename_with_range(items: list, fallback_author: str = 'Unknown') -> str:
    author_part, title_part = base_output_filename(items, fallback_author)
    label = title_range_label(items)
    if label and not range_label_already_in_title(title_part, label):
        return f'[{author_part}] {title_part} {label}.txt'
    return f'[{author_part}] {title_part}.txt'


def add_output_part_suffix(path: Path, part_index: int) -> Path:
    return path.with_name(f'{path.stem} part {part_index}{path.suffix}')


def output_paths_for_groups(groups: list, fallback_author: str, existing_path=None) -> list[Path]:
    from core.settings import RAW_DIR
    base_dir = existing_path.parent if existing_path else RAW_DIR
    paths = [base_dir / output_filename_with_range(group, fallback_author) for group in groups]
    seen: dict[str, bool] = {}
    result = []
    for idx, path in enumerate(paths, 1):
        key = path.name.casefold()
        if key in seen:
            path = add_output_part_suffix(path, idx)
        seen[path.name.casefold()] = True
        result.append(path)
    return result


# ── 정렬 ──────────────────────────────────────────────────────────────────────

def sort_items_for_output(items: list) -> list:
    normal = [x for x in items if not is_special_title(x.get('title', '')) and not x.get('_subtitle_source')]
    special = [x for x in items if is_special_title(x.get('title', '')) or x.get('_subtitle_source')]

    if len(normal) >= 6:
        base_counts = Counter(cluster_base(x.get('title', ''))[0] for x in normal)
        threshold = max(1, len(normal) * 0.30)
        minority = [x for x in normal if base_counts[cluster_base(x.get('title', ''))[0]] <= threshold]
        if minority:
            normal = [x for x in normal if x not in minority]
            special = minority + special

    def _ep_key(x):
        return (parse_episode_components_with_trailing_fallback(x.get('title', '')), x.get('order', 0))

    def _has_sortable_episode(x):
        if has_explicit_episode_marker(x.get('title', '')):
            return True
        if parse_episode_components(x.get('title', ''))[2] != 999999:
            return True
        clean = strip_adult_for_compare(normalize_episode_number_display(x.get('title', '')))
        return bool(re.search(r'\d+(?:\.\d+)?\s*(?:<[^>]+>)?\s*$', clean))

    normal_numbered = [x for x in normal if _has_sortable_episode(x)]
    normal_unnumbered = [x for x in normal if not _has_sortable_episode(x)]

    if normal_unnumbered and len(normal_numbered) < len(normal_unnumbered):
        normal_sorted = sorted(normal, key=lambda x: x.get('order', 0))
    elif normal_unnumbered:
        normal_sorted = (
            sorted(normal_numbered, key=_ep_key)
            + sorted(normal_unnumbered, key=lambda x: x.get('order', 0))
        )
    else:
        normal_sorted = sorted(normal, key=_ep_key)

    special_sorted = sorted(special, key=_ep_key)
    return _resolve_same_화_order(normal_sorted) + special_sorted


# ── 소스/플랫폼 메타 ──────────────────────────────────────────────────────────

def source_platform_from_item(item: dict) -> str:
    from core.platform_sniff import platform_of
    return platform_of(item.get('source_type'), item.get('url'), item.get('source_url'))



# 하위 호환 별칭
make_output_filename = output_filename_with_range


# ── text_extractor.py에서 이관 ────────────────────────────────────────────────


