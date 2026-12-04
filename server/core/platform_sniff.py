"""Single definition of the platform hint tables (devlogs/TODO.md, 2026-09-25:
"Three 'is this Postype?' sniffs and two same-named front-matter parsers").

core.output.source_platform_from_item and core.adult_policy.is_postype_platform
each carried their own copy of the same Postype alias list -- a new alias
(another Postype domain) meant editing both, with no guard against them
drifting apart. Dependency-free (stdlib only) on purpose, so neither module
gains a new import edge.

mobile_reader.py's saved-file sniff (`_is_postype_text`) is a separate
concern -- it builds a haystack from several possible header field spellings
before delegating the final check to core.adult_policy.is_postype_platform,
which now delegates here in turn.

The two parse_front_matter_metadata() copies (mobile_reader.py /
core/text_parse.py) are NOT unified here -- that was investigated and
rejected earlier: core's copy returns a differently-shaped, passthrough-
transformed dict, not the raw parsed one (see
tests/test_parse_book_header_fields.py's
test_pairing_multiline_list_parses_identically_in_both_front_matter_copies).
"""
from __future__ import annotations

POSTYPE_HINTS: tuple[str, ...] = ('postype', 'posty.pe', '포스타입')
JOARA_HINTS: tuple[str, ...] = ('joara', '조아라')
DCINSIDE_HINTS: tuple[str, ...] = ('dcinside', 'gall.dcinside', '디시')


def platform_of(source_type: str | None = '', url: str | None = '', source_url: str | None = '') -> str:
    """Best-effort platform name from an item's own source_type/url/source_url
    fields. Falls back to source_type verbatim when nothing matches, else ''."""
    text = ' '.join(str(x or '') for x in (source_type, url, source_url)).casefold()
    if any(h in text for h in POSTYPE_HINTS):
        return 'postype'
    if any(h in text for h in JOARA_HINTS):
        return 'joara'
    if any(h in text for h in DCINSIDE_HINTS):
        return 'dcinside'
    return str(source_type or '')


def is_postype_text(text: str) -> bool:
    """True if `text` (any already-joined haystack) names Postype."""
    haystack = str(text or '').casefold()
    return any(h in haystack for h in POSTYPE_HINTS)
