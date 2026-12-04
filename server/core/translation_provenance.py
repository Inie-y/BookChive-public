"""Where a crawled text came from when it was machine-translated, and its episode number: the one place that knows how these
travel through the file formats.

crawl chunk `platform_raw` -> flat header lines of the raw / library file (the simple header has no `platform_raw` block)
-> back into `platform_raw` when a library file is rebuilt from raw -> the `translation` / `episodeNo` fields of the reader's
book payload (the reader shows a "translated" notice from them).
"""
from __future__ import annotations

import json
from typing import Any

# (flat header key, platform_raw key)
HEADER_KEYS: tuple[tuple[str, str], ...] = (
    ("translated_from", "source_language"),
    ("translation_engine", "translation_engine"),
    ("translation_model", "translation_model"),
    ("source_title", "source_title"),
    ("source_series_title", "source_series_title"),
    ("episode_no", "episode_no"),
    ("episode_total", "episode_total"),
    ("work_info", "work_info"),                 # the source site's own "details" (a JSON object on one header line)
    ("site_name", "site_name"),                 # an ordinary web page's publisher name
)


def header_lines(platform_raw: Any, yaml_value: Any) -> list[str]:
    """Flat `key: value` lines for a header. The episode number and the site's name / details are kept for any crawled work; the rest only when the text was translated."""
    if not isinstance(platform_raw, dict):
        return []
    translated = bool(platform_raw.get("translation_engine"))
    lines: list[str] = []
    for key, raw_key in HEADER_KEYS:
        value = platform_raw.get(raw_key)
        if value in (None, "", {}) or not (translated or key.startswith("episode_") or key in ("work_info", "site_name")):
            continue
        lines.append(f"{key}: {yaml_value(json.dumps(value, ensure_ascii=False) if key == 'work_info' else value)}")
    return lines


def platform_raw_from_header(front: dict[str, Any]) -> dict[str, Any]:
    """The `platform_raw` values a parsed header carries (empty when it has none), numbers as numbers."""
    nested = front.get("platform_raw")                  # the full header keeps them in a platform_raw block
    nested = nested if isinstance(nested, dict) else {}
    out: dict[str, Any] = {}
    for key, raw_key in HEADER_KEYS:
        value = front.get(key)
        if value in (None, ""):
            value = nested.get(raw_key)
        if value in (None, ""):
            continue
        if key == "work_info":
            decoded = _as_dict(value)
            if decoded:
                out[raw_key] = decoded
            continue
        out[raw_key] = _as_int(value) if key.startswith("episode_") else str(value)
    return {k: v for k, v in out.items() if v is not None}


def reader_fields(front: dict[str, Any]) -> dict[str, Any]:
    """What the reader's book payload gets: {"translation": {...}} when machine-translated, plus episodeNo / episodeTotal."""
    raw = platform_raw_from_header(front)
    fields: dict[str, Any] = {}
    if raw.get("translation_engine"):
        fields["translation"] = {
            "from": raw.get("source_language", ""), "engine": raw["translation_engine"], "model": raw.get("translation_model", ""),
            "sourceTitle": raw.get("source_title", ""), "sourceSeriesTitle": raw.get("source_series_title", ""),
        }
    if isinstance(raw.get("work_info"), dict):
        fields["workInfo"] = raw["work_info"]
    if isinstance(raw.get("episode_no"), int):
        fields["episodeNo"] = raw["episode_no"]
    if isinstance(raw.get("episode_total"), int):
        fields["episodeTotal"] = raw["episode_total"]
    return fields


def _as_dict(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        return value
    try:
        decoded = json.loads(str(value))
    except ValueError:
        return None
    return decoded if isinstance(decoded, dict) else None


def _as_int(value: Any) -> int | None:
    try:
        return int(str(value).strip())
    except ValueError:
        return None
