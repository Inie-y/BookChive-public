"""
core/normalize.py — 제목·에피소드 정규화 (순수 함수)

text_extractor.py 에서 이관.
외부 상태 없음, DB·파일 접근 없음.
"""
from __future__ import annotations

import re

from core.title_policy import normalize_episode_number_display, strip_adult_for_compare

# ── 특수 에피소드 키워드 ────────────────────────────────────────────────────────

SPECIAL_WORDS = [
    '외전', '번외', '外', '특별편', '후일담', '후기', '스핀오프', '조각',
    '에필로그', 'epilogue', 'side', 'sidestory', 'special', 'what if', 'if', 'what', 'extra'
]
SPECIAL_ALIAS_RE = (
    r'(?:외전|번외|外|특별편|후일담|후기|스핀오프|프리퀄|\bprequel\b|조각(?![가-힣])'   # not "조각들" / "조각집": a plural noun in a title is not the side-story word
    r'|에필로그|\bepilogue\b|\bsidestory\b|\bside\b|\bspecial\b|\bwhat\s+if\b|\bif\b|\bwhat\b|\bextra\b)'
)

# ── 정규식 상수 ────────────────────────────────────────────────────────────────

# 상/중/하 접미사 — 한글은 앞 글자가 한글이면 단어 내부 ("세상", "지하").
# 세 번째 대안은 A/B/C/D 같은 알파벳 순서 표기 — 반드시 대문자, 앞에 공백/구분자가
# 있어야 매칭("USA" 같은 단어 끝 글자는 제외). 실사례: writer02 작가 "외딴섬 일지
# A/B/C/D" 4부작이 series_id 공유 컨테이너 안에서 다른 알파벳 표기를 인식 못 해
# 각자 싱글턴으로 분리되어 병합 제안에서 누락됨 (devlogs/DEVLOG-2026-09.md 참고).
# The mark may sit in brackets: "(하)" "(下)" "[중]" ("야근 포기 각서 (하)" was never seen as a part).
_SMC_SUFFIX_RE = re.compile(
    r'[\(\[（]?\s*(?:(?<![가-힣])(상|중|하)|(上|中|下)|(?<![A-Za-z0-9])(?-i:([A-Z])(\3)?))\d*(?:편|권|부)?\s*[\)\]）]?\s*$',
    re.IGNORECASE,
)

_SMC_FIXED_RANK = {'상': 1, '上': 1, '중': 2, '中': 2, '하': 3, '下': 3}


def _smc_rank(match: re.Match) -> int | float:
    """Ordering rank for an _SMC_SUFFIX_RE match: 상/중/하/上/中/下 use a
    fixed 1/2/3, a bare letter (A/B/C/D...) uses its alphabet position, and the
    same letter doubled ("AA" = the continuation of "A") sits half a step after it."""
    ch = match.group(1) or match.group(2)
    if ch:
        return _SMC_FIXED_RANK.get(ch, 0)
    letter = match.group(3)
    if not letter:
        return 0
    return ord(letter) - ord('A') + 1 + (0.5 if match.group(4) else 0)

# "작품 번외 두 사람의 봄" → group(1) = "작품"
_SPINOFF_SPLIT_RE = re.compile(
    r'^(.+?)\s+(?:외전\d*|번외\d*|外|특별편|후일담|후기|스핀오프|조각'
    r'|에필로그|epilogue|side|sidestory|special|what\s+if|what|if|extra)(?:[.\s].*)?$',
    re.IGNORECASE,
)

# "A - B 외전" 크로스오버 — B가 실제 시리즈
_CROSSOVER_SPINOFF_RE = re.compile(
    r'^.+?\s+-\s+(.+?)\s+(?:외전\d*|번외\d*|外|특별편|후일담|후기|스핀오프'
    r'|side|sidestory|special|if|extra)(?:[.\s].*)?$',
    re.IGNORECASE,
)

_VOLUME_SUFFIX_RE = re.compile(
    r'^(.*\S)\s+(?:상|중|하|(?:上|中|下)+)\d*(?:편|권|부)?\s*$',
    re.IGNORECASE,
)
_NUMBERED_PART_SUFFIX_RE = re.compile(
    r'^(.*\S)\s*[-_ ]+\d+\s*부\s*(?:\([^)]*\))?\s*$',
    re.IGNORECASE,
)
_SEMICOLON_VARIANT_SUFFIX_RE = re.compile(
    r'^(.*\S)\s*[;；]\s*[^;；]+$',
    re.IGNORECASE,
)
_FRAGMENT_SUFFIX_RE = re.compile(
    r'^(.*\S)\s+(?:조각|fragment|snippet|piece)\s*$',
    re.IGNORECASE,
)
_SCHOOL_YEAR_SUFFIX_RE = re.compile(
    r'^(.*\S)\s*[-_ ]+\d+(?:\.\d+)?\s*학년(?:\s*[A-Za-z]+)?\s*$',
    re.IGNORECASE,
)

