"""태그 보강(enrich) 함수 모음.

text_extractor.py에서 이관됨.
RIDI 태그 규칙, 커플링/팬덤 수집, 태그 메모리 관리 포함.
"""
from __future__ import annotations

import functools
import json
import re
import time

from core.fandom_registry import normalize_fandom as _normalize_fandom
from core.settings import TAG_MEMORY_FILE, load_settings
from core.tags import normalize_tag, normalize_tags

# ── RIDI 태그 카테고리 ────────────────────────────────────────────────────────

RIDI_TAG_CATEGORIES: dict[str, list[str]] = {
    '장르/배경': [
        '현대물', '실존역사물', '가상시대물', '판타지물', '동양풍', '서양풍', '신화물',
        '궁정로맨스', '캠퍼스물', '학원물', '무협물', '백합/GL', '아카데미', '헌터물', '리얼물',
    ],
    '소재': [
        '차원이동', '회귀/타임슬립', '전생/환생', '영혼체인지/빙의', '초능력', '초월적존재',
        '왕족/귀족', '외국인/혼혈', '남장여자', '바람둥이', '역하렘', '동거', '맞선',
        '속도위반', '베이비메신저', '조직/암흑가', '법조계', '메디컬', '전문직', '군대물',
        '경찰/형사/수사관', '연예인', '스포츠물', '기억상실', '오해', '복수', '시월드',
        '신데렐라', '권선징악', '천재', '가이드버스', '게임빙의', '공포/괴담', '인외존재',
        '오메가버스',
    ],
    '관계': [
        '재회물', '오래된연인', '첫사랑', '친구>연인', '라이벌/앙숙', '사제지간', '나이차커플',
        '키잡물', '사내연애', '비밀연애', '삼각관계', '갑을관계', '신분차이', '계약연애/결혼',
        '정략결혼', '선결혼후연애', '원나잇', '몸정>맘정', '소유욕/독점욕/질투', '여공남수',
        '금단의관계', '운명적사랑', '애증', '자매', '혐관',
    ],
    '남자 주인공': [
        '츤데레남', '조신남', '평범남', '뇌섹남', '능력남', '재벌남', '사이다남', '직진남',
        '계략남', '능글남', '다정남', '애교남', '유혹남', '절륜남', '집착남', '나쁜남자',
        '후회남', '상처남', '짝사랑남', '순정남', '철벽남', '동정남', '순진남', '까칠남',
        '냉정남', '무심남', '오만남', '카리스마남', '존댓말남', '대형견남', '연하남', '사차원남',
    ],
    '여자 주인공': [
        '평범녀', '뇌섹녀', '능력녀', '재벌녀', '사이다녀', '직진녀', '계략녀', '능글녀',
        '다정녀', '애교녀', '유혹녀', '절륜녀', '집착녀', '나쁜여자', '후회녀', '상처녀',
        '짝사랑녀', '순정녀', '철벽녀', '동정녀', '순진녀', '까칠녀', '냉정녀', '무심녀',
        '도도녀', '외유내강', '우월녀', '걸크러시', '털털녀', '엉뚱녀', '쾌활발랄녀',
    ],
    '기타': [
        '단행본', '연재중', '완결', '웹툰원작', '달달물', '로맨틱코미디', '잔잔물',
        '성장물', '힐링물', '애잔물', '신파', '추리/미스터리/스릴러', '피폐물', '육아물',
        '여주중심', '악녀시점', '이야기중심', '원작소설', '더티토크', '하드코어',
        '씬중심', '평점4점이상', '별점100개이상', '별점500개이상', '별점1000개이상',
        '별점3000개이상', '별점5000개이상', '리뷰100개이상', '리뷰500개이상', '리뷰1000개이상',
    ],
}

RIDI_TAGS: frozenset[str] = frozenset(
    tag for tags in RIDI_TAG_CATEGORIES.values() for tag in tags
)

RIDI_EXPLICIT_TAG_ALIASES: dict[str, str] = {
    'GL': '백합/GL', 'gl': '백합/GL', '백합': '백합/GL', '걸즈러브': '백합/GL',
    '판타지': '판타지물', '무협': '무협물', '헌터': '헌터물', '캠퍼스': '캠퍼스물',
    '학원': '학원물', '현판': '헌터물', '수사물': '경찰/형사/수사관',
    '범죄물': '추리/미스터리/스릴러', '미스터리': '추리/미스터리/스릴러',
    '스릴러': '추리/미스터리/스릴러',
    '연재완결': '완결', '연재': '연재중', '현대 판타지': '헌터물', '오메가': '오메가버스',
    '현실물': '리얼물', '현실': '리얼물', '자매물': '자매', '시스터': '자매',
    '혐오관계': '혐관', '혐관계': '혐관', '앙숙관계': '혐관',
}

