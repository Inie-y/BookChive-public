"""Single owner of the "is this adult?" verdict.

Policy (user directive 2026-10-17, "아예 삭제해"): NOTHING GUESSES. The title-marker regex and the body keyword score that
used to fill in a verdict where no flag existed are deleted. A work is adult only when an explicit flag says so:
- Postype: Postype's own flag (`platform_adult`: API `adult` / `muteType == 'ADULT'`) and nothing else (2026-09-25).
- Joara: its API flag (`chk_rate` / `is_adult`), carried on the item as `adult`.
- Manual upload: the Adult box the person ticked in the import preview, stored as the raw file's `adult:` line.
- DC / general web: no platform flag exists, so they are not adult unless a person sets it in Edit.
After the first write the verdict lives in the raw file's front matter (`adult:`); a rebuild reads that line back
(`chunk_adult` / `resolve_chapter_adult`), it never re-derives it from the text.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.platform_sniff import is_postype_text
from core.text_parse import parse_front_matter_metadata


@dataclass(frozen=True)
class AdultVerdict:
    adult: bool
    source: str   # 'platform' | 'item-flag' | 'none'


def is_postype_platform(source_type: str = '', url: str = '') -> bool:
    return is_postype_text(f'{source_type} {url}')


def resolve_group_adult(items: list[dict[str, Any]], platform: str) -> AdultVerdict:
    """File/book-level verdict for the items being written together."""
    if platform == 'postype':
        flagged = any(bool(item.get('platform_adult')) for item in items)
        return AdultVerdict(flagged, 'platform' if flagged else 'none')
    if any(bool(item.get('adult')) for item in items):
        return AdultVerdict(True, 'item-flag')
    return AdultVerdict(False, 'none')


def front_matter_adult(header: str) -> bool | None:
    """The verdict already stored in a saved file's front matter, or None when
    the file carries none (old raw / no front matter)."""
    value = parse_front_matter_metadata(header).get('adult')
    if value is None:
        return None
    return str(value).strip().lower() == 'true'


def resolve_chapter_adult(*, stored: bool | None) -> bool:
    """Reader-side per-chapter verdict (feeds metadata.json / index.json, so it is what the Library UI badge shows):
    the file's stored verdict; a file with none is not adult."""
    return bool(stored)


def chunk_adult(*, postype: bool, platform_adult: bool, stored: bool) -> bool:
    """Per-chunk `adult` when re-parsing an existing raw file for a rebuild: Postype re-reads its platform flag, every
    other platform re-reads the `adult:` line stored in the raw file."""
    return bool(platform_adult) if postype else bool(stored)