# Dash-separated arc/chapter suffixes ("창가자리 - 자각 (1) - 10 - 소설" -> "창가자리").
# Moved here from scripts/consolidate_series.py 2026-08-27 (devlogs/TODO.md,
# "Two independent title-normalization pipelines", found 2026-08-19) so
# core.cluster's fuzzy suggestion path and scripts.consolidate_series's
# consolidate-suggestion path share one arc/chapter-stripping pass instead of
# each maintaining its own -- previously only consolidate_series.py applied
# this before normalizing, so the two suggestion systems could disagree about
# whether two entries share a series root purely by which one evaluated a
# given title.
_ARC_CHAPTER_RE = re.compile(
    r"\s*-\s*소설(?:\s*-\s*레진코믹스)?\s*$"   # the generic web adapter keeps the page's site name: "... - 소설 - 레진코믹스"
    r"|\s*-\s*웹소설\s*$"
    r"|\s*-\s*\d+\s*편\s*$"             # " - 1편" (joara dash style)
    r"|\s*-\s*\d+\s*부\s*$"             # " - 1부"
    r"|\s*-\s*\d+\s*$",                 # trailing " - 05"
    re.IGNORECASE,
)
_ARC_SUFFIX_RE = re.compile(
    r"\s*-\s*[^()\-]+\s*\(\s*\d+\s*\)\s*$",   # " - 자각 (1)"  " - 길의 조각들 (3)"
    re.IGNORECASE,
)


def _strip_arc_and_chapter_noise(title: str) -> str:
    """Strip dash-separated arc/chapter suffixes: "창가자리 - 자각 (1) - 10 - 소설" -> "창가자리"."""
    t = str(title or "").strip()
    for _ in range(3):
        prev = t
        t = _ARC_CHAPTER_RE.sub("", t).strip()
        if t == prev:
            break
    for _ in range(2):
        prev = t
        t = _ARC_SUFFIX_RE.sub("", t).strip(" -")
        if t == prev:
            break
    return t


# The completion mark of a series' last episode: 完 / 완결 / 끝 / end / 최종화 / 마지막화 / finale, bare or in
# ( ) [ ] < > brackets ("21 完", "21(完)", "15 <최종화>"). One definition for every reader below.
_COMPLETION_WORDS = r'完|완결|끝|end|최종화|마지막\s*화|finale'
_COMPLETION_TAIL_RE = r'[\(\[（<＜〈]?\s*(?:' + _COMPLETION_WORDS + r')\s*[\)\]）>＞〉]?'

# 에피소드 번호 경계 — 뒤에 한글/영문/숫자/_가 없어야 함
_EP_BOUNDARY = r'(?![가-힣a-zA-Z0-9_])'

# Episode-number shapes that the two readers below (normal_episode_no / get_normal_episode_number) must agree on
# (2026-10-14: "절대로 기다린다14", "...20-?", "...21(完)" sorted to the wrong place):
#   completion mark, also bracketed:   "21 完" "21(完)" "10 [end]"
_EP_COMPLETION_RE = r'(\d+)\s*' + _COMPLETION_TAIL_RE + r'\s*$'
#   an unknown extra after episode N: "20-?" (sorts between N and N+1)
_EP_UNKNOWN_SUB_RE = r'(\d+)\s*[-–—]\s*[?？]\s*$'
#   a number glued to Hangul at the end: "기다린다14" (normalize_series_title already strips it as an episode number)
_EP_GLUED_RE = r'[가-힣](\d+)\s*$'
#   a bracketed volume with a numbered part: "오늘은 맑고 어제는 흐리다 [5]-2. Distance 0" = volume 5, part 2 (5.02); the title text after it
#   may end in a number of its own ("Distance 0", "102") which is NOT the episode
_EP_VOLUME_PART_RE = r'\[(\d+)\]\s*[-–—]\s*(\d{1,2})\s*\.'
#   a range of episodes without the word 화: "오만과 편견 01 ~ 04." / "14 ~ 17(完)" = the first number
_EP_RANGE_RE = r'(\d+)\s*[~∼～]\s*\d+\s*\.?\s*(?:[\(\[（]?\s*(?:完|완결|끝|end|fin)\s*[\)\]）]?)?\s*\.?\s*$'
#   a sub-number: "7-1", "15-2", "16-3" (sorts as 7.01 / 15.02 / 16.03: after N, before N+1)
_EP_SUBNUM_RE = r'(\d+)\s*[-–—]\s*(\d{1,2})\s*$'
#   a trailing edition tag: "(Book ver.)", "(Original ver.)", "[Web ver]" -- not part of the episode or the series root
_VERSION_TAG_RE = re.compile(r'\s*[\(\[（]\s*[A-Za-z][A-Za-z ]*?\s*ver\.?\s*[\)\]）]\s*$', re.IGNORECASE)


