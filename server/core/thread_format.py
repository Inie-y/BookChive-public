"""
Twitter 썰타래 파일 포맷 작성/파싱.
확장자: .thread.txt
"""
import re
from pathlib import Path
from datetime import date as _date

from core import thread_quote, thread_translation
from core.thread_existing import thread_progress
from core.thread_front_matter import REGENERATED_KEYS, carried_front_matter_lines
from core.thread_tweet_stats import (
    LONG_NAMES, clean_tweet_stats, merge_tweet_stats, parse_tweet_stats, stats_yaml_lines,
)


# ── 파일명 생성 ────────────────────────────────────────────────────────────────

_SAFE_RE = re.compile(r'[\\/:*?"<>|]')

_WRAPPING_QUOTE_CHARS = '"\'“”‘’'


def clean_thread_display_name(raw: str) -> str:
    """Strip a wrapping pair of decorative/YAML-delimiter quote characters
    from a Twitter display name.

    Some display names are genuinely written with quotes as styling (e.g.
    '"닉네임"'), and the thread-file header parser used across mobile_reader.py/
    api/library_cache.py/core/library_search.py returns that text as-is
    (it's a lightweight line parser, not a real YAML unquoter) — so the raw
    wrapping quotes leaked into title/author display. Only strips a matching
    pair from both ends, not quotes appearing mid-string.
    """
    name = str(raw or '').strip()
    while len(name) >= 2 and name[0] in _WRAPPING_QUOTE_CHARS and name[-1] in _WRAPPING_QUOTE_CHARS:
        name = name[1:-1].strip()
    return name


def thread_collection_title(display_name: str) -> str:
    """Build the "{name} 썰타래" collection title, quote-stripped.

    Single source for this template — it used to be duplicated inline in
    mobile_reader.py (x2), api/library_cache.py, and core/library_search.py,
    each with its own (inconsistent, sometimes missing) quote handling.
    """
    return f'{clean_thread_display_name(display_name)} 썰타래'


_MEDIA_MARKER_RE = re.compile(r'\[(?:image|gif|gallery|quote-tweet|삽화|움짤|갤러리):[^\]]*\]')


def thread_first_card_excerpt(text: str, max_chars: int = 4000) -> str:
    """Full preview text from the first tweet card of a thread file.

    max_chars is a safety cap against pathological/corrupted data, not a
    real limit — real tweet text (even long-form X posts) should never
    reach it, so in practice this returns the whole first card as-is (the
    user explicitly asked for the full first card, not a one-line teaser,
    after seeing a multi-paragraph dialogue tweet get chopped to one
    sentence). Pass a smaller max_chars explicitly if a real teaser is ever
    needed elsewhere.

    Reuses mobile_reader._parse_thread_txt (already handles both the old
    "━━ N ━━" and new blank-line-separated tweet block formats) instead of
    re-deriving the block-splitting regex here — that parser is the one the
    reader itself uses, so "first card" here always matches what a user
    would see as tweet #1 in ThreadReader.
    """
    from mobile_reader import _parse_thread_txt

    chapters = _parse_thread_txt(str(text or ''), limit=1)
    if not chapters:
        return ''
    raw = _MEDIA_MARKER_RE.sub('', chapters[0].body or '')
    # Collapse whitespace WITHIN each paragraph but keep paragraph breaks —
    # dialogue-style tweets (a common shape) use blank lines between turns,
    # and squashing those into one run-on line reads worse than the real
    # tweet even once truncation is fixed.
    paragraphs = [' '.join(p.split()) for p in raw.split('\n\n')]
    body = '\n\n'.join(p for p in paragraphs if p)
    if not body:
        return ''
    if len(body) <= max_chars:
        return body
    return body[:max_chars].rsplit(' ', 1)[0].rstrip() + '...'


_GALLERY_MARKER_RE = re.compile(r'\[(?:gallery|갤러리):\s*([^\]]*)\]')
_SINGLE_GIF_MARKER_RE = re.compile(r'\[(?:gif|움짤):\s*([^\]]*)\]')
_SINGLE_IMAGE_MARKER_RE = re.compile(r'\[(?:image|삽화):\s*([^\]]*)\]')


