"""Formatting of saved text, kept from the private module. Nothing here fetches a page."""
from __future__ import annotations

import re

from core.title_policy import strip_adult_for_compare

from typing import Generator, TypedDict

_POSTYPE_FOOTER_BLOCK_RE = re.compile(
    r'(?:'
    # prelude: short author name alone on a line
    r'[ \t]*[가-힣A-Za-z0-9_]{1,20}[ \t]*\n'
    # trigger: 창작활동 응원 (with optional markdown **bold** remnants)
    r'|[ \t]*\*{0,4}[ \t]*(?:\*\*[^\n]{0,40}\*\*)?님의 창작활동을 응원[^\n]*\n?'
    # trigger: 후원하기
    r'|[ \t]*(?:포스트 )?후원하기[^\n]*\n?'
    # trigger: 다른 포스트 링크
    r"|[ \t]*'[^']*'의 다른 포스트[^\n]*\n?"
    # trigger: 구독·댓글·저작권
    r'|[ \t]*구독중[^\n]*\n?'
    # line start only: an in-story mock post header "◷ 22:10 • 조회 24,224 • 댓글 320" must not open a footer block
    r'|(?<![^\n])[ \t]*(?:비밀 )?댓글[ \t]*\d*[ \t]*\n'
    r'|[ \t]*댓글 남기기[^\n]*\n?'
    r'|[ \t]*댓글을 입력하세요[^\n]*\n?'
    # line-start only, and not the prefix of a longer word: an in-story "각종
    # 소셜미디어 …" must never open a footer block (2026-10-13).
    r'|(?<![^\n])[ \t]*소셜(?![가-힣])[^\n]*\n?'
    r'|[ \t]*© \d{4}[^\n]*\n?'
    # trigger: author name + divider line
    r'|[ \t]*(?!\[)(?=[^\n]*[^\s─])[^\n]*─{5,}[^\n]*\n?'
    # trigger: Wanna support CTA
    r'|[ \t]*\*{0,4}[ \t]*Wanna\s+support[^\n]*\n?'
    # blank lines (block separator)
    r'|\n'
    r')+',
)


_POSTYPE_FOOTER_TRIGGER_RE = re.compile(
    r'님의 창작활동을 응원'
    r"|(?:포스트 )?후원하기"
    r'|POSTYPE\s+ORIGINAL'
    r'|Wanna\s+support'
    r"|'[^']*'의 다른 포스트"
    r'|구독중'
    r'|(?<![^\n])[ \t]*(?:비밀 )?댓글(?![ \t]*[^\s\d\n])'
    r'|댓글 남기기'
    r'|댓글을 입력하세요'
    r'|(?<![^\n])[ \t]*소셜(?![가-힣])'
    r'|© \d{4}'
    r'|[^\n]*[^\s─][^\n]*─{5,}'
)


_FOOTER_TRAILING_IMAGE_RE = re.compile(
    r'(?:\n[ \t]*\[(?:image|삽화):[^\n]*\])+\s*$'
)


_POSTYPE_PURCHASED_BADGE_RE = re.compile(
    r'(?m)^[ \t]*[\d,]+\s*P\s*\|[ \t]*\n(?:[ \t]*\n)*[ \t]*포스트\s+구매자\s+전용[ \t]*\n?'
)


_POSTYPE_PURCHASED_BADGE_LINES_RE = re.compile(
    r'(?ms)\n[ \t]*[\d,]+[ \t]*\n[ \t]*P[ \t]*\n[ \t]*(?:\|[ \t]*\n)?[ \t]*(?:유료\s+포스트|포스트\s+구매자\s+전용)[ \t]*.*$'
)


_POSTYPE_MEMBERSHIP_NOTICE_RE = re.compile(
    r'(?m)^[ \t]*[\d,]+\s*P\s*\|\s*구매자\s+또는\s+멤버십\s+가입자\s+전용\s+텍스트\s+[\d,]+자\s*\(공백\s*제외\)[ \t]*\n?'
)


POSTYPE_CHARCOUNT_HEADER_RE = re.compile(
    r'(?im)^[ \t]*(?:텍스트|Text)\s*[\d,]+\s*(?:자|chars?|characters?)'
    r'(?:[ \t]*\(?\s*공백\s*제외\s*\)?)?[ \t]*\n'
    r'(?:[ \t]*\n)*'
    r'(?:[ \t]*\(?\s*공백\s*제외\s*\)?[ \t]*\n)?'
)


_POSTYPE_LINK_COUNT_LINE = (
    r'[ \t]*(?:·\s*)?(?:\*\*\s*(?:Link|링크)\s*\*\*\d+\*\*개'
    r'|(?:Link|링크)\s+\d+개)[ \t]*\n'
)