def strip_version_tag(title: str) -> str:
    """The title without a trailing edition tag ("지금 바로 출발 34 (Original ver.)" -> "지금 바로 출발 34")."""
    return _VERSION_TAG_RE.sub('', str(title or ''))


def has_version_tag(title: str) -> bool:
    return bool(_VERSION_TAG_RE.search(str(title or '')))


# ── 제목 정규화 ────────────────────────────────────────────────────────────────

def normalize_series_title(title: str) -> str:
    """에피소드 번호·태그·상중하 등 접미사를 제거해 시리즈 루트 제목을 반환."""
    title = strip_version_tag(strip_adult_for_compare(title))
    title = normalize_episode_number_display(title)

    # Every suffix-stripping regex below is anchored on `$` expecting the
    # numeric suffix to be the literal end of string. Postype episode titles
    # often end in a trailing "." after the number ("당근 1.2.") -- with the
    # period still there, every regex fails to match and the suffix never
    # strips (see devlogs/TODO.md, 당근/writer01 consolidate-suggestion bug).
    # Only strip a period directly after a digit, so titles that legitimately
    # end in "." after non-numeric text are left untouched.
    title = re.sub(r'(?<=\d)\.$', '', title)

    title = re.sub(r'\s*\+\s*', '+', title)
    title = re.sub(r'^\[[^\]]+\]\s*', '', title)
    title = re.sub(r'^\([^)]+\)\s*', '', title)
    title = re.sub(r'\s*\[[^\]]+\]\s*$', '', title)
    title = re.sub(r'\s*\([^)]+\)\s*$', '', title)
    # A side-story block in angle brackets, "우리 동네 서점 <외전 : 보물찾기>": the ( ) / [ ] blocks above are
    # already dropped, < > was not, and the ":" rule below then cut it in the middle (root "우리 동네 서점 <").
    title = re.sub(
        r'\s*[<〈]\s*(?:외전|번외|특별편|후일담|스핀오프|side\s*story|special|extra)\b[^>〉]*[>〉]\s*$', '',
        title, flags=re.IGNORECASE,
    )
    # "<41> - 완결": a dashed completion mark hides the number behind it from the rules below.
    title = re.sub(r'\s*[-–—]\s*(?:' + _COMPLETION_WORDS + r')\s*$', '', title, flags=re.IGNORECASE)

    title = re.sub(r'\s*[-_ ]*\d+(?:\s*,\s*\d+)+\s*화?\s*[-_ ]*$', '', title)
    title = re.sub(r'\s*[-_ ]+\d+\s*$', '', title)
    title = re.sub(
        r'(?:\s|[-_])+(상|중|하|上|中|下)\d*(?:\s*~\s*(?:상|중|하|上|中|下)\d*)?\s*~?\s*(?:편|권|부)?\s*$',
        '', title, flags=re.IGNORECASE,
    )
    # A Han part mark GLUED to the title ("느티동上/中/下"): the rule above needs a space or dash before the mark, so each
    # part kept its mark in the root and three parts of one work became three roots. Only the Han forms may be glued --
    # the hangul 상/중/하 end real words ("소상", "인생중") and are never stripped without a separator.
    title = re.sub(r'(?<=[가-힣A-Za-z0-9\)\]])(?:上|中|下)\d*\s*$', '', title)
    # Bare trailing uppercase letter as an order marker ("외딴섬 일지 A/B/C/D")
    # -- same idea as 상/중/하 above but for authors who label parts with the
    # alphabet instead. Case-sensitive and requires a preceding boundary so
    # this never eats a real word's last letter ("코드네임 USA" stays intact).
    title = re.sub(r'(?:\s|[-_])+(?-i:([A-Z])\1?)\s*$', '', title)
    title = re.sub(r'\s*[-_ ]*\d+\s*부\s*$', '', title, flags=re.IGNORECASE)
    title = re.sub(r'\s*[;；]\s*[^;；]+$', '', title)
    title = re.sub(r'\s*:\s*[^:]+$', '', title)
    title = re.sub(r'\s*[-_ ]*\d+[-]\d+[,]?\s*$', '', title)
    title = re.sub(r'\s+\d+화\s+\S.*', '', title)
    title = re.sub(r'\s+\d{3,}\s+\S.*', '', title)
    title = re.sub(r'\s*[-–—]\s*\d+\.\s+\S.*', '', title)
    title = re.sub(r'\s*<\d+(?:\.\d+)?>\s*$', '', title)
    title = re.sub(r'\s*\d+(?:\.\d+)?\s*/\s*\d+\s*$', '', title)
    title = re.sub(r'\s*[\(\[]\s*\d+(?:\.\d+)?\s*[\)\]]\s*$', '', title)
    title = re.sub(r'\s*[-_ ]*\d+\s*~\s*\d+\s*화?\s*[-_ ]*$', '', title)
    title = re.sub(r'\s*[-_ ]*\d+(?:\s*,\s*\d+)+\s*화?\s*[-_ ]*$', '', title)
    title = re.sub(r'\s*[-_ ]*\d+\s*~\s*\d+\s*화\s*$', '', title)
    title = re.sub(r'\s*[-_ ]*\d+(?:\.\d+)?\s*화\s*$', '', title)
    title = re.sub(r'\s*[-_ ]*\d+\s*~\s*\d+\s*편\s*$', '', title)
    title = re.sub(r'\s*[-_ ]*\d+(?:\.\d+)?\s*편\s*$', '', title)
    title = re.sub(r'\s*[-_ ]*제?\s*\d+(?:\.\d+)?\s*장\s*$', '', title)
    title = re.sub(r'\s*[-_ ]*\d+(?:\.\d+)?\s*학년(?:\s*[A-Za-z]+)?\s*$', '', title, flags=re.IGNORECASE)
    title = re.sub(r'\s*[-_ ]*ep\.?\s*\d+(?:\.\d+)?\s*$', '', title, flags=re.IGNORECASE)
    title = re.sub(r'\s*[-_ ]*episode\s*\d+(?:\.\d+)?\s*$', '', title, flags=re.IGNORECASE)
    title = re.sub(r'\s*[-_ ]*part\s*\d+\s*$', '', title, flags=re.IGNORECASE)
    title = re.sub(r'\s+\d+(?:\.\d+)?$', '', title)
    title = re.sub(r'\s*[-_ ]*\d+\s*~\s*$', '', title)
    title = re.sub(r'\s*[-_ ]*(' + _COMPLETION_WORDS + r')\s*$', '', title, flags=re.IGNORECASE)
    title = re.sub(r'\s*[-_ ]*[\(\[（<＜〈]\s*(' + _COMPLETION_WORDS + r')\s*[\)\]）>＞〉]\s*$', '', title, flags=re.IGNORECASE)
    title = re.sub(r'(?:\s+|[-_ ])\d+(?:\.\d+)?\s*$', '', title)
    title = re.sub(r'\s*[-_ ]*[+＋]\s*$', '', title)
    title = re.sub(r'([가-힣])\d+\s*$', r'\1', title)
    title = re.sub(r'\s*[-_ ]*\d+\s*권\s*$', '', title, flags=re.IGNORECASE)

    m = _CROSSOVER_SPINOFF_RE.match(title)
    if m:
        title = m.group(1).strip()

    title = re.sub(
        r'\s*[-_ ]*(외전|번외|外|특별편|후일담|후기|스핀오프|side|sidestory|special|if|extra)'
        r'\s*[-_ ]*(\d+|상|중|하|上|中|下|完|완결|끝|end|[+＋])?\s*$',
        '', title, flags=re.IGNORECASE,
    )
    title = re.sub(
        r'\s*[-_ ]*(소장본|안내|공지|고지|선공개|프리뷰|미리보기|Q&A|Q＆A|판매|재고|정보)\s*[-_ ]*.*$',
        '', title, flags=re.IGNORECASE,
    )
    title = re.sub(r'\s*[-_ ]*(수록|부분|업로드)\s*[-_ ]*.*$', '', title, flags=re.IGNORECASE)

    for word in SPECIAL_WORDS:
        title = re.sub(r'\s*[-_ ]*' + re.escape(word) + r'\s*$', '', title, flags=re.IGNORECASE)

    m = _SPINOFF_SPLIT_RE.match(title)
    if m:
        title = m.group(1).strip()

    title = re.sub(r':+\s*$', '', title)
    title = re.sub(r'\s+', ' ', title).strip()
    return title.strip(' -_')