RIDI_TAG_RULES: list[tuple[str, int, list[str]]] = [
    ('현대물', 6, ['카톡', '문자', '휴대폰', '핸드폰', '스마트폰', '회사', '대학', '카페', '아파트', '엘리베이터', '지하철', '영화관']),
    ('실존역사물', 4, ['조선', '고려', '신라', '백제', '왕조실록', '일제강점기', '개화기']),
    ('가상시대물', 4, ['황제', '황궁', '제국', '공작', '후작', '백작', '남작', '기사단']),
    ('판타지물', 4, ['마법', '마나', '마탑', '드래곤', '엘프', '마족', '마왕', '성녀', '던전', '몬스터']),
    ('동양풍', 4, ['황궁', '폐하', '전하', '궁녀', '무림', '강호', '도사', '선계']),
    ('서양풍', 4, ['공작', '후작', '백작', '기사', '왕녀', '공주', '왕자', '황녀', '황태자']),
    ('신화물', 4, ['신화', '신전', '신탁', '여신', '제우스', '아폴론']),
    ('궁정로맨스', 4, ['황궁', '궁정', '왕비', '왕녀', '황후', '황제', '정략결혼']),
    ('캠퍼스물', 4, ['대학교', '대학', '캠퍼스', '강의실', '과방', '학과', '교수님', '동아리', 'MT']),
    ('학원물', 4, ['고등학교', '중학교', '교실', '담임', '수능', '내신', '학생증', '반장', '교복', '야자']),
    ('무협물', 3, ['무림', '강호', '문파', '내공', '무공', '검법', '사파', '정파', '검기']),
    ('백합/GL', 4, ['여자친구', '그녀를 사랑', '언니를 좋아', '여자애를 좋아', '레즈', '백합', 'GL']),
    ('아카데미', 4, ['아카데미', '생도', '마법학교', '훈련생', '교관']),
    ('헌터물', 3, ['헌터', '게이트', '레이드', '던전', '스킬창', '상태창', '몬스터']),
    ('리얼물', 5, ['리얼물', '현실적', '현실적인', '일상적인', '생활감', '평범한 일상', '현실 연애']),
    ('차원이동', 3, ['차원이동', '차원 이동', '이세계', '다른 세계', '포털']),
    ('회귀/타임슬립', 3, ['회귀', '타임슬립', '시간을 되돌', '과거로 돌아', '다시 시작']),
    ('전생/환생', 3, ['전생', '환생', '다시 태어', '태어나보니']),
    ('영혼체인지/빙의', 3, ['빙의', '영혼이 바뀌', '몸이 바뀌', '영혼체인지']),
    ('초능력', 3, ['초능력', '염력', '투시', '예지', '순간이동', '텔레파시']),
    ('초월적존재', 4, ['악마', '천사', '불멸자', '초월자', '신적인 존재']),
    ('왕족/귀족', 3, ['왕족', '귀족', '공작', '후작', '백작', '왕자', '공주', '황제', '황녀']),
    ('외국인/혼혈', 3, ['외국인', '혼혈', '유학생', '교포', '이방인']),
    ('동거', 3, ['동거', '같이 살', '한집', '룸메이트', '집에 들어와']),
    ('조직/암흑가', 3, ['조직', '암흑가', '마피아', '야쿠자', '조폭', '폭력조직']),
    ('법조계', 4, ['변호사', '검사', '판사', '법원', '재판', '로펌', '검찰']),
    ('메디컬', 4, ['간호사', '병원', '수술', '응급실', '레지던트', '주치의', '진료실']),
    ('전문직', 6, ['변호사', '교수', 'PD', '기자', '디자이너', '개발자', '큐레이터', '건축가']),
    ('군대물', 3, ['군대', '군인', '병장', '하사', '중위', '부대', '훈련소']),
    ('경찰/형사/수사관', 3, ['형사', '경찰', '수사관', '수사', '용의자', '범인', '사건 현장']),
    ('연예인', 3, ['아이돌', '배우', '가수', '연습생', '매니저', '소속사', '팬미팅', '무대']),
    ('스포츠물', 3, ['야구', '축구', '농구', '배구', '테니스', '시합', '경기장', '선수']),
    ('기억상실', 3, ['기억상실', '기억을 잃', '기억이 나지', '기억이 안']),
    ('오해', 4, ['오해', '착각', '오해했다', '착각했다']),
    ('복수', 3, ['복수', '복수하', '원수를 갚', '대가를 치르']),
    ('시월드', 3, ['시어머니', '시댁', '며느리', '시월드']),
    ('신데렐라', 3, ['재벌', '가난', '신분 차이', '후원자', '인생역전']),
    ('권선징악', 3, ['벌을 받', '응징', '참교육', '대가를 치르', '죄값']),
    ('천재', 3, ['천재', '영재', '수재', '압도적 재능']),
    ('가이드버스', 3, ['가이드', '에스퍼', '센티넬', '가이딩']),
    ('게임빙의', 3, ['게임 속', '게임에 빙의', '플레이어', 'NPC', '퀘스트']),
    ('공포/괴담', 3, ['귀신', '괴담', '저주', '유령', '공포', '흉가']),
    ('인외존재', 3, ['인외', '괴물', '요괴', '뱀파이어', '늑대인간', '악마']),
    ('오메가버스', 3, ['오메가', '알파', '베타', '페로몬', '마킹', '러트', '히트']),
    ('재회물', 3, ['오랜만', '몇 년 만', '다시 만', '재회', '헤어진 뒤']),
    ('오래된연인', 3, ['오래 사귄', '몇 년째', '연인 사이', '오래된 연인']),
    ('첫사랑', 3, ['첫사랑', '처음 좋아', '처음 사랑']),
    ('친구>연인', 3, ['친구였', '친구 사이', '소꿉친구', '친구에서 연인']),
    ('라이벌/앙숙', 3, ['라이벌', '앙숙', '숙적', '견제', '경쟁자']),
    ('사제지간', 3, ['선생님', '제자', '교수님', '스승']),
    ('나이차커플', 3, ['나이 차', '연상', '연하', '몇 살 차']),
    ('사내연애', 5, ['사내연애', '회사에서', '팀장', '대리', '부장', '직장 상사']),
    ('비밀연애', 3, ['비밀연애', '몰래 만나', '숨겨야', '들키면']),
    ('삼각관계', 3, ['삼각관계', '둘 사이에서', '양다리']),
    ('갑을관계', 3, ['갑을', '상사', '고용주', '비서', '계약서']),
    ('계약연애/결혼', 3, ['계약연애', '계약 결혼', '계약결혼', '계약 관계']),
    ('정략결혼', 3, ['정략결혼', '정략 결혼', '혼담']),
    ('선결혼후연애', 3, ['결혼부터', '먼저 결혼', '결혼하고 나서']),
    ('원나잇', 3, ['원나잇', '하룻밤', '하룻밤을 보낸']),
    ('소유욕/독점욕/질투', 3, ['질투', '소유욕', '독점욕', '내 사람', '빼앗기']),
    ('금단의관계', 3, ['금단', '안 되는 사이', '금지된', '들켜서는 안']),
    ('운명적사랑', 3, ['운명', '필연', '처음 본 순간', '정해진 사람']),
    ('애증', 3, ['미워하면서', '증오', '애증', '싫은데도']),
    ('자매', 3, ['자매', '친언니', '친동생', '언니와 동생', '동생과 언니', '여동생', '언니가']),
    ('혐관', 3, ['혐관', '혐오관계', '서로 싫어', '서로 미워', '으르렁', '앙숙', '티격태격', '사사건건']),
    ('직진녀', 4, ['고백했다', '다가갔다', '망설이지 않고', '직진']),
    ('다정녀', 4, ['다정하게', '상냥하게', '걱정스러운 얼굴', '챙겨주']),
    ('집착녀', 5, ['집착', '놓아주지', '따라다', '감시']),
    ('상처녀', 5, ['상처', '트라우마', '울음을 삼', '무너졌', '상처받']),
    ('짝사랑녀', 3, ['짝사랑', '혼자 좋아', '말하지 못한 마음']),
    ('순정녀', 3, ['순정', '한 사람만', '오랫동안 좋아']),
    ('까칠녀', 4, ['까칠', '쏘아붙', '무뚝뚝', '차갑게 말']),
    ('냉정녀', 4, ['냉정', '차갑게', '무표정', '감정 없이']),
    ('무심녀', 4, ['무심', '관심 없는 듯', '대수롭지 않게']),
    ('도도녀', 4, ['도도', '꼿꼿', '새침']),
    ('외유내강', 3, ['괜찮은 척', '참아냈', '버텼', '무너지지 않']),
    ('걸크러시', 3, ['멋있', '걸크러시', '카리스마', '당당하게']),
    ('털털녀', 4, ['털털', '호탕', '대충대충']),
    ('엉뚱녀', 4, ['엉뚱', '뜬금없', '이상한 소리']),
    ('달달물', 5, ['달콤', '달달', '설레', '간질', '입맞춤']),
    ('로맨틱코미디', 4, ['웃음이 터', '코미디', '티격태격', '로맨틱코미디']),
    ('잔잔물', 5, ['잔잔', '조용히', '담담', '고요']),
    ('성장물', 4, ['성장', '변해갔다', '배워갔다', '어른이 되어']),
    ('힐링물', 6, ['위로', '치유', '괜찮아', '안도감', '따뜻']),
    ('애잔물', 4, ['애잔', '먹먹', '그리움', '쓸쓸']),
    ('신파', 4, ['눈물이', '오열', '가슴이 찢', '비극']),
    ('추리/미스터리/스릴러', 3, ['미스터리', '스릴러', '추리', '살인', '범인', '용의자', '수사']),
    ('피폐물', 3, ['피폐', '망가졌', '절망', '무너졌', '고통']),
    ('육아물', 5, ['아기', '육아', '유치원', '어린이집', '아이를 키우', '아이를 돌보']),
    ('여주중심', 6, ['여주', '여자 주인공', '그녀의 이야기']),
    ('더티토크', 3, ['더티토크']),
]

