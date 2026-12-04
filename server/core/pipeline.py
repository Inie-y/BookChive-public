"""Pure item transformation pipeline for BookChive.

Core responsibility: normalize → deduplicate → enrich (in-memory, no I/O). Nothing is grouped
here: one raw file is one source document (core/source_groups.py); series are proposed in the
Merge tab (core/merge_suggestions.py).

Everything else lives in sub-modules and is re-exported here so all existing
callers continue to work without changes:
  core.pipeline_collect  — crawl-fetch orchestration
  core.pipeline_io       — file read / extract / delete
"""

from __future__ import annotations

import re
from typing import Iterable

from core.utils import remove_singleton_question_artifacts


_ADULT_PREFIX_RE = re.compile(r"^\s*(?:\[[^\]]+\]|\([^)]+\))\s*")
_PAIRING_SUFFIX_RE = re.compile(r"\s*(?:\[[^\]]+\]|\([^)]+\))\s*$")
_NOISE_SUFFIX_RE = re.compile(
    r"\s*(?:도착\s*시간.*|수록작.*|커미션.*|리퀘스트.*|공지.*|품절.*|판매.*)$",
    re.IGNORECASE,
)
_EXTRA_SUFFIX_RE = re.compile(
    r"\s*(?:외전|外|번외|후기|에필로그|프롤로그|prequel|spin\s*off|spinoff|side\s*story|side|special|extra)"
    r"(?:\s*\(?\s*(?:끝|完|\d+(?:[-.]\d+)?|상|중|하)?\s*\)?)?\s*$",
    re.IGNORECASE,
)
_EPISODE_SUFFIX_RE = re.compile(
    r"\s*(?:#\s*\d+(?:\.\d+)?|"
    r"[\(\[]\s*\d+(?:\.\d+)?(?:\s*/\s*\d+)?\s*[\)\]]|"
    r"\d+(?:\.\d+)?\s*/\s*\d+|"
    r"\d+(?:\.\d+)?\s*[-–—]\s*\?|"
    r"\d+(?:\.\d+)?\s*\+\s*(?:α|alpha)|"
    r"\d+(?:\.\d+)?\s*(?:화|편|장|회)|"
    r"\d+\s*[-~]\s*\d+\s*(?:화|편|장|회)?|"
    r"\d+(?:\.\d+)?\s*(?:完|완결|끝|end)?|"
    r"[상중하])\s*$",
    re.IGNORECASE,
)


def clean_text(text: str) -> str:
    """Remove store/footer noise before dedupe."""
    from core.postype_parsing import POSTYPE_CHARCOUNT_HEADER_RE

    cleaned = str(text or "")
    # Plain "텍스트/Text N,NNN자 (공백 제외)" badge - shared with
    # core/postype_text.py:strip_postype_footer() so this and the Postype
    # site-adapter cleanup can't drift apart (see DEVLOG 2026-07-10
    # "Postype Noise Cleaning").
    cleaned = POSTYPE_CHARCOUNT_HEADER_RE.sub("", cleaned)
    patterns = [
        r"(?im)^\s*Purchase\s*$",
        # Markdown variant from Postype UI (Korean and English):
        # "** Text **7,035**자 공백 제외" / "** 텍스트 **7,035**자 공백 제외"
        r"(?im)^\s*\*\*\s*(?:Text|텍스트)\s*\*\*[\d,]+\*\*자 공백 제외\s*$",
    ]
    for pattern in patterns:
        cleaned = re.sub(pattern, "", cleaned)
    cleaned = remove_singleton_question_artifacts(cleaned)
    return cleaned.strip()