def parse_episode_components(title: str) -> tuple:
    """
    (부, 권, 화, part) 계층 정렬 키 반환.
    기본값: 부=0, 권=0, 화=999999, part=0
    """
    clean = normalize_episode_number_display(strip_adult_for_compare(title))

    부: float | int = 0
    권: float | int = 0
    화: float | int = 999999
    part: float | int = 0

    m = re.search(r'[\(\[]\s*(\d+(?:\.\d+)?)\s*[\)\]]\s*$', clean)
    if m:
        v = m.group(1)
        part = float(v) if '.' in v else int(v)
        clean = clean[:m.start()].strip()

    m = re.search(r'(\d+(?:\.\d+)?)\s*학년(?:\s*([A-Za-z]+))?\s*$', clean, flags=re.IGNORECASE)
    if m:
        v = m.group(1)
        화 = float(v) if '.' in v else int(v)
        suffix = (m.group(2) or '').casefold()
        if suffix and suffix[0].isalpha():
            part = max(part, ord(suffix[0]) - ord('a') + 1)

    if part == 0:
        m = re.search(r'[\(\[]?\s*(\d+(?:\.\d+)?)\s*/\s*\d+\s*[\)\]]?\s*$', clean)
        if m:
            v = m.group(1)
            part = float(v) if '.' in v else int(v)
            clean = clean[:m.start()].strip()

    _part_key = part if part != 0 else 9999

    m = re.search(r'(\d+)\s*부' + _EP_BOUNDARY, clean)
    if m:
        부 = int(m.group(1))

    m = re.search(r'(\d+)\s*권' + _EP_BOUNDARY, clean)
    if m:
        권 = int(m.group(1))

    joara = re.match(r'^(\d+(?:\.\d+)?)\.\s+\S', clean)
    if joara:
        v = joara.group(1)
        화 = float(v) if '.' in v else int(v)
    else:
        lezhin = re.search(r'\s-\s(\d+(?:\.\d+)?)\s-\s소설(?:\s-|$)', clean)
        if lezhin:
            v = lezhin.group(1)
            화 = float(v) if '.' in v else int(v)
            return (부, 권, 화, _part_key)
        for pat in [
            r'(\d+)\s*~\s*\d+\s*화' + _EP_BOUNDARY,
            r'(\d+)\s*,\s*\d+\s*화?' + _EP_BOUNDARY,
            r'(\d+(?:\.\d+)?)\s*' + _COMPLETION_TAIL_RE + r'\s*$',
            r'<(\d+(?:\.\d+)?)>',
            r'(\d+(?:\.\d+)?)\s*화' + _EP_BOUNDARY,
            r'(\d+(?:\.\d+)?)\s*편' + _EP_BOUNDARY,
            r'제?\s*(\d+(?:\.\d+)?)\s*장' + _EP_BOUNDARY,
            r'ep\.?\s*(\d+(?:\.\d+)?)',
            r'episode\s*(\d+(?:\.\d+)?)',
        ]:
            m = re.search(pat, clean, flags=re.IGNORECASE)
            if m:
                v = m.group(1)
                화 = float(v) if '.' in v else int(v)
                break

    if 화 == 999999:
        m = _SMC_SUFFIX_RE.search(clean)
        if m:
            화 = 900000 + _smc_rank(m)

    if 화 == 999999 and 부 == 0 and 권 == 0:
        m = re.search(r'\s(\d+(?:\.\d+)?)$', clean)
        if m:
            v = m.group(1)
            화 = float(v) if '.' in v else int(v)

    return (부, 권, 화, _part_key)


