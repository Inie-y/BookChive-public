"""
URL 판별 유틸리티 — 사이트별 어댑터보다 낮은 레이어.

의존성: re, urllib.parse만 사용. core 내 다른 모듈은 import하지 않는다.
이 파일을 낮은 레이어에 두면 dc / postype / joara / general_web 어느 쪽에서도
순환 없이 import할 수 있다.
"""

import re
from urllib.parse import urlparse


# ─── 디시인사이드 ──────────────────────────────────────────────────────────────

def is_dc_url(url: str) -> bool:
    return 'dcinside.com' in url or 'gall.dcinside.com' in url or 'm.dcinside.com' in url


# ─── 포스타입 ─────────────────────────────────────────────────────────────────

def is_postype_url(url: str) -> bool:
    parsed = urlparse(str(url or ''))
    host = parsed.netloc.casefold()
    return 'postype.com' in host or host.endswith('posty.pe')


def is_postype_short_url(url: str) -> bool:
    parsed = urlparse(str(url or ''))
    return parsed.netloc.casefold().endswith('posty.pe')


def postype_path_without_locale(path: str) -> str:
    """Return a Postype path with an optional leading locale segment removed."""
    path = str(path or '')
    match = re.match(r'^/([a-z]{2})(?=/)', path, flags=re.IGNORECASE)
    if match:
        return path[match.end():] or '/'
    return path


def is_postype_post_url(url: str) -> bool:
    parsed = urlparse(str(url or ''))
    return (
        'postype.com' in parsed.netloc
        and bool(re.match(r'^/(?:%40|@)?[^/?#]+/post/\d+/?$', postype_path_without_locale(parsed.path), flags=re.IGNORECASE))
    )


def is_postype_channel_url(url: str) -> bool:
    parsed = urlparse(str(url or ''))
    if 'postype.com' not in parsed.netloc:
        return False
    if '/post/' in parsed.path or '/series/' in parsed.path:
        return False
    path = postype_path_without_locale(parsed.path)
    # /@username or /username
    if re.match(r'^/(?:%40|@)?[^/?#]+/?$', path, flags=re.IGNORECASE):
        return True
    # /profile/@username (alternate Postype profile URL format)
    if re.match(r'^/profile/(?:%40|@)?[^/?#]+/?$', path, flags=re.IGNORECASE):
        return True
    return False


def is_postype_series_url(url: str) -> bool:
    parsed = urlparse(str(url or ''))
    return (
        'postype.com' in parsed.netloc
        and bool(re.match(r'^/(?:%40|@)?[^/?#]+/series/\d+/?$', postype_path_without_locale(parsed.path), flags=re.IGNORECASE))
    )


# ─── 조아라 ───────────────────────────────────────────────────────────────────

def is_joara_url(url: str) -> bool:
    parsed = urlparse(str(url or ''))
    return parsed.netloc.casefold().endswith('joara.com')


def is_joara_book_url(url: str) -> bool:
    """A book page: /book/<id>, or a legacy / other page that carries the book in ?book_code= / ?bookCode=
    (the chapter viewer is its own kind -- see is_joara_viewer_url)."""
    parsed = urlparse(str(url or ''))
    if not is_joara_url(url) or is_joara_viewer_url(url):
        return False
    if re.search(r'/book/\d+', parsed.path):
        return True
    query = parsed.query.casefold()
    return bool(re.search(r'(?:^|&)book_?code=\d+', query))


def is_joara_viewer_url(url: str) -> bool:
    parsed = urlparse(str(url or ''))
    return is_joara_url(url) and parsed.path.rstrip('/') == '/viewer'


# ─── 레진코믹스 ──────────────────────────────────────────────────────────────

def is_lezhin_url(url: str) -> bool:
    return 'lezhin.com' in urlparse(str(url or '')).netloc.casefold()


# ─── Twitter / X ─────────────────────────────────────────────────────────────

def is_twitter_url(url: str) -> bool:
    host = urlparse(str(url or '')).netloc.casefold().removeprefix('www.')
    return host in ('twitter.com', 'x.com')


def normalize_twitter_url(url: str) -> str:
    """X Article links (x.com/user/article/ID) share their ID with the status page; use /status/ID."""
    return re.sub(r'(?<=/)article/(\d+)', r'status/\1', str(url or ''), count=1) if is_twitter_url(url) else str(url or '')


def is_twitter_thread_url(url: str) -> bool:
    return is_twitter_url(url) and bool(re.search(r'/status/\d+', normalize_twitter_url(url)))


def is_twitter_profile_url(url: str) -> bool:
    """Return True for x.com/someuser or twitter.com/someuser (profile / timeline).

    Excludes: /status/ links, internal routes (/i/, /home, /explore, /settings, /messages).
    """
    if not is_twitter_url(url) or is_twitter_thread_url(url):
        return False
    path = urlparse(str(url or '')).path.rstrip('/')
    # Allow bare profile or timeline variants
    m = re.fullmatch(r'/([A-Za-z0-9_]{1,50})(?:/with_replies|/media)?', path)
    if not m:
        return False
    handle = m.group(1).lower()
    # Exclude X internal routes
    _INTERNAL = {'i', 'home', 'explore', 'settings', 'messages', 'notifications',
                 'bookmarks', 'lists', 'communities', 'search', 'login', 'logout'}
    return handle not in _INTERNAL


# ─── 카쿠요무 ────────────────────────────────────────────────────────────────

def is_kakuyomu_url(url: str) -> bool:
    return 'kakuyomu.jp' in urlparse(str(url or '')).netloc.casefold()


def is_kakuyomu_episode_url(url: str) -> bool:
    parsed = urlparse(str(url or ''))
    return is_kakuyomu_url(url) and bool(
        re.match(r'^/works/\d+/episodes/\d+/?$', parsed.path)
    )


def is_kakuyomu_work_url(url: str) -> bool:
    parsed = urlparse(str(url or ''))
    return is_kakuyomu_url(url) and bool(
        re.match(r'^/works/\d+/?$', parsed.path)
    )


# ─── 일반 웹 ──────────────────────────────────────────────────────────────────

def is_asianfanfics_url(url: str) -> bool:
    return 'asianfanfics.com' in urlparse(str(url or '')).netloc.casefold()


def is_general_web_url(url: str) -> bool:
    parsed = urlparse(str(url or ''))
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        return False
    return not (
        is_dc_url(url) or is_postype_url(url) or is_joara_url(url)
        or is_twitter_url(url) or is_kakuyomu_url(url) or is_asianfanfics_url(url)
    )