_POSTYPE_IMAGE_COUNT_LINE = (
    r'[ \t]*(?:·\s*)?(?:\*\*\s*(?:Image|이미지)\s*\*\*\d+\*\*장'
    r'|(?:Image|이미지)\s+\d+장)[ \t]*\n'
)


_POSTYPE_LINK_IMAGE_COUNT_WIDGET_RE = re.compile(
    r'^(?:'
    + _POSTYPE_LINK_COUNT_LINE + r'(?:' + _POSTYPE_IMAGE_COUNT_LINE + r')?'
    + r'|' + _POSTYPE_IMAGE_COUNT_LINE
    + r')',
    re.IGNORECASE | re.MULTILINE,
)


_POSTYPE_CREATOR_IMAGE_COUNT_FOOTER_RE = re.compile(
    r'(?:^|\n)'
    r'(?:[ \t]*(?:\*\*\s*(?:텍스트|Text)\s*\*\*[\d,]+\*\*자 공백 제외|(?:텍스트|Text)\s+[\d,]+자 공백 제외)[ \t]*\n)?'
    r'(?:[ \t]*(?:\*\*\s*Link\s*\*\*\d+\*\*개|Link\s+\d+개)[ \t]*\n)?'
    r'[ \t]*(?:\*\*\s*Image\s*\*\*\d+\*\*장|Image\s+\d+장)[ \t]*\n'
    r'(?:[ \t]*\[(?:image|삽화):\s*[^\n]+\][ \t]*\n)?'
    r'(?:[ \t]*[^\n]{1,80}[ \t]*\n){0,4}?'
    r'[ \t]*(?:POSTYPE\s+ORIGINAL|Wanna\s+support\b|Support[ \t]*$|님의 창작활동을 응원|(?:포스트\s+)?후원하기)'
    r'[\s\S]*$',
    re.IGNORECASE | re.MULTILINE,
)


_POSTYPE_CREATOR_PROFILE_FOOTER_RE = re.compile(
    r'(?:^|\n)'
    r'[ \t]*\[(?:image|삽화):\s*[^\n]+\][ \t]*\n'
    r'(?:[ \t]*[^\n]{1,80}[ \t]*\n){0,4}?'
    r'[ \t]*(?:POSTYPE\s+ORIGINAL|Wanna\s+support\b|Support[ \t]*$|님의 창작활동을 응원|(?:포스트\s+)?후원하기)'
    r'[\s\S]*$',
    re.IGNORECASE | re.MULTILINE,
)


_DATE_VIEW_RE = re.compile(
    r'\n(?:[가-힣A-Za-z].{1,60}?\s+[가-힣]{2,5}\s+[가-힣]{2,5}\s*\n\d{4}[.\-]\d{2}[.\-]\d{2}\s+조회\s*\d+\s*\n)+'
)