def parse_episode_components_with_trailing_fallback(title: str) -> tuple:
    """parse_episode_components() plus a second chance for a title whose
    episode number is a bare trailing digit, optionally followed by a
    "<...>" tag (e.g. "제목 5 <메모>"). parse_episode_components() returns
    the 999999 화-sentinel for those; this recovers the number so the
    chapter still sorts by episode.

    Shared 2026-09-07 by core/output.py::sort_items_for_output()'s sort key
    and organize_helpers/structure.py::organize_parse_episode_components().
    Both had their own `_ep_key` closure -- output.py's carried this exact
    fallback inline, structure.py's had none, so the same title list could
    sort differently at initial-save vs. re-consolidation time. One copy
    now, here.
    """
    parsed = parse_episode_components(title)
    if parsed[2] != 999999:
        return parsed
    clean = strip_adult_for_compare(normalize_episode_number_display(title))
    m = re.search(r'(\d+(?:\.\d+)?)\s*(?:<[^>]+>)?\s*$', clean)
    if not m:
        return parsed
    v = m.group(1)
    return (parsed[0], parsed[1], float(v) if '.' in v else int(v), parsed[3])


def is_special_title(title: str) -> bool:
    clean = strip_adult_for_compare(title)
    return bool(
        re.search(SPECIAL_ALIAS_RE, clean, flags=re.IGNORECASE)
        or re.search(r'(?:^|[\s_-])[+＋]+\s*$', clean)        # "제목 +", "제목 ++": the plus signs may repeat
    )


