"""Order of the members of one series, in one of two modes (a series stores its own, see ORDER_MODES).

Registry order is insertion order (manual merges add members in whatever order
they were picked), so neither mode reads it. Bug 2026-10-12, series "러너":
stored as 2, 3, 4, 5, <bare title>, 외전 -- but the bare title is episode 1 with
the "1" omitted, and side stories belong after the main story.

"upload" (default): registration (publish) date, then the original position. Numbered
episodes (and 상/중/하, A/B/C parts) are only re-ranked among themselves, filling
the date slots they already occupy; numbered side stories (외전 2, "제목 ++") do
the same among side stories. Anything without a number stays where its date puts it.

"story": main episodes by number, an unnumbered title counting as the prologue
(before episode 1), 상/중/하 (A/B/C) parts by rank, then side stories (외전, 번외, ...).
Ties fall back to publish date, then the original position.

Reuses core.normalize's title rules so "what is a side story / what is an episode
number" is defined in one place."""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Mapping, Sequence

from core.ordinal_subtitle import part_mark, word_number
from core.published_at import normalize_published_at

from core.normalize import (
    episode_sub_order, extract_episode_no, get_normal_episode_number, get_part_marker, is_special_title,
    strip_adult_for_compare,
)

_PART_RANK = {"上": 1, "中": 2, "下": 3}
_SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉", "01234567890123456789")
_SUBTITLE_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?(?:\s*[화편장])?")
_LEADING_NUMBER_RE = re.compile(r"(\d+(?:\.\d+)?)\.\s+\S")
_TRAILING_NUMBER_RE = re.compile(r"(\d+)\s*$")
_LAST = "￿"   # sorts after any real ISO date; members without a date go last


def order_title(title: Any, subtitle: Any = "") -> str:
    """The text a member's episode number is read from: superscript digits as digits ("서로²" is 2), and a subtitle that is
    only a number ("49") appended, or a subtitle that starts with its number ("4. 제목") reduced to that number, when the title has none of its own (Postype series whose posts are all titled "강아지풀").
    For ordering only: never shown, never used for grouping."""
    text = str(title or "").translate(_SUPERSCRIPTS)
    sub = str(subtitle or "").strip().translate(_SUPERSCRIPTS)
    if not sub or get_normal_episode_number(text) is not None or is_special_title(text):
        return text
    if _SUBTITLE_NUMBER_RE.fullmatch(sub):
        return f"{text} {sub}"
    if word_number(sub) is not None:       # "하나", "두 번째"
        return f"{text} {word_number(sub)}"
    if part_mark(sub):                     # "上"
        return f"{text} {part_mark(sub)}"
    lead = _LEADING_NUMBER_RE.match(sub)   # "4. 정오 산책 - 가명": the subtitle carries the number ("일요일들" posts)
    if lead:
        return f"{text} {lead.group(1)}"
    if extract_episode_no(sub) < 800000:   # "시즌 2", "4화 제목"
        return f"{text} {sub}"
    return text


def _part_rank(title: str) -> int | float | None:
    marker = get_part_marker(title)
    if not marker:
        return None
    if marker in _PART_RANK:
        return _PART_RANK[marker]
    if marker.isalpha() and marker.isascii() and len(marker) in (1, 2) and marker == marker[0] * len(marker):
        return ord(marker[0].upper()) - ord("A") + 1 + (0.5 if len(marker) == 2 else 0)   # "AA" right after "A"
    return None


# "<series> : <label>" -- a colon set apart by a space on at least one side ("Re:Zero" is just a name); the
# full-width "：" is never part of a name, so it counts without spaces.
_LABEL_SPLIT_RE = re.compile(r"\s[:：]\s*|:\s+|：\s*")


