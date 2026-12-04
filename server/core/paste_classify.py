"""
붙여넣기 텍스트 분류/파싱 모듈.

Twitter/X 페이지에서 Ctrl+A → Ctrl+C 한 raw text를 tweet 목록으로 변환한다.
"""

import re


# ── 노이즈 판별 ───────────────────────────────────────────────────────────────

_NOISE_EXACT = frozenset([
    'to view keyboard shortcuts, press question mark',
    'view keyboard shortcuts',
    'see new posts',
    'post your reply',
    'everyone can reply',
    'relevant people',
    'trending now',
    "what's happening",
    'follow',
    'conversation',
    'post',
    'show more',
    'reply',
    'bookmark',
    'share',
    'like',
])

_NOISE_PREFIX = (
    'trending in',
    'terms of service',
    'privacy policy',
    'cookie policy',
    'accessibility',
    'ads info',
    '© 2',
    'http',
    'https',
)


def _is_noise(line: str) -> bool:
    l = line.strip().lower()
    if l in _NOISE_EXACT:
        return True
    for p in _NOISE_PREFIX:
        if l.startswith(p):
            return True
    return False


def _is_stat(line: str) -> bool:
    """참여 수치 줄: 순수 숫자 또는 N.NK 형태"""
    return bool(re.match(r'^\d+(\.\d+)?[KMkmb]?$', line.strip()))


# ── Twitter 페이지 텍스트 파서 ─────────────────────────────────────────────────

def parse_twitter_page_text(raw: str, url: str = '') -> dict | None:
    """
    Twitter/X 페이지 전체 복사 텍스트를 파싱한다.

    패턴:
        {display_name}
        @{handle}
        ·
        {date}
        {tweet body ...}
        {stat}  (숫자, N.NK)
        {stat}
        ...
        (반복)

    반환: {author, display_name, title, url, tweets, total, is_complete}
    실패 시 None.
    """
    lines = raw.replace('\r\n', '\n').replace('\r', '\n').split('\n')

    # 작성자 핸들 확인 (URL 우선, 없으면 텍스트에서 첫 @handle)
    author = ''
    if url:
        m = re.search(r'(?:twitter|x)\.com/([^/?#]+)/status/', url)
        if m:
            author = m.group(1).lower()
    if not author:
        for line in lines:
            m = re.match(r'^@(\w+)$', line.strip())
            if m:
                author = m.group(1).lower()
                break
    if not author:
        return None

    hp = re.escape(author)

    # tweet 블록 시작 위치 탐색: @handle 줄 다음이 · 인 경우
    tweet_starts = []
    for i, line in enumerate(lines):
        if re.match(rf'^@{hp}$', line.strip(), re.I):
            if i + 1 < len(lines) and lines[i + 1].strip() == '·':
                tweet_starts.append(i)

    if not tweet_starts:
        return None

    # 표시이름: 첫 @handle 앞 비어있지 않은 줄
    display_name = ''
    for di in range(tweet_starts[0] - 1, -1, -1):
        c = lines[di].strip()
        if c and not _is_noise(lines[di]):
            display_name = c
            break

    # tweet 블록별 파싱
    tweets: list[dict] = []
    for idx, start in enumerate(tweet_starts):
        end = tweet_starts[idx + 1] - 1 if idx + 1 < len(tweet_starts) else len(lines)

        # start   = @handle
        # start+1 = ·
        # start+2 = date
        # start+3~ = 본문
        if start + 2 >= len(lines):
            continue

        date_line = lines[start + 2].strip()
        content_lines = list(lines[start + 3: end])

        # 끝부분 stat / noise / 빈 줄 제거
        while content_lines:
            last = content_lines[-1].strip()
            if _is_stat(last) or _is_noise(content_lines[-1]) or not last:
                content_lines.pop()
            else:
                break

        # 본문 중간 노이즈 줄 제거
        content_lines = [l for l in content_lines if not _is_noise(l)]

        text = '\n'.join(l.rstrip() for l in content_lines).strip()
        if text:
            tweets.append({
                'num': len(tweets) + 1,
                'text': text,
                'images': [],
                'date': date_line,
            })

    if not tweets:
        return None

    title = str(tweets[0]['text']).replace('\n', ' ')[:8].strip() or '썰'

    return {
        'author': author,
        'display_name': display_name,
        'title': title,
        'url': url,
        'tweets': tweets,
        'total': len(tweets),
        'is_complete': True,
    }