def thread_first_card_media(text: str, max_images: int = 3) -> list[str]:
    """Media URL(s) attached to the first tweet card of a thread file.

    Mirrors thread_first_card_excerpt()'s "first card" selection but pulls
    the image/gif marker(s) _parse_tweet_block() appends after the text
    instead of stripping them — matches the marker vocabulary that function
    writes: single [image: url], single [gif: poster|src] (poster only, no
    video src — this is a static list-card thumbnail, not a player), or
    [gallery: url||url] for 2+ images (already poster-only for any gifs).
    """
    from mobile_reader import _parse_thread_txt

    chapters = _parse_thread_txt(str(text or ''), limit=1)
    if not chapters:
        return []
    body = chapters[0].body or ''

    m = _GALLERY_MARKER_RE.search(body)
    if m:
        return [u.strip() for u in m.group(1).split('||') if u.strip()][:max_images]
    m = _SINGLE_GIF_MARKER_RE.search(body)
    if m:
        poster = m.group(1).split('|', 1)[0].strip()
        return [poster] if poster else []
    m = _SINGLE_IMAGE_MARKER_RE.search(body)
    if m:
        url = m.group(1).strip()
        return [url] if url else []
    return []


def safe_thread_filename(author: str, title: str) -> str:
    a = _SAFE_RE.sub('', author.strip()) or 'Unknown'
    t = _SAFE_RE.sub('', title.strip()) or '썰'
    t = t[:60].strip()
    return f'[{a}] {t}.thread.txt'


# ── 파일 포맷 상수 ─────────────────────────────────────────────────────────────

_DIVIDER = '═' * 80

_TWITTER_IMAGE_DOMAINS = frozenset({'pbs.twimg.com', 'ton.twitter.com', 'video.twimg.com'})


def _is_safe_twitter_image(url: str) -> bool:
    """Twitter CDN 도메인에서 온 이미지 URL인지 확인한다."""
    try:
        from urllib.parse import urlparse as _up
        host = _up(url or '').netloc.casefold().removeprefix('www.')
        return host in _TWITTER_IMAGE_DOMAINS
    except Exception:
        return False


def _is_saved_media(path: str) -> bool:
    """A picture or clip already downloaded beside the thread file ("images/<thread>/<name>")."""
    return str(path or '').startswith('images/') and '..' not in path


def _usable_media(url: str) -> bool:
    return _is_saved_media(url) or _is_safe_twitter_image(url)


def _tweet_block(num: int, text: str, images: list, date: str = '', tweet_id: str = '', translation: dict | None = None,
                 quote: dict | None = None) -> str:
    """images: list of str URL or dict {type, src, poster}
    순서: 헤더 → 본문 텍스트 → 미디어 (텍스트가 항상 이미지 위에 위치)
    """
    parts = [f'━━ {int(num or 0)} ━━']
    if tweet_id:
        parts.append(f'[tweet_id: {tweet_id}]')
    if date:
        parts.append(f'[date: {date}]')

    # 텍스트 먼저
    safe_images: list[dict | str] = []
    for img in (images or []):
        if isinstance(img, dict):
            src = img.get('src', '')
            poster = img.get('poster', '')
            if src and _usable_media(src):
                safe_images.append(img)
            elif poster and _usable_media(poster):
                safe_images.append(img)
        elif isinstance(img, str) and _usable_media(img):
            safe_images.append(img)

    body = text.strip() if text else ''
    if body:
        parts.append(body)
    parts.extend(thread_translation.block_lines(translation))
    if (quoted := thread_quote.clean(quote)):
        parts.append(thread_quote.marker(quoted))

    # 미디어는 텍스트 뒤
    for img in safe_images:
        if isinstance(img, dict):
            itype  = img.get('type', 'image')
            isrc   = img.get('src', '')
            poster = img.get('poster', '')
            if itype in ('gif', 'video') and isrc and _usable_media(isrc):
                poster_part = poster if (poster and _usable_media(poster)) else isrc
                parts.append(f'[gif: {poster_part}|{isrc}]')
            elif isrc and _usable_media(isrc):
                parts.append(f'[image: {isrc}]')
        elif isinstance(img, str) and img and _usable_media(img):
            parts.append(f'[image: {img}]')

    return '\n'.join(parts)


# ── 썰타래 파일 쓰기 ───────────────────────────────────────────────────────────