def _is_labeled_side_story(title: str) -> bool:
    """A title carrying a ": label" after the series name is a side story even when it is numbered:
    "보통의 여행기 : 점점 멀어져 1" belongs AFTER "보통의 여행기 1" ... "40 完" (user rule 2026-10-14).
    An episode number or part marker BEFORE the colon ("X 12: 부제", "X 上: 부제") means the colon only adds a
    subtitle to a main episode."""
    clean = strip_adult_for_compare(title or "")
    clean = re.sub(r"^(?:\s*\[[^\]]*\]\s*)+", "", clean)
    match = _LABEL_SPLIT_RE.search(clean)
    if not match:
        return False
    root, label = clean[:match.start()], clean[match.end():]
    if not root.strip() or not label.strip() or label.strip().isdigit():
        return False
    return get_normal_episode_number(root) is None and get_part_marker(root) is None


_TRAILING_PLUS_RE = re.compile(r"([+＋]+)\s*$")


def _side_story_number(title: str) -> int:
    plus = _TRAILING_PLUS_RE.search(title or "")
    if plus:
        return len(plus.group(1))              # "제목 +" before "제목 ++"
    match = _TRAILING_NUMBER_RE.search(title or "")
    return int(match.group(1)) if match else 0


ORDER_MODES = ("upload", "story")
DEFAULT_ORDER_MODE = "upload"


def normalize_order_mode(value: Any) -> str:
    """A stored/posted mode name, or the default for anything unknown (old registry entries have none)."""
    return value if value in ORDER_MODES else DEFAULT_ORDER_MODE


def _upload_order(entries: list[dict]) -> list[dict]:
    """Registration date is the base order (user rule 2026-11-18). A numbered member only swaps places with other
    numbered members of its kind, so an unnumbered post (Ep 1 with no subtitle, 별거, 完, 후기) stays at its date."""
    def rank(e: dict) -> float | None:
        if e["special"]:
            return e["side_number"] or None
        if e["number"] is not None:
            return e["number"] + e["sub"]
        return e["part"]

    ordered = sorted(entries, key=lambda e: (e["date"], e["position"]))
    for kind in (False, True):
        slots = [i for i, e in enumerate(ordered) if e["special"] is kind and rank(e) is not None]
        ranked = sorted((ordered[i] for i in slots), key=lambda e: (rank(e), e["date"], e["position"]))
        for i, e in zip(slots, ranked):
            ordered[i] = e
    return ordered


def _story_order(entries: list[dict]) -> list[dict]:
    """Episode numbers decide: an unnumbered post is the prologue and goes BEFORE episode 1 (user rule 2026-10-14),
    side stories go last. Date only breaks ties."""
    def key(e: dict) -> tuple:
        if e["special"]:
            return (2, e["side_number"], e["date"], e["position"])
        if e["number"] is not None:
            return (0, e["number"] + e["sub"], e["date"], e["position"])
        if e["part"] is not None:
            return (0, e["part"], e["date"], e["position"])
        return (0, 0, e["date"], e["position"])

    return sorted(entries, key=key)


@lru_cache(maxsize=65536)
def _title_features(raw_title: str, subtitle: str) -> tuple:
    """(special, number, sub, part, side_number) of one title. Cached: they depend only on the two strings, and the
    phone sync orders every series three times on each pass (regex work that took seconds)."""
    title = order_title(raw_title, subtitle)
    number = get_normal_episode_number(title)
    return (
        is_special_title(title) or _is_labeled_side_story(title),
        number,
        episode_sub_order(title),
        _part_rank(title),
        _side_story_number(title) or (number or 0),
    )


def order_series_members(members: Sequence[Mapping[str, Any]], mode: str | None = DEFAULT_ORDER_MODE) -> list[dict]:
    """Return the members (dicts with file_id/title/published_at) in the order of `mode` ("upload" | "story").
    Stable and non-mutating."""
    entries = []
    for position, member in enumerate(members):
        special, number, sub, part, side_number = _title_features(
            str(member.get("title") or ""), str(member.get("subtitle") or ""))
        entries.append({
            "member": member,
            "position": position,
            "special": special,
            "number": number,
            "sub": sub,
            "part": part,
            "side_number": side_number,
            "date": normalize_published_at(member.get("published_at")) or _LAST,
        })
    ordered = _story_order(entries) if normalize_order_mode(mode) == "story" else _upload_order(entries)
    return [dict(e["member"]) for e in ordered]