CERTAIN_META_KEYWORDS: list[tuple[str, list[str]]] = [
    ('공지', ['공지', '안내']),
    ('단행본', ['출간', '출판', '단행본', '전자책', '이북', 'ebook']),
    ('완결', ['완결', '完', 'end', 'fin']),
    ('연재중', ['연재']),
]

_PAIRING_RE = re.compile(r'^[가-힣a-zA-Z]{2,8}$')
_PAIRING_NONWORD: frozenset[str] = frozenset({
    '힐링', '로맨스', '감성', '단편', '연재', '완결', '외전', '번외', '팬픽',
    '순정', '성인', '유머', '일상', '판타지', '드라마', '공포', '스릴러',
    '개그', '코미디', '우정', '사랑', '행복', '슬픔', '눈물', '설렘',
    '라노벨', '웹소설', '소설', '창작', '단행본', '이북', 'ebook', 'BL', 'GL',
    'AU', 'ABO', 'HEA', 'fluff', 'angst', 'hurt', 'comfort',
})


# ── 컬렉션 함수 ───────────────────────────────────────────────────────────────

def collect_tags_for_toc(items: list) -> list[str]:
    tags, seen = [], set()
    for item in items:
        for tag in normalize_tags(item.get('tags')):
            key = tag.casefold()
            if key not in seen:
                seen.add(key)
                tags.append(tag)
    return tags