def write_thread_file(
    output_dir: Path,
    author: str,
    title: str,
    url: str,
    tweets: list[dict],
    is_complete: bool = True,
    captured_date: str | None = None,
    display_name: str = '',
    root_tweet_id: str = '',
    author_bio: str = '',
    author_avatar: str = '',
    root_stats: dict | None = None,
    extra_front_matter: list[str] | None = None,
) -> Path:
    """
    tweets 형식: [{'num': int, 'tweet_id': str, 'text': str, 'images': [url, ...], 'date': str}]
    반환: 저장된 파일 경로

    file_id = tw_{root_tweet_id} (root_tweet_id 없으면 파일명 기반 fallback)
    """
    # root_tweet_id 결정: 명시 > 첫 트윗 tweet_id > fallback
    if not root_tweet_id and tweets:
        root_tweet_id = tweets[0].get('tweet_id', '')

    if root_tweet_id:
        file_id = f'tw_{root_tweet_id}'
        filename = f'{file_id}.thread.txt'
    else:
        filename = safe_thread_filename(author, title)
        file_id = filename.replace('.thread.txt', '').replace('.txt', '')

    path = output_dir / filename
    today = captured_date or _date.today().isoformat()
    all_tweet_ids = [tw['tweet_id'] for tw in tweets if tw.get('tweet_id')]

    # Guard against a capture that stopped before every tweet finished
    # rendering (see devlogs/TODO.md [Bug] 스레드 캡처 완료 플래그, 2026-07-31
    # repro: raw/tw_2000000000000000001.thread.txt -- tweet_ids all recorded
    # but 4 of 5 tweets had neither text nor images). The check
    # lives here, the one writer every capture and crawl goes through, rather than trusting the caller.
    # Only ever downgrades true->false, never the reverse -- a
    # caller that already knows it's incomplete stays incomplete. An
    # image-only tweet (no text) is legitimate content, not empty.
    has_empty_tweet = any(
        not str(tw.get('text') or '').strip() and not (tw.get('images') or []) and not tw.get('quote')
        for tw in tweets
    )
    is_complete = is_complete and not has_empty_tweet

    # author = @handle (machine id), display_name = human name
    # New schema: author = display name, author_handle = @handle
    display_author = display_name or author  # prefer human name for display
    author_handle  = author                  # @handle is the machine identifier

    # YAML 헤더 (raw 파일 포맷과 통일)
    yaml_lines = [
        '---',
        f'file_id: "{file_id}"',
        f'root_tweet_id: "{root_tweet_id}"',
        f'title: "{title}"',
        f'author: "{display_author}"',
        f'author_handle: "{author_handle}"',
        f'author_url: "https://x.com/{author_handle}"',
        f'display_name: "{display_author}"',  # kept for old parsers
    ]
    if author_bio:
        yaml_lines.append(f'author_bio: "{author_bio}"')
    if author_avatar:
        yaml_lines.append(f'author_avatar: "{author_avatar}"')
    yaml_lines += [
        f'source: "{url}"',
        f'crawl_version: 1',
        f'tweet_ids: [{", ".join(all_tweet_ids)}]',
    ]
    if root_stats and isinstance(root_stats, dict):
        yaml_lines.append('stats:')
        if root_stats.get('like_count'):
            yaml_lines.append(f'  root_like_count: {int(root_stats["like_count"])}')
        if root_stats.get('retweet_count'):
            yaml_lines.append(f'  root_retweet_count: {int(root_stats["retweet_count"])}')
        if root_stats.get('reply_count'):
            yaml_lines.append(f'  root_reply_count: {int(root_stats["reply_count"])}')
        if root_stats.get('view_count'):
            yaml_lines.append(f'  root_view_count: {int(root_stats["view_count"])}')
    yaml_lines += stats_yaml_lines(tweets)         # every tweet's own numbers (core/thread_tweet_stats.py)
    yaml_lines += extra_front_matter or []         # uuid / fandom / pairing ... of the file being re-captured
    yaml_lines += [
        '---',
        '',
    ]

    body_lines = [
        f'Title: {title}',
        f'Author: {author}',
    ]
    if display_name and display_name != author:
        body_lines.append(f'Display name: {display_name}')
    body_lines += [
        f'Source: {url}',
        f'Date: {today}',
        f'Total tweets: {len(tweets)}',
        f'Complete: {"true" if is_complete else "false"}',
        'Tags:',
        '',
        _DIVIDER,
        '',
    ]

    for tw in tweets:
        block = _tweet_block(
            tw.get('num', 0),
            tw.get('text', ''),
            tw.get('images', []),
            tw.get('date', ''),
            tw.get('tweet_id', ''),
            tw.get('translation'),
            tw.get('quote'),
        )
        body_lines.append(block)
        body_lines.append('')

    path.write_text('\n'.join(yaml_lines + body_lines), encoding='utf-8')
    return path


