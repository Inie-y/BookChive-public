"""Canonical schema definitions and validation for raw and library files.

Validation is non-blocking: functions return a list of violation strings.
Callers decide whether to log, warn, or raise.
"""

from __future__ import annotations

import re


# ── Raw file front-matter schema ─────────────────────────────────────────────

# Fields that MUST exist in every raw file front matter.
RAW_REQUIRED: tuple[str, ...] = ("file_id", "source", "crawl_version")

# source_type values that imply the source field must be a URL.
PLATFORM_SOURCE_TYPES: frozenset[str] = frozenset({"postype", "joara", "dcinside", "twitter"})

# file_id prefix expected for each platform (URL-derived IDs from generate_file_id).
# Bracket-format stems like "[author] title" are legacy orphans.
PLATFORM_FILE_ID_PREFIXES: dict[str, str] = {
    "postype": "postype_",
    "joara": "joara_",
    "dcinside": "dc_",
    "twitter": "twitter_",
    "naver": "naver_",
    "tistory": "tistory_",
    "egloos": "egloos_",
    "brunch": "brunch_",
}

_URL_RE = re.compile(r"^https?://\S+$")
_BRACKET_RE = re.compile(r"^\[")


def _is_url(value: str) -> bool:
    return bool(_URL_RE.match(str(value or "").strip()))


def validate_raw_front_matter(
    meta: dict,
    *,
    source_type: str = "",
) -> list[str]:
    """Validate raw file front-matter fields.

    Returns a list of violation strings (empty = clean).
    Does NOT raise — callers choose how to handle violations.
    """
    violations: list[str] = []

    file_id = str(meta.get("file_id") or "").strip()
    source = str(meta.get("source") or "").strip()
    crawl_version = meta.get("crawl_version")
    st = str(source_type or meta.get("source_type") or "").strip().lower()

    # Required fields
    for field in RAW_REQUIRED:
        value = str(meta.get(field) or "").strip()
        if field not in meta:
            violations.append(f"missing required field: '{field}'")
        elif not value:
            violations.append(f"empty required field: '{field}'")

    # source must be a URL for platform content
    if source and st in PLATFORM_SOURCE_TYPES and not _is_url(source):
        violations.append(
            f"source is not a URL for platform '{st}': {source!r}"
        )

    # source is empty for platform content
    if not source and st in PLATFORM_SOURCE_TYPES:
        violations.append(f"source field is empty for platform '{st}'")

    # file_id must not be bracket-format for platform content
    if file_id and st in PLATFORM_SOURCE_TYPES and _BRACKET_RE.match(file_id):
        violations.append(
            f"file_id has legacy bracket format for platform '{st}': {file_id!r}"
        )

    # file_id should match platform prefix
    if file_id and st in PLATFORM_FILE_ID_PREFIXES:
        expected = PLATFORM_FILE_ID_PREFIXES[st]
        if not file_id.startswith(expected) and not _BRACKET_RE.match(file_id):
            violations.append(
                f"file_id prefix mismatch for platform '{st}' "
                f"(expected '{expected}...'): {file_id!r}"
            )

    # crawl_version must be an integer
    if crawl_version is not None:
        try:
            int(crawl_version)
        except (TypeError, ValueError):
            violations.append(
                f"crawl_version must be an integer, got: {crawl_version!r}"
            )

    return violations


# ── Minimum fields every saved work needs (one policy for every source) ──────
#
# Why: a work missing one of these does not error -- it just silently drops out of a tool. The Merge tab never
# suggests a book without a real author (a wrong series is worse than a missing one), the Dupes tab pairs on
# author + title + text, and a file without a stable id or a body cannot be told apart or rebuilt. Violations are
# NON-BLOCKING (content is never refused or deleted for a missing field); they are logged at save time, listed by
# `manage.py validate-schema`, and the tools report how many files they had to skip.

# Values that mean "the author is not known" (compared case-folded). "무명" is a real Postype nickname, not here.
UNKNOWN_AUTHOR_VALUES: frozenset[str] = frozenset({"", "unknown", "작가미상", "알 수 없음"})


def is_unknown_author(value: object) -> bool:
    return str(value or "").strip().casefold() in UNKNOWN_AUTHOR_VALUES