def collect_candidate_tags_for_toc(items: list) -> list[str]:
    tags, seen = [], set()
    for item in items:
        for tag in normalize_tags(item.get('candidate_tags')):
            key = tag.casefold()
            if key not in seen:
                seen.add(key)
                tags.append(tag)
    return tags


def collect_pairing_for_toc(items: list) -> list[str]:
    result, seen = [], set()
    for item in items:
        for tag in normalize_tags(item.get('pairing') or []):
            key = tag.casefold()
            if key not in seen:
                seen.add(key)
                result.append(tag)
    return result


def collect_fandom_for_toc(items: list) -> str:
    for item in items:
        v = str(item.get('fandom') or '').strip()
        if v:
            return _normalize_fandom(v)
    return ''


# ── RIDI 태그 추론 ─────────────────────────────────────────────────────────────

def text_contains_keyword(text: str, keyword: str) -> bool:
    keyword = str(keyword or '')
    if keyword.isascii():
        return keyword.casefold() in text.casefold()
    return keyword in text


def canonical_ridi_tag(tag: str) -> str:
    tag = normalize_tag(tag)
    if not tag:
        return ''
    mapped = RIDI_EXPLICIT_TAG_ALIASES.get(tag) or RIDI_EXPLICIT_TAG_ALIASES.get(tag.casefold())
    if mapped:
        return mapped
    if tag in RIDI_TAGS:
        return tag
    return ''


