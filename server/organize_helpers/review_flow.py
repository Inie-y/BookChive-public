"""Upkeep of raw/ files, split out of organize.py: fix-unknown (interactively fix a bad author / title), re-queue (send a
file's source URL back to links.txt for a re-crawl) and prune-unpurchased, with its unpurchased-payment-UI detector
(_is_unpurchased_body and its regex chain). File I/O plus its own interactive logic, no CLI dispatch here.
"""
import re as _re
from pathlib import Path

from core.file_inventory import text_files
from core.output import backup_existing_file
from core.settings import LINKS_PLAIN, RAW_DIR
from core.utils import read_text_safely

from organize_helpers.structure import _fix_meta_in_file


_DOMAIN_IN_TITLE = _re.compile(
    r'[a-zA-Z0-9][\w.-]*\.(?:postype\.com|tistory\.com|blogspot\.com|naver\.com|daum\.net|wordpress\.com)[^\s]*\s*\|?\s*$',
    _re.IGNORECASE,
)
_BAD_TITLE_PREFIX = _re.compile(r'^\d+\.\s')


def _scan_fix_candidates():
    """수정이 필요한 output 파일 목록을 반환한다: [(Path, author, title), ...]"""
    out = Path(RAW_DIR)
    if not out.exists():
        return []
    candidates = []
    for p in text_files(out):
        try:
            text = p.read_text(encoding='utf-8', errors='ignore')
        except Exception:
            continue
        author_m = _re.search(r'(?m)^author: "([^"]*)"', text)
        title_m  = _re.search(r'(?m)^title: "([^"]*)"', text)
        author = author_m.group(1) if author_m else ''
        title  = title_m.group(1)  if title_m  else ''
        is_unknown     = author.strip().lower() in ('unknown', '')
        is_bad_title   = bool(_BAD_TITLE_PREFIX.match(title.strip()))
        is_dirty_title = bool(_DOMAIN_IN_TITLE.search(title))
        if is_unknown or is_bad_title or is_dirty_title:
            candidates.append((p, author, title))
    return candidates


def run_fix_unknown():
    """Unknown/오류 파일을 대화식으로 작가·제목 수정."""
    candidates = _scan_fix_candidates()
    if not candidates:
        print('  수정이 필요한 파일이 없습니다.')
        return

    print(f'  수정 대상: {len(candidates)}개 파일')
    print('  작가/제목 입력 후 Enter. 건너뛰려면 그냥 Enter.\n')
    changed = skipped = 0

    for i, (p, cur_author, cur_title) in enumerate(candidates, 1):
        auto_title = _DOMAIN_IN_TITLE.sub('', cur_title).strip()
        auto_title = _BAD_TITLE_PREFIX.sub('', auto_title).strip() or cur_title
        print(f'  [{i}/{len(candidates)}] {p.name}')
        print(f'    작가: {cur_author or "(없음)"}  |  제목: {cur_title[:60]}')

        try:
            new_author = input(f'    새 작가명 (엔터={cur_author or "유지"}): ').strip()
            new_title  = input(f'    새 제목 (엔터={auto_title[:50]}): ').strip()
        except (KeyboardInterrupt, EOFError):
            print('\n  중단됨')
            break

        final_author = new_author or cur_author or 'Unknown'
        final_title  = new_title  or auto_title

        if final_author == cur_author and final_title == cur_title:
            skipped += 1
            print('    → 건너뜀\n')
            continue

        if _fix_meta_in_file(p, final_author, final_title):
            changed += 1
        else:
            skipped += 1
        print()

    print(f'  완료: {changed}개 수정 / {skipped}개 건너뜀')