def normalize_title_for_pipeline(title: str) -> str:
    """Build a stable grouping key without changing the display title.

    The final return strips ALL internal whitespace (not just collapsing
    runs to one space) -- confirmed real-data case (2026-08-27): a single
    19-chapter Postype series ("여주를 고쳐(_)쓰겠습니다", series_id
    postype:1000014) had inconsistent internal spacing across chapters
    ("고쳐 쓰겠습니다" vs "고쳐쓰겠습니다"), which produced two DIFFERENT
    grouping keys for the same series and split one real series into two
    separate Admin merge suggestions (via
    consolidate_series.py::_split_oversized_series_id_group(), which
    re-buckets an oversized series_id group by this exact key). Every
    caller of this function (see grep) uses the return value purely as a
    comparison/dict key, never as display text, so this is safe -- the
    display title (built separately, e.g. _series_base_title()/
    _clean_for_base()) is unaffected and keeps its original spacing.
    """
    from core.normalize import normalize_series_title
    from core.title_policy import strip_adult_for_compare

    clean = strip_adult_for_compare(str(title or ""))
    clean = clean.replace("_", " ").replace("+", " ")
    clean = re.sub(r"\s+", " ", clean).strip()
    clean = _ADULT_PREFIX_RE.sub("", clean).strip()
    clean = _PAIRING_SUFFIX_RE.sub("", clean).strip()
    clean = _NOISE_SUFFIX_RE.sub("", clean).strip()

    # Real titles often carry a pairing suffix, episode suffix, and extra marker
    # together. Peel them conservatively from the end only.
    for _ in range(3):
        before = clean
        clean = _PAIRING_SUFFIX_RE.sub("", clean).strip()
        clean = _EXTRA_SUFFIX_RE.sub("", clean).strip()
        clean = _EPISODE_SUFFIX_RE.sub("", clean).strip()
        clean = re.sub(r"\s+", " ", clean).strip(" -_;:,")        # a comma is left behind by "1,2" once the "2" is peeled
        if not clean:                                              # a title made of numbers only ("301, 401") keeps what is left
            clean = before
            break
        if clean == before:
            break

    clean = normalize_series_title(clean) or clean
    clean = re.sub(r"\s+", " ", clean.replace("_", " ").replace("+", " ")).strip().casefold()
    return re.sub(r"\s+", "", clean)


def _infer_episode(title: str) -> int | float | None:
    patterns = [
        (r"[\(\[]\s*(\d+(?:\.\d+)?)\s*/\s*\d+\s*[\)\]]", 0.0),
        (r"(\d+(?:\.\d+)?)\s*/\s*\d+", 0.0),
        (r"#\s*(\d+(?:\.\d+)?)\b", 0.0),
        (r"(\d+(?:\.\d+)?)\s*(?:화|편|장|회)\b", 0.0),
        (r"\b(?:ep|episode)\.?\s*(\d+(?:\.\d+)?)\b", 0.0),
        (r"[\(\[]\s*(\d+(?:\.\d+)?)\s*[\)\]]", 0.0),
        (r"(\d+(?:\.\d+)?)\s*[-–—]\s*\?", 0.5),
        (r"(\d+(?:\.\d+)?)\s*\+\s*(?:α|alpha)", 0.1),
        (r"(?<!\d)(\d+(?:\.\d+)?)(?!\d)\s*$", 0.0),
    ]
    for pattern, offset in patterns:
        match = re.search(pattern, str(title or ""), flags=re.IGNORECASE)
        if match:
            value = float(match.group(1)) + offset
            return int(value) if value.is_integer() else value
    return None


def normalize_items(items: Iterable[dict]) -> list[dict]:
    normalized = []
    for item in items or []:
        copied = dict(item or {})
        copied["body"] = clean_text(copied.get("body", ""))
        series_key = normalize_title_for_pipeline(copied.get("series_title") or copied.get("title", ""))
        copied["normalized_title"] = series_key
        copied["series_key"] = series_key
        if copied.get("episode") in (None, ""):
            episode = _infer_episode(copied.get("subtitle") or copied.get("title", ""))
            if episode is not None:
                copied["episode"] = episode
        normalized.append(copied)
    return normalized


def deduplicate_chunks(items: Iterable[dict]) -> list[dict]:
    from core.cluster import deduplicate_chunks as _deduplicate_chunks

    return _deduplicate_chunks(list(items or []))


def enrich_items_tags(items: Iterable[dict]) -> list[dict]:
    from core.enrich import enrich_items_tags as _enrich_items_tags

    return _enrich_items_tags(list(items or []))


def run_pipeline(items: Iterable[dict]) -> list[dict]:
    """normalize -> deduplicate -> enrich. The items of one raw file stay together in raw order;
    nothing is re-grouped (core.cluster.cluster_series was deleted 2026-10-14)."""
    items = normalize_items(items)
    items = deduplicate_chunks(items)
    return enrich_items_tags(items)


# ── Re-exports (all callers remain unaffected) ────────────────────────────────