def strip_postype_footer(text: str) -> str:
    """Remove Postype page footer noise (sponsor CTAs, comments, related posts).

    Uses block regex — never line-by-line. Uses actual content length before
    the footer start to avoid false positives.
    """
    text = _POSTYPE_PURCHASED_BADGE_RE.sub('', str(text or ''))
    text = _POSTYPE_MEMBERSHIP_NOTICE_RE.sub('', text)
    text = _POSTYPE_PURCHASED_BADGE_LINES_RE.sub('', text)
    text = POSTYPE_CHARCOUNT_HEADER_RE.sub('', text)

    creator_footer_cut = False

    creator_footer = _POSTYPE_CREATOR_IMAGE_COUNT_FOOTER_RE.search(text)
    if creator_footer and len(re.sub(r'\s+', '', text[:creator_footer.start()])) >= 5:
        text = text[:creator_footer.start()]
        creator_footer_cut = True

    creator_footer = _POSTYPE_CREATOR_PROFILE_FOOTER_RE.search(text)
    if creator_footer and len(re.sub(r'\s+', '', text[:creator_footer.start()])) >= 5:
        text = text[:creator_footer.start()]
        creator_footer_cut = True

    # If a creator-footer pattern above already found and trimmed the real
    # boundary, do not also run the generic trigger-word loop below: it only
    # scans what's left of `text`, so it can never find anything MORE correct
    # than the already-applied cut -- it can only over-trim. A long post can
    # legitimately contain in-story SNS/forum-mockup text with its own fake
    # "댓글 213"-style comment count (an in-narrative screenshot of a viral
    # post, not Postype's own comment-count footer), and once the true footer
    # is already gone, that mid-story text becomes the last (and only)
    # remaining "match" for the loop below -- which then wrongly cuts there
    # too. Reproduced against a real 46KB post where this order of operations
    # discarded ~15,000 chars of real story content; see
    # devlogs/DEVLOG-2026-08.md.
    if not creator_footer_cut:
        _MIN_REAL = 5

        cut = -1
        text_len = len(text)
        soft_footer_start = max(500, int(text_len * 0.60))
        strong_footer_re = re.compile(
            r'님의 창작활동을 응원|(?:포스트 )?후원하기|POSTYPE\s+ORIGINAL|Wanna\s+support|© \d{4}|[^\n]*[^\s─][^\n]*─{5,}',
            re.IGNORECASE,
        )
        # Take the LAST qualifying match, not the first, for the same
        # in-story-false-positive reason as above: content_html's div-depth
        # matching already bounds `text` to the real post-content DOM
        # boundary (see postype_content_html_from_document), so the one true
        # footer -- if present -- is structurally the last trigger match.
        for m in _POSTYPE_FOOTER_BLOCK_RE.finditer(text):
            if not _POSTYPE_FOOTER_TRIGGER_RE.search(m.group()):
                continue
            start = m.start()
            if start < soft_footer_start and not strong_footer_re.search(m.group()):
                continue
            real_before = re.sub(r'\s+', '', text[:start])
            if len(real_before) < _MIN_REAL:
                continue
            cut = start

        if cut >= 0:
            text = text[:cut]
            text = _FOOTER_TRAILING_IMAGE_RE.sub('', text)

    # Runs after both cut mechanisms above (deliberately, not before either
    # one -- see _POSTYPE_LINK_IMAGE_COUNT_WIDGET_RE's own comment): removes
    # any remaining standalone Link/Image-count widget instances that were
    # never anchored to a CTA in the first place, so neither cut mechanism
    # above would ever have found or removed them.
    text = _POSTYPE_LINK_IMAGE_COUNT_WIDGET_RE.sub('', text)

    n = len(text)
    search_start = min(200, max(30, int(n * 0.40)))
    tail = text[search_start:] if n > search_start else ''
    cleaned_tail = _DATE_VIEW_RE.sub('', tail)
    return (text[:search_start] + cleaned_tail).rstrip()


def normalize_postype_series_name(name: str) -> str:
    name = strip_adult_for_compare(name)
    return re.sub(r'\s+', ' ', name).strip()


def is_generic_postype_series_name(name: str) -> bool:
    """True for author-chosen generic labels and Postype's own platform placeholders.

    '크리에이터 가이드' (series id 372) is not an author-created series — Postype
    attaches it to posts that were never assigned a real series. Confirmed via
    a full library scan: it is the only series_id shared across unrelated
    authors (14 authors, 25 posts) in the whole dataset.

    'BACK-UP' (series id postype:1000015, confirmed 2026-08-27) is the same
    failure shape from a single author's side instead of the platform's: a
    scratch/draft folder name ("spare/backup posts"), not a work title —
    confirmed by direct inspection, 8 completely unrelated one-shots
    (including both real parts of a genuine 2-part story, "작은 화분 키우기
    1"/"2") all shared this literal series_name/series_id, which
    BookDetailScreen.tsx's series_name string-match then displayed as one
    fake 8-part series. See devlogs/TODO.md, 2026-08-27.
    """
    name = normalize_postype_series_name(name).casefold()
    compact = re.sub(r'\s+', '', name)
    return compact in {
        '단편', '단편집', 'short', 'shorts',
        'oneshot', 'one-shot', 'one shots', 'oneshots',
        '크리에이터가이드',
        'back-up', 'backup',
    }


_SUBTITLE_MARKER_STRIP_RE = re.compile(r'\[(?:bubble|말풍선):(?:left|right)\]|\[align:[^\]]*\]|\[/?(?:box|박스)\]|\*+|-{3,}')


def subtitle_is_body_excerpt(subtitle: str, body: str) -> bool:
    """Detect a Postype auto-generated subtitle that is just a preview of the body.

    Postype's API fills `subTitle` with a ~200-char plain-text excerpt of the
    post body when the author never set a real subtitle. Compare (markers/
    whitespace stripped) — if the subtitle's opening shows up verbatim near
    the start of the body, it is not an authored subtitle and should be
    dropped rather than shown under the title. Search a head window rather
    than requiring an exact index-0 match, since the body can carry a leading
    `---` (hr) or heading block the subtitle excerpt skips over.
    """
    sub_compact = re.sub(r'\s+', '', str(subtitle or ''))
    if len(sub_compact) < 20:
        return False
    body_compact = re.sub(r'\s+', '', _SUBTITLE_MARKER_STRIP_RE.sub('', str(body or '')))
    probe = sub_compact[:min(len(sub_compact), 60)]
    head = body_compact[:len(sub_compact) + 120]
    return probe in head