# ── 캡처된 트윗 → 파일 (온라인/오프라인 공용) ─────────────────────────────────────

def _capture_media_key(url: str) -> str:
    try:
        from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
        u = urlparse(str(url or ''))
        if not u.scheme or not u.netloc:
            return str(url or '')
        q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
             if k.lower() not in {'name', 'format'}]
        return urlunparse((u.scheme, u.netloc.lower(), u.path, '', urlencode(q), ''))
    except Exception:
        return str(url or '')


def _dedupe_capture_media(items: list) -> list:
    poster_keys = {
        _capture_media_key(img.get('poster', ''))
        for img in (items or [])
        if isinstance(img, dict) and img.get('type') in {'gif', 'video'} and img.get('poster')
    }
    result: list = []
    seen: set = set()
    for img in (items or []):
        if not isinstance(img, dict):
            result.append(img)
            continue
        key = _capture_media_key(img.get('src', ''))
        if img.get('type') == 'image' and key in poster_keys:
            continue
        item_key = (img.get('type', 'image'), key, _capture_media_key(img.get('poster', '')))
        if item_key in seen:
            continue
        seen.add(item_key)
        result.append(img)
    return result


def _sanitize_capture_media(raw_images: list) -> list:
    result: list = []
    for img in (raw_images or []):
        if isinstance(img, str):
            if _is_safe_twitter_image(img):
                result.append({'type': 'image', 'src': img, 'poster': ''})
        elif isinstance(img, dict):
            itype  = img.get('type', 'image')
            isrc   = str(img.get('src', ''))
            poster = str(img.get('poster', ''))
            if itype == 'gif' and isrc and _is_safe_twitter_image(isrc):
                result.append({'type': 'gif', 'src': isrc, 'poster': poster})
            elif itype == 'video' and isrc and _is_safe_twitter_image(isrc):
                result.append({'type': 'video', 'src': isrc, 'poster': poster})
            elif isrc and _is_safe_twitter_image(isrc):
                result.append({'type': 'image', 'src': isrc, 'poster': ''})
    return _dedupe_capture_media(result)


def _snowflake_to_iso(tweet_id: str) -> str:
    try:
        ms = (int(tweet_id) >> 22) + 1288834974657
        from datetime import datetime, timezone
        return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    except Exception:
        return ''


def thread_root_published_at(book_id: str) -> str:
    """ISO time a thread was posted, from its "threads:{handle}:{root_id}" id (the root tweet id is a Snowflake).
    "" for any other id shape."""
    book_id = str(book_id or "")
    root_id = book_id.rsplit(":", 1)[-1]
    return _snowflake_to_iso(root_id) if book_id.startswith("threads:") and root_id.isdigit() else ""


def _normalize_capture_author_display(author_handle: str, display_name: str) -> tuple[str, str]:
    author = str(author_handle or '').strip()
    disp = str(display_name or author).strip()
    if author.lower() in ('unknown', '알 수 없음', ''):
        author = ''
    if disp.lower() in ('unknown', '알 수 없음', ''):
        disp = ''
    return author, disp


def _build_new_tweets(tweets_raw: list) -> list[dict]:
    sorted_tweets = sorted(tweets_raw, key=lambda t: int(t.get('tweetId') or '0'))
    return [
        {
            'text': str(t.get('text') or ''),
            'images': _sanitize_capture_media(t.get('images') or []),
            'date': str(t.get('date') or '') or _snowflake_to_iso(str(t.get('tweetId') or '')),
            'tweet_id': str(t.get('tweetId') or ''),
            **({'stats': stats} if (stats := clean_tweet_stats(t.get('stats'))) else {}),
            **({'translation': t['translation']} if isinstance(t.get('translation'), dict) else {}),
            **({'quote': quoted} if (quoted := thread_quote.clean(t.get('quote'))) else {}),
        }
        for t in sorted_tweets
    ]