# 포스타입 미구매 결제 UI 노이즈를 통째로 제거하는 패턴.
# 주의: ** 텍스트/표 패턴은 ** 로 시작하므로 앞에 \*{0,2} 접두사를 붙이지 않는다.
#       구매하기·여러 회차는 뒤에 ** 잔여물이 붙을 수 있으므로 \*{0,2} 접미사를 붙인다.
_UNPURCHASED_STRIP_RE = _re.compile(
    r'(?:'
    r'\[(?:image|삽화): https?://\S+\]'                       # 삽화 자리표시자
    r'|\*\* (?:텍스트|Text) \*\*[\d,]+\*\*자 공백 제외'  # 글자 수 (마크다운 볼드)
    r'|(?:텍스트|Text) [\d,]+자 공백 제외'           # 글자 수 (플레인 텍스트)
    r'|\*\* 표 \*\*\d+\*\*개'                       # 표 개수 표시
    r'|[\d,]+ P'                                     # 포인트 가격
    r'|Purchase'                                     # 영문 구매 버튼
    r'|여러 회차 한꺼번에 구매하기\*{0,2}'           # 묶음 구매 버튼 (뒤에 ** 잔여물)
    r'|구매하기\*{0,2}'                              # 구매 버튼 (뒤에 ** 잔여물)
    r')',
)

# 결제 UI 핵심 패턴: 가격표시(N P) 또는 영문 Purchase + 구매하기 조합
# 이 패턴이 있으면 단순 본문 내 '구매하기' 언급과 구별된다.
_PAYMENT_UI_RE = _re.compile(
    r'(?:[\d,]+ P\n(?:Purchase\n)?구매하기|여러 회차 한꺼번에 구매하기|\*\* (?:텍스트|Text) \*\*[\d,]+\*\*자 공백 제외)',
)


def _chars_after_last_buy_button(body: str) -> int:
    """본문에서 마지막 '구매하기' 이후 비공백 문자 수를 반환한다."""
    idx = body.rfind('구매하기')
    if idx == -1:
        return 0
    after = body[idx + len('구매하기'):]
    return len(_re.sub(r'\s+', '', after))


def _is_unpurchased_body(body: str) -> bool:
    """본문이 미구매 포스트의 결제 UI 텍스트를 포함하는지 판별한다.

    두 가지 경로로 감지한다:
    1. 결제 UI 핵심 패턴 존재 + 마지막 구매하기 이후 내용 < 300자 (프리뷰 포함 케이스)
    2. 구매하기 포함 + 노이즈 전부 제거 후 내용 < 100자 (결제 UI만 있는 케이스)
    """
    has_buy = '구매하기' in body
    has_purchase = 'Purchase' in body
    if not has_buy and not has_purchase:
        return False

    # 경로 1: 결제 UI 핵심 마커 + 마지막 구매버튼 이후 내용 없음
    if _PAYMENT_UI_RE.search(body):
        if _chars_after_last_buy_button(body) < 300:
            return True

    # 경로 2: 영문 Purchase 버튼 + 노이즈 제거 후 잔여 < 100자
    if has_purchase:
        cleaned = _UNPURCHASED_STRIP_RE.sub('', body)
        if len(cleaned.strip()) < 100:
            return True

    # 경로 3: 구매하기 + 노이즈 제거 후 잔여 < 100자 (한글 UI 단순 케이스)
    if has_buy:
        cleaned = _UNPURCHASED_STRIP_RE.sub('', body)
        if len(cleaned.strip()) < 100:
            return True

    return False