def normalize_ridi_tags(tags) -> list[str]:
    return normalize_tags(canonical_ridi_tag(tag) for tag in tags or [])


def certain_tags_from_item(item: dict) -> list[str]:
    meta_text = ' '.join(str(item.get(k) or '') for k in [
        'title', 'raw_title', 'series_title', 'source_type', 'url', 'source_url'
    ])
    padded_meta = f' {meta_text} '
    tags = [
        tag for tag, keywords in CERTAIN_META_KEYWORDS
        if any(text_contains_keyword(padded_meta, kw) for kw in keywords)
    ]
    return normalize_ridi_tags(tags)


def ridi_rule_score(text: str, keywords: list[str]) -> int:
    score = 0
    for keyword in keywords:
        if not keyword:
            continue
        if keyword.isascii():
            count = len(re.findall(re.escape(keyword), text, flags=re.IGNORECASE))
        else:
            count = text.count(keyword)
        if count:
            score += min(count, 4)
    return score


@functools.lru_cache(maxsize=2048)
def ridi_tags_from_body(body: str, limit: int = 5, score_ratio: float = 1.5) -> list[str]:
    body = str(body or '')
    compact = re.sub(r'\s+', ' ', body)

    scored = []
    score_cache: dict[str, int] = {}
    for tag, threshold, keywords in RIDI_TAG_RULES:
        score = ridi_rule_score(compact, keywords)
        score_cache[tag] = score
        if score >= threshold * score_ratio:
            scored.append((score, tag))

    tag_set = {tag for _, tag in scored}
    non_modern = {'실존역사물', '가상시대물', '판타지물', '동양풍', '서양풍', '무협물', '헌터물'}
    if '현대물' in tag_set and tag_set & non_modern:
        scored = [(s, t) for s, t in scored if t != '현대물']
        tag_set.discard('현대물')

    if '캠퍼스물' in tag_set and '학원물' in tag_set:
        if score_cache.get('캠퍼스물', 0) >= score_cache.get('학원물', 0):
            scored = [(s, t) for s, t in scored if t != '학원물']
        else:
            scored = [(s, t) for s, t in scored if t != '캠퍼스물']

    scored.sort(key=lambda x: x[0], reverse=True)
    return normalize_ridi_tags(tag for _, tag in scored[:limit])


def is_pairing_candidate(tag: str) -> bool:
    return (
        bool(_PAIRING_RE.match(tag))
        and not canonical_ridi_tag(tag)
        and tag.casefold() not in _PAIRING_NONWORD
    )


# ── 태그 보강 ─────────────────────────────────────────────────────────────────

def _merge_pairing_tags(item: dict, raw_platform_tags: list[str]) -> None:
    """Merge newly detected pairing-candidate platform tags into the
    item's existing `pairing` list (case-insensitive dedup), and default
    `fandom` to '' if absent. Mutates item in place."""
    new_pairing = [t for t in raw_platform_tags if is_pairing_candidate(t)]
    existing_pairing = normalize_tags(item.get('pairing') or [])
    seen_pairing = {t.casefold() for t in existing_pairing}
    for t in new_pairing:
        if t.casefold() not in seen_pairing:
            existing_pairing.append(t)
            seen_pairing.add(t.casefold())
    item['pairing'] = existing_pairing
    item.setdefault('fandom', '')


def _collect_certain_tags(item: dict, raw_platform_tags: list[str]) -> list[str]:
    """Platform tags (e.g. Postype hashtags) are author-confirmed —
    preserve them all. Add RIDI genre classifications and certain
    metadata-keyword tags on top; don't use normalize_ridi_tags as a filter."""
    certain = list(raw_platform_tags)
    certain += list(normalize_ridi_tags(item.get('tags')))
    certain += certain_tags_from_item(item)
    return normalize_tags(certain)


def _filter_existing_candidate_tags(item: dict, certain_keys: set[str]) -> list[str]:
    return [
        tag for tag in normalize_tags(item.get('candidate_tags') or [])
        if tag.casefold() not in certain_keys
    ]


def _collect_body_candidate_tags(
    item: dict, certain_keys: set[str], existing_keys: set[str], tag_limit: int, tag_ratio: float,
) -> list[str]:
    return [
        tag for tag in ridi_tags_from_body(
            item.get('body') or '', limit=tag_limit, score_ratio=tag_ratio
        )
        if tag.casefold() not in certain_keys and tag.casefold() not in existing_keys
    ]