def _capture_output_path(output_dir: Path, author: str, title: str, root_tweet_id: str) -> Path:
    if root_tweet_id:
        path = output_dir / f'tw_{root_tweet_id}.thread.txt'
        if not path.exists():
            path = output_dir / safe_thread_filename(author, title)
        return path
    return output_dir / safe_thread_filename(author, title)


def _moving(images: list) -> int:
    return sum(1 for img in images if isinstance(img, dict) and img.get('type') in {'gif', 'video'})


def _fuller_media(saved: list, captured: list) -> list:
    """The saved media (already downloaded), unless the new capture has more of them, or a clip where a still was."""
    return captured if (len(captured), _moving(captured)) > (len(saved), _moving(saved)) else saved


def _fuller_quote(saved: dict | None, captured: dict | None) -> dict | None:
    """The newest reading of a quoted post, keeping its pictures already downloaded."""
    if not saved or not captured:
        return captured or saved
    kept = saved.get('images') or []
    return {**captured, 'images': kept} if len(kept) >= len(captured.get('images') or []) and kept else captured


def _merge_tweets_with_existing(existing_path: Path, new_tweets: list[dict]) -> list[dict]:
    """Merge new_tweets into whatever's already at existing_path, by
    tweet_id, taking the longer text and the fuller media separately. Falls
    back to treating the capture as fresh if the existing file doesn't
    exist or can't be parsed (best-effort merge, never a hard failure)."""
    if existing_path.exists():
        try:
            parsed = parse_thread_file(existing_path)
            existing_by_id = {
                tw['tweet_id']: tw
                for tw in parsed.get('tweets', [])
                if tw.get('tweet_id')
            }
            for tw in new_tweets:
                tid = tw.get('tweet_id')
                if not tid:
                    continue
                if tid not in existing_by_id:
                    existing_by_id[tid] = tw
                else:
                    ex = existing_by_id[tid]
                    longer = tw if len(tw.get('text') or '') > len(ex.get('text') or '') else ex
                    winner = {**ex, 'text': longer.get('text') or '', 'date': ex.get('date') or tw.get('date') or '',
                              'images': _fuller_media(ex.get('images') or [], tw.get('images') or [])}
                    if (quote := _fuller_quote(ex.get('quote'), tw.get('quote'))):
                        winner['quote'] = quote
                    translation = tw.get('translation') or ex.get('translation')      # the newest one
                    if translation:
                        winner['translation'] = translation
                    # whichever text wins, the counts are the newest non-zero ones
                    stats = merge_tweet_stats(ex.get('stats'), tw.get('stats'))
                    existing_by_id[tid] = {**winner, **({'stats': stats} if stats else {})}
            merged = sorted(existing_by_id.values(), key=lambda t: int(t.get('tweet_id') or '0'))
            return [dict(tw, num=i + 1) for i, tw in enumerate(merged)]
        except Exception:
            pass
    return [dict(tw, num=i + 1) for i, tw in enumerate(new_tweets)]


MEDIA_THREAD = 'thread-media'


