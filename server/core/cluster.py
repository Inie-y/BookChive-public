"""
core/cluster.py — 제목 기반 시리즈 root(cluster_base), 챕터 중복 제거, 출력 제목 선택

text_extractor.py 에서 이관.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from core.title_policy import normalize_episode_number_display, strip_adult_for_compare
from core.normalize import (
    normalize_series_title,
    _SPINOFF_SPLIT_RE,
    _CROSSOVER_SPINOFF_RE,
    _VOLUME_SUFFIX_RE,
    _NUMBERED_PART_SUFFIX_RE,
    _SEMICOLON_VARIANT_SUFFIX_RE,
    _FRAGMENT_SUFFIX_RE,
    _SCHOOL_YEAR_SUFFIX_RE,
    _strip_arc_and_chapter_noise,
    parse_episode_components,
)

# ── 상수 ───────────────────────────────────────────────────────────────────────

_META_NOISE_LINE_RE = re.compile(
    r'^\s*(?:후보태그|candidate[_ ]tags?|link|태그|tags?|출처|source|작가|author)\s*[:：]',
    re.IGNORECASE,
)


# ── cluster_base ───────────────────────────────────────────────────────────────

def cluster_base(title: str) -> tuple[str, bool]:
    """
    (base_title, has_volume_marker) 반환.
    postype 의존성이 없는 순수 제목 기반 군집화.
    """
    clean = strip_adult_for_compare(title)

    # Shared with scripts.consolidate_series's consolidate-suggestion path
    # (core.normalize._strip_arc_and_chapter_noise) so both suggestion
    # systems agree on whether a dash-separated arc/chapter suffix
    # ("창가자리 - 자각 (1) - 10 - 소설") belongs to the same series root --
    # see devlogs/TODO.md, "Two independent title-normalization pipelines".
    arc_stripped = _strip_arc_and_chapter_noise(clean)
    has_arc_marker = arc_stripped != clean
    clean = arc_stripped or clean

    def clean_base(value: str) -> str:
        value = str(value or '').rstrip(',').rstrip()
        return (normalize_series_title(value) or value).strip(' -_')

    m = _CROSSOVER_SPINOFF_RE.match(clean)
    if m:
        return clean_base(m.group(1)), True

    m = _SPINOFF_SPLIT_RE.match(clean)
    if m:
        return clean_base(m.group(1)), True

    m = _VOLUME_SUFFIX_RE.match(clean)
    if m:
        return clean_base(m.group(1)), True

    m = _NUMBERED_PART_SUFFIX_RE.match(clean)
    if m:
        return clean_base(m.group(1)), True

    m = _SEMICOLON_VARIANT_SUFFIX_RE.match(clean)
    if m:
        return clean_base(m.group(1)), True

    m = _FRAGMENT_SUFFIX_RE.match(clean)
    if m:
        return clean_base(m.group(1)), True

    m = _SCHOOL_YEAR_SUFFIX_RE.match(clean)
    if m:
        return clean_base(m.group(1)), True

    return normalize_series_title(clean) or clean, has_arc_marker


# ── 중복 제거 ──────────────────────────────────────────────────────────────────

def _body_for_dedup(body: str) -> str:
    """날짜·조회수·메타 줄 제거한 본문 (키 비교용).

    The two `w. Author` / `written by` byline skips came from the forked
    copy in core/general_web_parser.py when that copy was deleted
    (2026-09-07) so every crawl path shares one dedup key. They only
    affect key comparison, never stored body text; a bare byline line is
    vanishingly rare in a Postype/Joara chapter body, so folding them in
    here is safe for the non-web paths that now also use them.
    """
    lines = []
    for line in body.splitlines():
        s = line.strip()
        if re.search(r'\d{4}\.\d+\.\d+', s):
            continue
        if re.search(r'조회\s+[\d,]+', s):
            continue
        if _META_NOISE_LINE_RE.match(s):
            continue
        if re.match(r'^w\.\s*\S', s, re.IGNORECASE) or re.match(r'^written\s+by\b', s, re.IGNORECASE):
            continue
        lines.append(line)
    return '\n'.join(lines)


_IMAGE_MARK_RE = re.compile(
    r'\[[^\]:]{1,16}:\s*([^\]]+\.(?:png|jpe?g|gif|webp|avif)(?:\?[^\]]*)?)\]',
    re.IGNORECASE,
)


def _image_ref_key(src: str) -> str:
    src = str(src or '').strip()
    if not src:
        return ''
    if src.startswith(('http://', 'https://')):
        parsed = urlsplit(src)
        return f'{parsed.scheme}://{parsed.netloc}{parsed.path}'.casefold()
    return re.sub(r'\\+', '/', src).casefold()


def _image_refs_for_dedup(body: str) -> list[str]:
    refs = [_image_ref_key(m.group(1)) for m in _IMAGE_MARK_RE.finditer(str(body or ''))]
    return [x for x in refs if x]


def _image_title_key(title: str) -> tuple[str, tuple]:
    clean = normalize_episode_number_display(strip_adult_for_compare(title))
    clean = re.sub(r'^\s*\[[^\]]+\]\s*', '', clean)
    clean = re.sub(r'\s+', ' ', clean).strip()
    base = normalize_series_title(clean) or re.sub(r'\s+\d+(?:\.\d+)?\s*(?:<[^>]+>)?\s*$', '', clean)
    if '\ud6c4\uae30' in clean:
        episode = ('afterword',)
    else:
        episode = parse_episode_components(clean)
    return (base.casefold(), episode)


def _image_overlap_ratio(left: list[str], right: list[str]) -> float:
    if not left or not right:
        return 0.0
    a = set(left)
    b = set(right)
    return len(a & b) / max(1, min(len(a), len(b)))


def _prefer_image_duplicate(new_item: dict, old_item: dict) -> bool:
    new_imgs = len(_image_refs_for_dedup(new_item.get('body', '')))
    old_imgs = len(_image_refs_for_dedup(old_item.get('body', '')))
    if new_imgs != old_imgs:
        return new_imgs > old_imgs
    new_title = str(new_item.get('title') or '')
    old_title = str(old_item.get('title') or '')
    if new_title.startswith('[') != old_title.startswith('['):
        return new_title.startswith('[')
    return len(str(new_item.get('body') or '')) > len(str(old_item.get('body') or ''))


def deduplicate_chunks(chunks: list) -> list:
    """
    중복 챕터 제거.
    1. head_key: 제목 + 본문 앞 500자
    2. tail_key: 제목 + 본문 뒤 500자 (prefix만 다른 재업로드)
    3. substring: 본문이 다른 챕터에 완전 포함될 때 (더 긴 쪽 유지)
    """
    seen_head: set = set()
    seen_tail: dict = {}
    title_bodies: dict = {}
    image_bodies: dict = {}
    result: list = []

    for item in chunks:
        clean = _body_for_dedup(item['body'])
        normalized_body = re.sub(r'\s+', '', clean)
        normalized_title = strip_adult_for_compare(item['title'])

        image_refs = _image_refs_for_dedup(item.get('body', ''))
        if len(image_refs) >= 3:
            image_key = _image_title_key(item.get('title', ''))
            duplicate_idx = None
            buckets = image_bodies.get(image_key, [])
            for existing_refs, existing_idx in buckets:
                if _image_overlap_ratio(image_refs, existing_refs) >= 0.84:
                    duplicate_idx = existing_idx
                    break
            if duplicate_idx is not None:
                if _prefer_image_duplicate(item, result[duplicate_idx]):
                    result[duplicate_idx] = item
                    for n, (_, idx) in enumerate(buckets):
                        if idx == duplicate_idx:
                            buckets[n] = (image_refs, duplicate_idx)
                            break
                continue

        head_key = (normalized_title, normalized_body[:500])
        tail_key = (normalized_title, normalized_body[-500:]) if len(normalized_body) >= 200 else None

        if head_key in seen_head:
            continue

        if tail_key and tail_key in seen_tail:
            existing_idx = seen_tail[tail_key]
            existing_norm = re.sub(r'\s+', '', _body_for_dedup(result[existing_idx]['body']))
            if len(normalized_body) < len(existing_norm):
                result[existing_idx] = item
                seen_head.add(head_key)
            continue

        if len(normalized_body) >= 1000:
            sub_match = False
            buckets = title_bodies.get(normalized_title, [])
            for k, (ex_norm, ex_idx) in enumerate(buckets):
                if normalized_body in ex_norm:
                    sub_match = True
                    break
                if ex_norm in normalized_body:
                    result[ex_idx] = item
                    buckets[k] = (normalized_body, ex_idx)
                    seen_head.add(head_key)
                    sub_match = True
                    break
            if sub_match:
                continue

        seen_head.add(head_key)
        if tail_key:
            seen_tail[tail_key] = len(result)
        title_bodies.setdefault(normalized_title, []).append((normalized_body, len(result)))
        if len(image_refs) >= 3:
            image_bodies.setdefault(_image_title_key(item.get('title', '')), []).append((image_refs, len(result)))
        result.append(item)
    return result


# ── 출력 제목 선택 ─────────────────────────────────────────────────────────────

def choose_output_title(items: list) -> str:
    """items 중 가장 신뢰도 높은 시리즈 제목 반환."""
    raw_titles = [item.get('title') or '' for item in items if item.get('title')]
    # If every raw title is identical there is nothing to normalize away — return as-is.
    # This prevents stripping meaningful trailing words (e.g. "후기", "외전") from
    # standalone one-chapter posts where the full title IS the book title.
    raw_set = {r.casefold() for r in raw_titles}
    if len(raw_set) <= 1:
        return raw_titles[0] if raw_titles else (items[0].get('title') or 'Untitled')

    base_titles = []
    for raw in raw_titles:
        norm = normalize_series_title(raw)
        # Guard: normalization must not reduce a multi-token title to bare digits.
        # e.g. "460 657 576 포스트 짤막한 글" → "460" is wrong (phone-number-style title).
        # Raw is "purely one number" only when fullmatch(r'\d+') — multi-number or text must keep original.
        if norm and re.fullmatch(r'\d+', norm) and not re.fullmatch(r'\d+', raw.strip()):
            norm = raw
        base_titles.append(norm)
    base_titles = [t for t in base_titles if t]
    if base_titles and len({x.casefold() for x in base_titles}) == 1:
        return base_titles[0]
    return items[0].get('title') or 'Untitled'