_CHAR_COUNT_FOOTER_RE = re.compile(
    r'\*\* (?:텍스트|Text) \*\*([\d,]+)\*\*자 공백 제외'
)


_CHAR_COUNT_FOOTER_LOOSE_RE = re.compile(
    r'[*\s]*(?:텍스트|Text)[*\s]*[\d,]+[*\s]*자[*\s]*공백[*\s]*제외'
)


_NOT_FOUND_MARKERS = ['존재하지 않는 길이에요', '주소가 바뀌거나 사라진 것 같아요']


def _content_after_marker(text: str, marker: str) -> int:
    """Return length of non-whitespace text after marker."""
    idx = text.find(marker)
    if idx == -1:
        return 0
    after = text[idx + len(marker):]
    return len(re.sub(r'\s+', '', after))


def _content_before_marker(text: str, marker: str) -> int:
    """Return length of non-whitespace text before marker."""
    idx = text.find(marker)
    if idx == -1:
        return 0
    return len(re.sub(r'\s+', '', text[:idx]))


def strip_char_count_footer(body: str) -> str:
    """Remove all '텍스트/Text ... N ... 자 공백 제외' lines from body text.

    Handles both Korean ('텍스트') and English ('Text') Postype UI. Uses the
    LOOSE regex (_CHAR_COUNT_FOOTER_LOOSE_RE), not the strict one every
    other caller of _CHAR_COUNT_FOOTER_RE uses (strip_purchase_box_note(),
    detect_postype_access_error(), core.postype_parser's block filter --
    all deliberately left untouched, see is_only_char_count_footer_text()'s
    docstring): a real polluted file showed this widget with NO leading "**"
    before " 텍스트 " at all, which the strict regex's fixed "** 텍스트 **"
    prefix requirement missed even after the body_blocks-level fix landed.
    That variant is preserved verbatim in
    tests/test_postype_body_char_count_widget_stripped.py
    (test_strip_char_count_footer_matches_variant_with_no_leading_asterisks)
    -- use it, NOT the originally-cited
    data/library/postype_10000005_eeeeeeee/output.txt:1030, which has since
    been cleaned and no longer contains the widget (verified 2026-09-25).
    data/library/ is generated output, so any citation into it can be
    rebuilt away; this loose regex still earns its keep -- this function is delete-only (unlike
    strip_purchase_box_note()'s cut-and-note semantics), so a looser match
    here carries no risk of misreading real content as a paywall boundary.

    Safe to call on any body — returns body unchanged if pattern is absent.
    """
    if '자 공백 제외' not in body:
        return body
    lines = body.splitlines()
    cleaned = [l for l in lines if not _CHAR_COUNT_FOOTER_LOOSE_RE.search(l)]
    result = '\n'.join(cleaned)
    result = re.sub(r'\n{3,}', '\n\n', result)
    return result.rstrip()


def is_only_char_count_footer_text(text: str) -> bool:
    """True if `text`, once the char-count-footer widget marker is removed
    (via the looser _CHAR_COUNT_FOOTER_LOOSE_RE), has nothing meaningful
    left -- i.e. `text` truly IS the marker, not real content that happens
    to contain it alongside other prose. Used by
    core.body_blocks.strip_char_count_footer_blocks() to decide whether a
    whole body_blocks paragraph is safe to drop outright, rather than
    strip_char_count_footer()'s line-based removal (which would drop an
    entire "line" even when it mixes the marker with real content, since a
    single body_blocks paragraph's flattened text has no embedded newline
    to split on)."""
    if not text.strip():
        return False
    return not _CHAR_COUNT_FOOTER_LOOSE_RE.sub('', text).strip()


class PostypeSubscriptionState(TypedDict):
    visibility: str            # post `visibilityOption` (FREE / POINT / SUBSCRIBER / ...), '' if absent
    subscribed: bool | None    # None = payload says nothing about the viewer


_OPEN_VISIBILITIES = frozenset({'FREE', 'POINT'})