def capture_tweets_to_thread_file(
    tweets_raw: list,
    *,
    output_dir: Path,
    author_handle: str = '',
    display_name: str = '',
    source_url: str = '',
    author_bio: str = '',
    author_avatar: str = '',
    wait_for_images: bool = False,
    is_complete: bool = True,
    title: str = '',
) -> dict:
    """Turn freshly-captured tweets (extension DOM scrape, tweetId/text/images/
    date/stats shape from content_thread.js) into a merged .thread.txt file.

    The one capture-time policy (author/display-name blank normalization, tweet sort, media sanitize+dedupe,
    snowflake->ISO date fallback, merge by tweet id into the saved file of the same root post), shared by the
    extension's capture (scripts/native_host.py) and the app's own crawls (core.thread_recrawl).

    Pictures and clips are downloaded afterwards: on a thread of their own, or before returning with
    `wait_for_images`.

    Returns {'path': Path, 'count': int, 'existed': bool (some of these tweets were already saved), 'added': int
    (tweets that were not)}. Raises ValueError if tweets_raw is
    empty.
    """
    author, disp = _normalize_capture_author_display(author_handle, display_name)
    if not tweets_raw:
        raise ValueError('트윗이 없습니다')

    new_tweets = _build_new_tweets(tweets_raw)
    # judged per tweet BEFORE anything is written (core/thread_existing.py); the same answer as the popup's pre-check
    progress = thread_progress(output_dir, [tw.get('tweet_id') for tw in new_tweets])

    root_tweet_id = new_tweets[0].get('tweet_id', '') if new_tweets else ''
    first = new_tweets[0] if new_tweets else {}
    first_text = (first.get('translation') or {}).get('text') or first.get('text') or ''     # named in the user's language
    title = str(title or '').strip()[:60] or first_text.replace('\n', ' ')[:60].strip() or '썰'   # an article is named by its own title

    existing_path = _capture_output_path(output_dir, author, title, root_tweet_id)
    tweets = _merge_tweets_with_existing(existing_path, new_tweets)
    # the root tweet's numbers (after the merge, so a capture that could not see them keeps the old ones)
    root = next((tw for tw in tweets if tw.get('tweet_id') == root_tweet_id), None)
    root_stats = {LONG_NAMES[k]: v for k, v in (root.get('stats') or {}).items()} if root else None

    # fields added to the file after its first capture survive a re-capture (an avatar/bio only when this capture has none)
    try:
        existing_text = existing_path.read_text(encoding='utf-8') if existing_path.exists() else ''
    except OSError:
        existing_text = ''
    regenerated = set(REGENERATED_KEYS)
    if author_avatar:
        regenerated.add('author_avatar')
    if author_bio:
        regenerated.add('author_bio')

    output_dir.mkdir(parents=True, exist_ok=True)
    path = write_thread_file(
        output_dir=output_dir, author=author, display_name=disp,
        title=title, url=source_url, tweets=tweets, is_complete=is_complete,
        root_tweet_id=root_tweet_id, author_bio=author_bio, author_avatar=author_avatar,
        root_stats=root_stats,
        extra_front_matter=carried_front_matter_lines(existing_text, regenerated),
    )

    import threading as _threading
    from core.image_store import download_images_for_file
    if wait_for_images:       # a short-lived process (re-extract) would end before a background download did
        download_images_for_file(path)
    else:
        # not a daemon, and named: a process that is about to end (the extension's host) waits for it
        _threading.Thread(target=download_images_for_file, args=(path,), name=MEDIA_THREAD).start()

    return {'path': path, 'count': len(tweets), 'existed': progress['exists'], 'added': progress['new']}


# ── 썰타래 파일 파싱 ───────────────────────────────────────────────────────────

# Header labels are written in English; files saved before 2026-11-27 carry the Korean ones, still read.
_HEADER_KEYS = {
    'Title': 'title', 'Author': 'author', 'Display name': 'display_name', 'Source': 'url', 'Date': 'date',
    'Total tweets': 'total', 'Complete': 'is_complete', 'Tags': 'tags',
    '제목': 'title', '작가': 'author', '표시이름': 'display_name', '출처': 'url', '날짜': 'date',
    '총 트윗': 'total', '완료': 'is_complete', '태그': 'tags',
}
_HEADER_RE = re.compile(rf'^({"|".join(_HEADER_KEYS)}):\s*(.*)')
_TWEET_NUM_RE = re.compile(r'^━━\s*(\d+)\s*━━$')
_TWEET_NUM_MULTILINE_RE = re.compile(_TWEET_NUM_RE.pattern, re.MULTILINE)
_TWEET_ID_LINE_RE = re.compile(r'^\[(?:tweet_id|트윗ID):\s*(\d+)\]\s*$')
_IMAGE_RE = re.compile(r'^\[(?:image|삽화):\s*(.+?)\]\s*$')
_GIF_RE   = re.compile(r'^\[(?:gif|움짤):\s*(.+?)\]\s*$')
_TWEET_DATE_LINE_RE = re.compile(r'^\[(?:date|날짜):\s*(.+?)\]\s*$')
_TWEET_ID_START_RE = re.compile(r'^\[(?:tweet_id|트윗ID):\s*')