def special_episode_no(title: str) -> int:
    """외전/번외/外 내부 정렬용 번호."""
    clean = strip_adult_for_compare(title)
    part_order = {'상': 1, '上': 1, '중': 2, '中': 2, '하': 3, '下': 3}

    m = re.search(SPECIAL_ALIAS_RE + r'\s*[:：\-_\s]*(\d+)', clean, flags=re.IGNORECASE)
    if m:
        return 1000000 + int(m.group(1))

    m = re.search(SPECIAL_ALIAS_RE + r'\s*[:：\-_\s]*(상|중|하|上|中|下)', clean, flags=re.IGNORECASE)
    if m:
        return 1900000 + part_order.get(m.group(1), 0)

    m = re.search(r'(?:^|[\s_-])([+＋]+)\s*$', clean)         # "계절의 향 +" before "계절의 향 ++"
    if m:
        return 1500000 + len(m.group(1))

    m = _SMC_SUFFIX_RE.search(clean)
    if m:
        return 1900000 + _smc_rank(m)

    if re.search(_COMPLETION_WORDS, clean, flags=re.IGNORECASE):
        return 1999998

    return 1999999


def normal_episode_no(title: str) -> int | float:
    """본편 정렬용 에피소드 번호."""
    clean = strip_version_tag(normalize_episode_number_display(strip_adult_for_compare(title)))

    m = re.search(_EP_VOLUME_PART_RE, clean)
    if m:
        return int(m.group(1)) + int(m.group(2)) / 100

    m = re.search(_EP_RANGE_RE, clean, flags=re.IGNORECASE)
    if m:
        return int(m.group(1))

    m = re.search(r'\s-\s(\d+(?:\.\d+)?)\s-\s소설(?:\s-|$)', clean)
    if m:
        return float(m.group(1)) if '.' in m.group(1) else int(m.group(1))

    m = re.match(r'^(\d+(?:\.\d+)?)\.\s+\S+', clean)
    if m:
        return float(m.group(1)) if '.' in m.group(1) else int(m.group(1))

    m = re.search(r'<(\d+(?:\.\d+)?)>', clean)
    if m:
        return float(m.group(1)) if '.' in m.group(1) else int(m.group(1))

    m = re.search(r'(\d+)\s*~\s*\d+\s*화', clean, flags=re.IGNORECASE)
    if m:
        return int(m.group(1))

    m = re.search(r'(\d+)\s*,\s*\d+\s*화?', clean, flags=re.IGNORECASE)
    if m:
        return int(m.group(1))

    m = re.search(_EP_COMPLETION_RE, clean, flags=re.IGNORECASE)
    if m:
        return int(m.group(1))

    m = re.search(_EP_UNKNOWN_SUB_RE, clean)
    if m:
        return int(m.group(1)) + 0.5

    m = re.search(_EP_SUBNUM_RE, clean)
    if m:
        return int(m.group(1)) + int(m.group(2)) / 100

    m = re.search(r'[\(\[]?\s*(\d+(?:\.\d+)?)\s*/\s*\d+\s*[\)\]]?\s*$', clean)
    if m:
        return float(m.group(1)) if '.' in m.group(1) else int(m.group(1))

    for pat in [
        r'(\d+(?:\.\d+)?)\s*화' + _EP_BOUNDARY,
        r'(\d+(?:\.\d+)?)\s*편' + _EP_BOUNDARY,
        r'제?\s*(\d+(?:\.\d+)?)\s*장' + _EP_BOUNDARY,
        r'ep\.?\s*(\d+(?:\.\d+)?)',
        r'episode\s*(\d+(?:\.\d+)?)',
        r'[\(\[]\s*(\d+(?:\.\d+)?)\s*[\)\]]\s*$',
        r'\s(\d+(?:\.\d+)?)$',
        _EP_GLUED_RE,
    ]:
        m = re.search(pat, clean, flags=re.IGNORECASE)
        if m:
            return float(m.group(1)) if '.' in m.group(1) else int(m.group(1))

    m = _SMC_SUFFIX_RE.search(clean)
    if m:
        return 900000 + _smc_rank(m)

    m = re.search(r'(\d+)\s*부\s*$', clean, flags=re.IGNORECASE)
    if m:
        return 800000 + int(m.group(1))

    return 999999


