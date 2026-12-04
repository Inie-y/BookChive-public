"""Normalise the source's "when was this post written" value.

Crawlers store whatever the source reports: Postype's API publishedAt is unix
seconds as a string; other paths carry 'YYYY.MM.DD', 'YYYY-MM-DD' or ISO text.
The library index exposes one shape so the frontend can format it:
  - an epoch value or a timezone-aware ISO string -> UTC "YYYY-MM-DDTHH:MM:SSZ"
  - a date-only / naive-time string               -> "YYYY-MM-DD"
  - anything missing or implausible               -> "" (never a guess)
"""
import re
from datetime import datetime, timezone
from typing import Any

# Epoch values outside 2000-01-01 .. 2100-01-01 are not post dates (ids,
# counters, garbage); reject them instead of showing 1970 or year 5138.
_MIN_EPOCH = 946_684_800
_MAX_EPOCH = 4_102_444_800
_DATE_RE = re.compile(r"^(\d{4})[-./](\d{1,2})[-./](\d{1,2})(?:[T\s].*)?$")


def _epoch_to_iso(seconds: float) -> str:
    if not (_MIN_EPOCH <= seconds <= _MAX_EPOCH):
        return ""
    return datetime.fromtimestamp(seconds, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_published_at(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    text = str(value).strip()
    if not text:
        return ""
    if re.fullmatch(r"\d+(\.\d+)?", text):
        number = float(text)
        if number >= 1e11:  # milliseconds
            number /= 1000
        return _epoch_to_iso(number)
    # Timezone-aware ISO ("...Z" / "+09:00"): convert to UTC.
    if re.search(r"(Z|[+-]\d{2}:?\d{2})$", text) and "T" in text:
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return ""
        if parsed.tzinfo is not None:
            return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    m = _DATE_RE.match(text)
    if not m:
        return ""
    year, month, day = (int(g) for g in m.groups())
    try:
        datetime(year, month, day)
    except ValueError:
        return ""
    if not 2000 <= year <= 2100:
        return ""
    return f"{year:04d}-{month:02d}-{day:02d}"


def earliest_published_at(chapters: Any) -> str:
    """Oldest normalised `published_at` across a book's chapters ('' if none).
    A merged book's written date is its first chapter's."""
    best = ""
    best_key: tuple[float, str] | None = None
    for chapter in chapters or []:
        if not isinstance(chapter, dict):
            continue
        normalized = normalize_published_at(chapter.get("published_at"))
        if not normalized:
            continue
        key_text = normalized if "T" in normalized else normalized + "T00:00:00Z"
        key = (datetime.fromisoformat(key_text.replace("Z", "+00:00")).timestamp(), normalized)
        if best_key is None or key < best_key:
            best, best_key = normalized, key
    return best


_LINK_SECTION_RE = re.compile(r"\[(?:chapter links|챕터 링크)\]\r?\n(.*?)(?:\n\s*\n|\Z)", re.DOTALL)
_LINK_DATE_RE = re.compile(r"^\s*(\d+)\.\s+\S+.*?(?:date|날짜):\s*(\S+)", re.MULTILINE)


def chapter_link_dates(toc_text: str) -> dict[int, str]:
    """{1-based chapter number: raw date} from the human-readable "[챕터 링크]"
    section of an older raw/output header ("  1. <url>  날짜:1642859677
    조회수:6,234"). That section is never parsed as metadata, so without this a
    rebuild loses the post date it alone carries. Chapters without a 날짜 are
    simply absent."""
    section = _LINK_SECTION_RE.search(str(toc_text or ""))
    if not section:
        return {}
    return {int(num): date for num, date in _LINK_DATE_RE.findall(section.group(1))}


def with_link_dates(chapter_meta: list[dict], toc_text: str) -> list[dict]:
    """chapter_meta (per-chapter front-matter dicts, index = chapter - 1) with
    `published_at` filled from the link section wherever the chapter has none.
    Never overrides a date the structured front matter already provides."""
    dates = chapter_link_dates(toc_text)
    if not dates:
        return chapter_meta
    merged = [dict(m) for m in chapter_meta]
    while len(merged) < max(dates):
        merged.append({})
    for number, date in dates.items():
        slot = merged[number - 1]
        if not (slot.get("published_at") or slot.get("date")):
            slot["published_at"] = date
    return merged


_FRONT_PUBLISHED_RE = re.compile(r'^published_at:[ \t]*"?([^"\n]+?)"?[ \t]*$', re.MULTILINE)


def front_matter_published_at(toc_text: str) -> str:
    """File-level `published_at:` from the YAML front matter ('' if absent).
    core.text_parse's front-matter projection only keeps known keys, so this
    one is read directly; scoped to the block before the closing '---'."""
    text = str(toc_text or "")
    if not text.startswith("---"):
        return ""
    end = text.find("\n---", 3)
    block = text[: end if end != -1 else 3000]
    m = _FRONT_PUBLISHED_RE.search(block)
    return m.group(1).strip() if m else ""