def split_thread_blocks(body_section: str) -> list:
    """Split a thread file's post-divider body into one raw-line-list per tweet.

    Single source for "where does one tweet block end and the next begin" --
    shared by parse_thread_file() (below) and mobile_reader._parse_thread_txt()
    so the two can never silently disagree on tweet boundaries. Supports both
    the old '━━ N ━━'-delimited format (the only one write_thread_file() ever
    produces) and a newer format some files use, delimited only by a leading
    [tweet_id:]/[트윗ID:] line with blank lines separating body paragraphs
    within a block.
    """
    if _TWEET_NUM_MULTILINE_RE.search(body_section):
        parts = _TWEET_NUM_MULTILINE_RE.split(body_section)
        blocks = []
        i = 1
        while i + 1 < len(parts):
            blocks.append(parts[i + 1].splitlines())
            i += 2
        return blocks

    blocks: list = []
    current: list | None = None

    def _flush():
        if current:
            lines = current[:]
            while lines and not lines[-1].strip():
                lines.pop()
            if lines:
                blocks.append(lines)

    for line in body_section.splitlines():
        if _TWEET_ID_START_RE.match(line):
            _flush()
            current = [line]
        elif current is not None:
            current.append(line)
        elif line.strip():
            current = [line]
    _flush()
    return blocks


def _tweet_dict_from_block(lines: list, num: int) -> dict:
    translation, lines = thread_translation.take(lines)
    tw = {'num': num, 'text': '', 'images': [], 'date': '', **({'translation': translation} if translation else {})}
    for line in lines:
        quoted = thread_quote.parse(line)
        if quoted:
            tw['quote'] = quoted
            continue
        tid_m = _TWEET_ID_LINE_RE.match(line)
        if tid_m:
            tw['tweet_id'] = tid_m.group(1)
            continue

        md = _TWEET_DATE_LINE_RE.match(line)
        if md:
            tw['date'] = md.group(1)
            continue

        im = _IMAGE_RE.match(line)
        if im:
            tw['images'].append({'type': 'image', 'src': im.group(1), 'poster': ''})
            continue

        gm = _GIF_RE.match(line)
        if gm:
            inner = gm.group(1)
            pi = inner.find('|')
            poster = inner[:pi].strip() if pi >= 0 else ''
            src    = inner[pi+1:].strip() if pi >= 0 else inner
            tw['images'].append({'type': 'gif', 'src': src, 'poster': poster})
            continue

        tw['text'] = (tw['text'] + '\n' + line).lstrip('\n')

    tw['text'] = tw['text'].strip()
    return tw


def parse_thread_file(path: Path) -> dict:
    """
    .thread.txt 파싱.
    반환: {title, author, display_name, url, date, total, is_complete, tags, tweets}
    tweets: [{'num', 'text', 'images', 'date'}]

    구형(━━ N ━━)과 신형([tweet_id:]만으로 구분) 포맷 모두 지원 -- 블록 경계
    판정은 split_thread_blocks()에 위임해 mobile_reader._parse_thread_txt()와
    동일한 규칙을 공유한다.
    """
    text = path.read_text(encoding='utf-8')
    lines = text.splitlines()

    meta = {'title': '', 'author': '', 'display_name': '', 'url': '', 'date': '',
            'total': 0, 'is_complete': True, 'tags': []}

    divider_idx = None
    for idx, line in enumerate(lines):
        if line.startswith('═'):
            divider_idx = idx
            break
        m = _HEADER_RE.match(line)
        if m:
            key, val = m.group(1), m.group(2).strip()
            field = _HEADER_KEYS[key]
            if field == 'total':
                meta[field] = int(val) if val.isdigit() else 0
            elif field == 'is_complete':
                meta[field] = val.lower() == 'true'
            elif field == 'tags':
                meta[field] = [t.strip() for t in val.split(',') if t.strip()]
            else:
                meta[field] = val

    body_section = '\n'.join(lines[divider_idx + 1:]) if divider_idx is not None else ''
    tweets = [
        _tweet_dict_from_block(block, i + 1)
        for i, block in enumerate(split_thread_blocks(body_section))
    ]
    stats_by_id = parse_tweet_stats(text)
    for tw in tweets:
        if stats_by_id.get(tw.get('tweet_id', '')):
            tw['stats'] = stats_by_id[tw['tweet_id']]

    return {**meta, 'tweets': tweets}