# Needed from EVERY source. `body` is the text itself (raw) or `charCount` (an index row).
COMMON_MINIMUM: tuple[str, ...] = ("file_id", "title", "author", "body")

# On top of COMMON_MINIMUM, per source: the fields that identify the post on its platform, so the same post is
# recognised again (skip-existing, re-crawl, dupes) and series can be derived.
SOURCE_MINIMUM: dict[str, tuple[str, ...]] = {
    "postype":  ("source_url",),                        # .../@handle/post/<id>
    "joara":    ("source_url", "series_id"),            # viewer?bookCode=..&sortno=.. ; the book code is the series
    "dcinside": ("source_url", "gallery_id"),           # ?id=<gallery>&no=<post>
    "lezhin":   ("source_url",),
    "web":      ("source_url",),                        # any http(s) page
    "twitter":  ("root_tweet_id", "author_handle"),     # a thread is identified by its root tweet
    "manual":   (),                                     # an upload has no platform; file_id + title + author is all there is
    "local":    (),
}

_SOURCE_BY_PREFIX: tuple[tuple[str, str], ...] = (
    ("postype_", "postype"), ("joara_", "joara"), ("dc_", "dcinside"), ("lezhin_", "lezhin"),
    ("web_", "web"), ("tw_", "twitter"), ("twitter_", "twitter"), ("manual_", "manual"), ("local_", "local"),
)


def source_kind(file_id: str = "", record: dict | None = None) -> str:
    """Which minimum applies: from the file_id prefix, else the record's source_type / source host."""
    fid = str(file_id or (record or {}).get("file_id") or (record or {}).get("id") or "")
    for prefix, kind in _SOURCE_BY_PREFIX:
        if fid.startswith(prefix):
            return kind
    st = str((record or {}).get("source_type") or "").strip().lower()
    return {"dcinside": "dcinside", "dc": "dcinside"}.get(st, st)


def _first(record: dict, *keys: str) -> str:
    for key in keys:
        value = record.get(key)
        if value not in (None, "", [], 0):
            return str(value).strip()
    return ""


def check_minimum(record: dict, kind: str | None = None) -> list[str]:
    """Problems of one work against the minimum for its source ([] = fine).

    Meant for a RAW front matter (+ its `body`) -- the platform fields (gallery_id, root_tweet_id ...) are not in the
    library index. The common part (title, author, body, id) also fits an index row: `source_url` / `source` / `url`
    and `body` / `charCount` are read under either name. Codes: "missing:<field>", "unknown-author", "bad-source-url"."""
    kind = kind or source_kind(record=record)
    problems: list[str] = []
    for field in COMMON_MINIMUM + SOURCE_MINIMUM.get(kind, ()):
        if field == "author":
            if is_unknown_author(record.get("author")):
                problems.append("unknown-author")
        elif field == "body":
            if not (_first(record, "body") or record.get("charCount")):
                problems.append("missing:body")
        elif field == "source_url":
            url = _first(record, "source_url", "sourceUrl", "url", "source")
            if not url:
                problems.append("missing:source_url")
            elif not _is_url(url):
                problems.append("bad-source-url")
        elif field == "file_id":
            if not _first(record, "file_id", "id"):
                problems.append("missing:file_id")
        elif field == "series_id":
            if not _first(record, "series_id", "seriesId"):
                problems.append("missing:series_id")
        elif not _first(record, field):
            problems.append(f"missing:{field}")
    return problems


# What a problem costs, for the report and the tool warnings.
PROBLEM_CONSEQUENCE: dict[str, str] = {
    "unknown-author": "never suggested for a series; paired in Dupes only by title + text",
    "missing:title": "cannot be paired in Dupes or titled in a series",
    "missing:body": "nothing to read, compare or search",
    "missing:file_id": "no stable identity: cannot be rebuilt or re-found",
    "missing:source_url": "the same post is not recognised again (skip-existing, re-crawl)",
    "bad-source-url": "the source is not a URL, so the post cannot be re-found",
    "missing:series_id": "its platform series is not known",
    "missing:gallery_id": "the DC gallery is not known, so its posts cannot be grouped",
    "missing:root_tweet_id": "a thread has no identity",
    "missing:author_handle": "a thread's author cannot be told apart",
}
