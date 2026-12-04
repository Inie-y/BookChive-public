"""
Title normalization policies: episode number display, adult marker stripping, display cleaning.

Moved from core/utils.py. There is NO adult detection here any more (user directive 2026-10-17, "아예 삭제해", after
Postype's detector went in 2026-09-25): the title-marker regex and the body keyword score are deleted. An adult verdict
only ever comes from a flag someone or something explicit set -- Postype's own flag, Joara's API flag, or the
`adult:` line a person confirmed in a manual upload -- and core/adult_policy.py is its single owner.
"""
import re
from typing import Any

# ── Title normalization ────────────────────────────────────────────────────────

def normalize_episode_number_display(title: Any) -> str:
    """Remove leading zeros from episode numbers. E.g. '001화' → '1화', '01~03화' → '1~3화'."""
    title = str(title or '')
    title = re.sub(
        r'(?<!\d)0+(\d+)\s*~\s*0*(\d+)(?=\s*(?:화|편)?(?:\s*(?:完|완결|끝|end))?\s*$)',
        lambda m: f'{int(m.group(1))}~{int(m.group(2))}',
        title, flags=re.IGNORECASE,
    )
    title = re.sub(
        r'(?<!\d)0+(\d+)\s*,\s*0*(\d+)(?=\s*(?:화|편)?(?:\s*(?:完|완결|끝|end))?\s*$)',
        lambda m: f'{int(m.group(1))}, {int(m.group(2))}',
        title, flags=re.IGNORECASE,
    )
    title = re.sub(
        r'(?<!\d)0+(\d+)(?=\s*(?:화|편|장|完|완결|끝|end)\s*$)',
        lambda m: str(int(m.group(1))),
        title, flags=re.IGNORECASE,
    )
    title = re.sub(r'(?:(?<=\s)|(?<=[-_]))0+(\d+)\s*$', lambda m: str(int(m.group(1))), title)
    return title


def strip_adult_for_compare(title: str) -> str:
    """Return title with adult markers removed, for comparison purposes."""
    title = re.sub(r'\[성인\]|\(성인\)|\[R18\]|\(R18\)|\[19\]|\(19\)|🔞', '', str(title), flags=re.IGNORECASE)
    return re.sub(r'\s+', ' ', title).strip()


_LEADING_ADULT_MARKER_RE = re.compile(r'^\s*(?:\[(?:성인|R18|19금?)\]|\((?:성인|R18|19금?)\)|🔞)\s*', re.IGNORECASE)


def strip_leading_adult_marker(title: Any) -> str:
    """Drop an adult marker at the START of a title ("[성인] x" -> "x"). The adult
    verdict lives in the adult flag, not in the title text. Other bracket tags
    and markers in the middle are left alone."""
    return _LEADING_ADULT_MARKER_RE.sub('', str(title or ''), count=1).strip()


def clean_display_title(title: Any, is_adult: bool = False) -> str:
    """Remove adult and platform markers from title, and normalize episode number zeros."""
    title = str(title or '')
    title = re.sub(r'\[성인\]|\(성인\)|\[R18\]|\(R18\)|\[19\]|\(19\)|🔞', '', title, flags=re.IGNORECASE)
    title = re.sub(r'^\[[^\]]+\]\s*', '', title)
    title = re.sub(r'^\([^)]+\)\s*', '', title)
    title = re.sub(r'\s+', ' ', title).strip()
    title = normalize_episode_number_display(title)
    return title.strip()