def _meta_block_words(item: dict) -> set[str]:
    """Author/title values (case-folded) that tags must not match, so a
    work's own author or title never masquerades as a genre/candidate tag.
    'Unknown'/'unknown' is excluded here, though note that tag equal to
    "unknown" can never reach this filter anyway -- core/tags.py's own
    normalize_tag() blocklist already strips it earlier, upstream of this
    function entirely (see tests/test_enrich_item_tags.py's module docstring)."""
    return {
        v.casefold() for v in [
            str(item.get('author') or ''),
            str(item.get('title') or ''),
        ]
        if v.strip() and v.strip().casefold() not in ('Unknown', 'unknown')
    }


def _strip_meta_block(tags: list[str], meta_block: set[str]) -> list[str]:
    return [t for t in tags if t.casefold() not in meta_block]


def enrich_item_tags(item: dict) -> dict:
    settings = load_settings()
    tag_limit = max(1, int(settings.get('candidate_tag_limit') or 5))
    tag_ratio = float(settings.get('candidate_tag_score_ratio') or 1.5)

    raw_platform_tags = normalize_tags(item.get('tags') or [])
    _merge_pairing_tags(item, raw_platform_tags)

    certain = _collect_certain_tags(item, raw_platform_tags)
    certain_keys = {tag.casefold() for tag in certain}

    existing = _filter_existing_candidate_tags(item, certain_keys)
    existing_keys = {tag.casefold() for tag in existing}

    body_tags = _collect_body_candidate_tags(item, certain_keys, existing_keys, tag_limit, tag_ratio)

    meta_block = _meta_block_words(item)
    if meta_block:
        certain = _strip_meta_block(certain, meta_block)
        existing = _strip_meta_block(existing, meta_block)
        body_tags = _strip_meta_block(body_tags, meta_block)

    item['tags'] = certain
    item['candidate_tags'] = normalize_tags(existing + body_tags)[:tag_limit]
    return item


def enrich_items_tags(items: list) -> list:
    for item in items or []:
        enrich_item_tags(item)
    return items


# ── 태그 메모리 ──────────────────────────────────────────────────────────────

def load_tag_memory() -> dict:
    if not TAG_MEMORY_FILE.exists():
        return {'authors': {}, 'global': {}}
    try:
        data = json.loads(TAG_MEMORY_FILE.read_text(encoding='utf-8'))
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault('authors', {})
    data.setdefault('global', {})
    return data


def save_tag_memory(data: dict) -> None:
    try:
        tmp = TAG_MEMORY_FILE.with_suffix(TAG_MEMORY_FILE.suffix + '.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        tmp.replace(TAG_MEMORY_FILE)
    except Exception:
        pass


def candidate_keywords_from_item(item: dict) -> list[str]:
    candidates = list(normalize_ridi_tags(item.get('tags')))
    candidates += list(normalize_ridi_tags(item.get('candidate_tags')))
    return normalize_ridi_tags(candidates)


def bump_tag_memory_bucket(bucket: dict, tags, source_url: str = '') -> None:
    now = time.strftime('%Y-%m-%d')
    for tag in normalize_tags(tags):
        entry = bucket.setdefault(tag, {'count': 0, 'last_seen': '', 'sources': []})
        entry['count'] = int(entry.get('count') or 0) + 1
        entry['last_seen'] = now
        if source_url:
            sources = entry.setdefault('sources', [])
            if source_url not in sources:
                sources.append(source_url)
            del sources[5:]


def update_tag_memory_for_items(items: list) -> None:
    if not items:
        return
    memory = load_tag_memory()
    global_bucket = memory.setdefault('global', {})
    authors = memory.setdefault('authors', {})

    _LEGACY_UNKNOWN = {'Unknown', '작가미상', 'unknown'}
    for item in items:
        tags = candidate_keywords_from_item(item)
        if not tags:
            continue
        source_url = item.get('url') or item.get('source_url') or ''
        bump_tag_memory_bucket(global_bucket, tags, source_url=source_url)
        author = str(item.get('author') or '').strip()
        if author and author not in _LEGACY_UNKNOWN:
            author_bucket = authors.setdefault(author, {})
            bump_tag_memory_bucket(author_bucket, tags, source_url=source_url)

    save_tag_memory(memory)