def extract_episode_no(title: str) -> int | float:
    if is_special_title(title):
        return special_episode_no(title)
    return normal_episode_no(title)


def _drop_period_after_number(title: str) -> str:
    """"Sample 16." -> "Sample 16": Postype titles often end an episode number with a period, and the
    end-anchored number rules would miss it (normalize_series_title() drops the same period)."""
    return re.sub(r'(?<=\d)\.\s*$', '', title)


def has_explicit_episode_marker(title: str) -> bool:
    clean = _drop_period_after_number(normalize_episode_number_display(strip_adult_for_compare(title)))

    if re.match(r'^\d+(?:\.\d+)?\.\s+\S+', clean):
        return True
    if re.search(r'\s-\s\d+(?:\.\d+)?\s-\s소설(?:\s-|$)', clean):
        return True
    if re.search(r'[-–—]\s*\d+\.\s+\S', clean):
        return True
    if re.search(r'<\d+(?:\.\d+)?>', clean):
        return True
    if re.search(
        r'(\d+(?:\.\d+)?)\s*화|(\d+(?:\.\d+)?)\s*편|제?\s*(\d+(?:\.\d+)?)\s*장'
        r'|ep\.?\s*\d+(?:\.\d+)?|episode\s*\d+(?:\.\d+)?'
        r'|\d+\s*,\s*\d+\s*화?|\d+(?:\.\d+)?\s*' + _COMPLETION_TAIL_RE + r'\s*$'
        r'|\d+(?:\.\d+)?\s*/\s*\d+\s*[\)\]]?\s*$|[\(\[]\s*\d+(?:\.\d+)?\s*[\)\]]\s*$'
        r'|\s\d+(?:\.\d+)?$',
        clean, flags=re.IGNORECASE,
    ):
        return True
    if re.search(r'\d+(?:\.\d+)?\s*학년(?:\s*[A-Za-z]+)?\s*$', clean, flags=re.IGNORECASE):
        return True
    if re.search(r'(?:^|\s)(?:' + _COMPLETION_WORDS + r')\s*$', clean, flags=re.IGNORECASE):
        # A bare trailing completion marker with NO preceding number (the
        # digit-requiring case is already covered a few lines up) --
        # confirmed real case (2026-08-27): "와이 호프 와이" / "와이 호프 와이 完"
        # cluster to the identical cluster_base() root but neither entry
        # carried has_marker/has_seq=True, so the whole bucket was silently
        # dropped by _suggestions_from_title_buckets()'s any(...) guard --
        # the pair never appeared in the Admin merge tab at all. Safe to
        # treat this as an explicit marker: normalize_series_title() (line
        # ~123 above) already strips this exact bare pattern unconditionally
        # as noise, so this only recognizes a signal the codebase already
        # treats as noise elsewhere, not a new heuristic.
        return True
    if _SMC_SUFFIX_RE.search(clean):
        return True
    if is_special_title(clean):
        return True
    return False


def get_normal_episode_number(title: str) -> int | None:
    """본편 숫자 회차만 추출. 외전 제외."""
    if is_special_title(title):
        return None
    clean = strip_version_tag(normalize_episode_number_display(strip_adult_for_compare(title)))

    m = re.search(_EP_VOLUME_PART_RE, clean)
    if m:
        return int(m.group(1))
    m = re.search(_EP_RANGE_RE, clean, flags=re.IGNORECASE)
    if m:
        return int(m.group(1))
    # "10 完", and the bracketed form "10 (完)" / "10(완결)" / "10 [end]": a trailing
    # completion marker must not hide the episode number (series "이거 헤테로
    # 연프 맞나요?" ends with "... 10 (完)").
    m = re.search(_EP_COMPLETION_RE, clean, flags=re.IGNORECASE)
    if m:
        return int(m.group(1))
    m = re.search(_EP_UNKNOWN_SUB_RE, clean)          # "20-?" belongs to episode 20 (episode_sub_order ranks it after 20)
    if m:
        return int(m.group(1))
    m = re.search(_EP_SUBNUM_RE, clean)               # "7-1" belongs to episode 7 (episode_sub_order: 0.01)
    if m:
        return int(m.group(1))
    m = re.search(r'(\d+)\s*/\s*\d+\s*$', clean)
    if m:
        return int(m.group(1))
    for pat in [
        r'(\d+)\s*화', r'(\d+)\s*편', r'제?\s*(\d+)\s*장',
        r'ep\.?\s*(\d+)', r'episode\s*(\d+)', r'\s(\d+)$', _EP_GLUED_RE,
    ]:
        m = re.search(pat, clean, flags=re.IGNORECASE)
        if m:
            return int(m.group(1))
    return None