def run_re_queue(filenames: list | None = None, *, postype_only: bool = False, dry_run: bool = False) -> str:
    """
    output/ 파일의 YAML source: URL을 읽어 links.txt에 재투입한다.
    파일은 백업 후 output/에서 삭제. 이후 크롤 실행하면 새로 추출·덮어쓰기된다.

    python organize.py re-queue "[작가] 제목.txt"   # 특정 파일
    python organize.py re-queue --postype           # 포스타입 전체
    python organize.py re-queue --dry [...]         # 미리보기만
    """
    YAML_RE      = _re.compile(r'^---\s*\n(.*?)\n---\s*\n', _re.DOTALL)
    # 신 포맷(text-archive-v1): source.url 블록
    NEW_URL_RE   = _re.compile(r'^\s+url:\s*"?([^"\n]+)"?\s*$', _re.MULTILINE)
    # 구 포맷: 본문의 링크: URL 줄
    OLD_URL_RE   = _re.compile(r'^(?:Link|링크):\s*(\S+)', _re.MULTILINE)
    PLATFORM_RE  = _re.compile(r'platform:\s*"?([^"\n]+)"?', _re.MULTILINE)

    def _extract_url(text: str) -> str:
        """YAML source.url (신 포맷) → 본문 링크: (구 포맷) 순으로 URL 추출."""
        m = YAML_RE.match(text)
        if m:
            yaml_block = m.group(1)
            # 신 포맷: source: 블록 안에 url:
            if 'source:' in yaml_block:
                um = NEW_URL_RE.search(yaml_block)
                if um and um.group(1).startswith('http'):
                    return um.group(1).strip()
        # 구 포맷: 본문에 링크: URL
        lm = OLD_URL_RE.search(text)
        return lm.group(1).strip() if lm else ''

    def _is_postype(text: str) -> bool:
        m = YAML_RE.match(text)
        if m:
            yaml_block = m.group(1)
            pm = PLATFORM_RE.search(yaml_block)
            if pm:
                return 'postype' in pm.group(1).lower()
        return 'postype' in text[:600].lower()

    # 대상 파일 결정
    if postype_only:
        targets = []
        for p in text_files(RAW_DIR):
            text = read_text_safely(p) or ''
            if _is_postype(text):
                targets.append(p)
    elif filenames:
        targets = []
        for name in filenames:
            p = RAW_DIR / Path(name).name
            if p.exists():
                targets.append(p)
            else:
                print(f'  [경고] 파일 없음: {name}')
    else:
        return '파일명을 지정하거나 --postype 플래그를 사용하세요.\n사용법: python organize.py re-queue "[작가] 제목.txt"'

    if not targets:
        return '재큐 대상 파일 없음.'

    # source URL 추출
    queued_urls, skipped = [], []
    for p in targets:
        text = read_text_safely(p) or ''
        url = _extract_url(text)
        if not url.startswith('http'):
            skipped.append(p.name); continue
        queued_urls.append((p, url))

    if not queued_urls:
        return f'source URL을 찾을 수 없음 (건너뜀 {len(skipped)}개)'

    if dry_run:
        lines = [f'재큐 대상 {len(queued_urls)}개 (dry run):']
        for p, url in queued_urls[:20]:
            lines.append(f'  {p.name[:45]}  →  {url[:55]}')
        if len(queued_urls) > 20:
            lines.append(f'  ... 외 {len(queued_urls) - 20}개')
        return '\n'.join(lines)

    # 실제 실행: 백업 삭제 + links.txt 추가
    existing_links: set = set()
    if LINKS_PLAIN.exists():
        existing_links = {l.strip() for l in LINKS_PLAIN.read_text(encoding='utf-8').splitlines() if l.strip()}

    new_urls, backed_up = [], []
    for p, url in queued_urls:
        backup_existing_file(p)
        p.unlink(missing_ok=True)
        backed_up.append(p.name)
        if url not in existing_links:
            new_urls.append(url)
            existing_links.add(url)

    if new_urls:
        with LINKS_PLAIN.open('a', encoding='utf-8') as f:
            for url in new_urls:
                f.write(url + '\n')

    lines = [
        f'백업·삭제: {len(backed_up)}개',
        f'links.txt 추가: {len(new_urls)}개 URL',
    ]
    if skipped:
        lines.append(f'source URL 없어 건너뜀: {len(skipped)}개')
    lines.append('→ UI에서 [links.txt 실행] 또는 python app.py 로 재추출하세요.')
    return '\n'.join(lines)