def postype_subscription_state(data: object) -> PostypeSubscriptionState:
    """Read the viewer's subscription state from a Postype post payload (API or page-embedded).

    `channel.subscribed` / `channel.joinedMembership` describe the logged-in viewer of THAT request,
    so a stale server session reports False for a real subscriber -- False is never proof of "not
    subscribed", only True is trusted to relax the length heuristic.
    """
    if not isinstance(data, dict):
        return {'visibility': '', 'subscribed': None}
    visibility = str(data.get('visibilityOption') or '').upper()
    channel = data.get('channel')
    subscribed: bool | None = None
    if isinstance(channel, dict):
        if channel.get('subscribed') or channel.get('joinedMembership'):
            subscribed = True
        elif 'subscribed' in channel:
            subscribed = False
    return {'visibility': visibility, 'subscribed': subscribed}


def _subscription_marker_is_lock(state: PostypeSubscriptionState) -> bool:
    """False when the payload proves the "구독자 전용" text is only a label for this viewer."""
    return state['subscribed'] is not True and state['visibility'] not in _OPEN_VISIBILITIES


def postype_purchased(data: object) -> bool | None:
    """The payload's `purchased` flag (viewer owns this post); None when absent or not a real bool.

    Like `channel.subscribed`, False is not proof of "not bought" (a stale server session says
    False for an owner), so callers only let True relax a gate.
    """
    if not isinstance(data, dict):
        return None
    flag = data.get('purchased')
    return flag if isinstance(flag, bool) else None


def detect_postype_access_error(raw_text: str, cleaned_body: str = '', data: object = None) -> str:
    """Detect access-restriction markers in raw or cleaned Postype page text.

    `data`: the post payload, when the caller has one. Its viewer-state fields decide whether the
    subscriber label is a lock at all; without it the old length heuristic applies unchanged.
    Returns a Korean error description string, or '' if no restriction found.
    """
    raw_text = str(raw_text or '')
    cleaned_body = str(cleaned_body or '')
    combined = f'{raw_text}\n{cleaned_body}'

    if any(marker in combined for marker in _NOT_FOUND_MARKERS):
        return '삭제된 포스트입니다 (존재하지 않는 URL)'

    adult_markers = ['성인용 콘텐츠입니다', '성인물 열람을 허용', '본인 인증 및 성인물 열람 설정']
    if any(marker in combined for marker in adult_markers):
        return '성인 인증/성인물 열람 설정이 필요해서 본문 추출에 실패했습니다'

    subscription_markers = ['채널 구독자 전용', '구독자 전용 콘텐츠']
    lock_possible = _subscription_marker_is_lock(postype_subscription_state(data))
    for marker in subscription_markers:
        if lock_possible and marker in combined and _content_after_marker(cleaned_body, marker) < 300:
            return '채널 구독이 필요한 포스트라서 본문 추출에 실패했습니다'

    if postype_purchased(data) is True:
        # The viewer owns this post: every remaining marker is the paid box, not a lock.
        return ''

    purchase_markers = [
        '여기서부터는 포스트 구매자만', '포스트 구매자 전용',
        '구매자만 볼 수', '구매 후 이용', '구매해야 열람',
        '여러 회차 한꺼번에 구매하기',
    ]
    for marker in purchase_markers:
        if marker not in combined:
            continue
        if _content_after_marker(cleaned_body, marker) >= 300:
            continue
        if _content_before_marker(cleaned_body, marker) >= 500:
            continue
        return '구매가 필요한 포스트라서 본문 추출에 실패했습니다'

    if (
        '구매하기' in combined
        and _CHAR_COUNT_FOOTER_RE.search(combined)
        and _content_after_marker(cleaned_body, '구매하기') < 300
        and _content_before_marker(cleaned_body, '구매하기') < 500
    ):
        return '구매가 필요한 포스트라서 본문 추출에 실패했습니다'

    return ''


_TYPE5_RE = re.compile(r'blockquote-type5')


_TYPE6789_RE = re.compile(r'blockquote-type[6789]')


_TYPE3_RE = re.compile(r'blockquote-type3')


_TYPE14_RE = re.compile(r'blockquote-type[14]\b')


def classify_blockquote_class(cls: str) -> str:
    """Return 'bubble_left' | 'bubble_right' | 'callout' | 'pullquote' | 'box'
    for a Postype blockquote's CSS class string.

    'box' is the default: blockquote-type2 (Postype's actual marker-left,
    border-left only) and any unclassed/other-site blockquote (Joara/DC/
    general web have no per-style classes at all) both fall here.
    """
    cls = str(cls or '')
    if _TYPE5_RE.search(cls):
        return 'bubble_left'
    if _TYPE6789_RE.search(cls):
        return 'bubble_right'
    if _TYPE3_RE.search(cls):
        return 'callout'
    if _TYPE14_RE.search(cls):
        return 'pullquote'
    return 'box'