def episode_sub_order(title: str) -> float:
    """0.5 for an unknown extra after an episode ("20-?" -> after 20, before 21), else 0. Kept apart from
    get_normal_episode_number, whose callers (output_render) need whole numbers."""
    clean = strip_version_tag(normalize_episode_number_display(strip_adult_for_compare(title)))
    if re.search(_EP_UNKNOWN_SUB_RE, clean):
        return 0.5
    m = re.search(_EP_VOLUME_PART_RE, clean)
    if m:
        return int(m.group(2)) / 100
    m = re.search(_EP_SUBNUM_RE, clean)
    return int(m.group(2)) / 100 if m else 0.0


def get_part_marker(title: str) -> str | None:
    """上中下 / 상중하 / 대문자 알파벳(A/B/C...) 파트 표시 추출. 외전 제외."""
    if is_special_title(title):
        return None
    clean = strip_adult_for_compare(title)
    m = _SMC_SUFFIX_RE.search(clean)
    if not m:
        return None
    char = m.group(1) or m.group(2)
    if char:
        mapping = {'상': '上', '上': '上', '중': '中', '中': '中', '하': '下', '下': '下'}
        return mapping.get(char)
    return (m.group(3) or '') + (m.group(4) or '') or None


def has_numeric_episode_suffix(title: str) -> bool:
    """True if title ends with a numeric episode like "...1" or "...10".

    Used to group series-id-less books by title root + episode number (e.g.,
    "등대의 하루는 미치거나 돌았거나 아프거나 1"/"...2"/"...3" series).
    Only matches bare numbers at the end after stripping whitespace and
    common suffixes (편, 권, 부, 챕터, chapter, vol, 권): title must have
    at least 2 alphabetic/hangul chars before the number to avoid false
    positives on IDs or version numbers.

    Does NOT match series_id-less books that happen to have numbers in their
    real title ("1984", "2001"). To keep such outliers out, the grouping
    decision in merge_suggestions.py::_group_books_by_key() only activates
    this for author/title pairs that have 2+ candidates (filtered at
    suggestion-generation, not here).
    """
    t = _drop_period_after_number(str(title or '').strip())
    # Strip common numeric suffixes
    t = re.sub(r'\s*(?:편|권|부|챕터|chapter|vol\.?|volume)\s*$', '', t, flags=re.IGNORECASE)
    t = t.rstrip()

    # Match a bare number at end, but only if text before it is substantial
    m = re.search(r'(\D{2,})\s+(\d+)\s*$', t)
    return bool(m)


def _base_title_for_sort(title: str) -> str:
    """화번호 접두사·(N) suffix 제거한 기본 제목."""
    t = normalize_episode_number_display(strip_adult_for_compare(title))
    t = re.sub(r'^\d+(?:\.\d+)?\s*화\s*[-–—]\s*', '', t).strip()
    t = re.sub(r'\s*[\(\[]\s*\d+\s*[\)\]]\s*$', '', t).strip()
    return t


def _resolve_same_화_order(items: list) -> list:
    """
    같은 화번호 그룹 안에서 연속편을 앞으로, 나머지는 원본 순서 유지.
    """
    if not items:
        return items
    result: list = []
    i = 0
    while i < len(items):
        화 = parse_episode_components(items[i].get('title', ''))[2]
        group = []
        j = i
        while j < len(items) and parse_episode_components(items[j].get('title', ''))[2] == 화:
            group.append(items[j])
            j += 1
        if len(group) == 1 or 화 == 999999:
            result.extend(group)
        else:
            prev_base = _base_title_for_sort(result[-1].get('title', '')) if result else None
            if prev_base:
                continuations = [x for x in group if _base_title_for_sort(x.get('title', '')) == prev_base]
                others = sorted(
                    [x for x in group if _base_title_for_sort(x.get('title', '')) != prev_base],
                    key=lambda x: x.get('order', 0),
                )
                result.extend(continuations + others if continuations else group)
            else:
                result.extend(sorted(group, key=lambda x: x.get('order', 0)))
        i = j
    return result
