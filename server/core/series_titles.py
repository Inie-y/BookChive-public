"""Which series titles are worth showing to a person.

A registry series can carry an internal-looking title ("postype:100019", a bare number, its own id) when it was
created from a platform id. Those must never replace a book's real title on a Library series card or in the series
list. One rule, used by api/series.py (list / detail display title) and core/library_index.py (the persisted
`seriesTitle` of an index row).
"""
from __future__ import annotations

import re

_INTERNAL_SERIES_TITLE_RE = re.compile(r'^(?:postype|dcinside|dc|custom|joara|kakao|naver|web):[\w:.-]+$', re.I)


def is_internal_series_title(value: object, series_id: str) -> bool:
    text = str(value or '').strip()
    if not text:
        return True
    if text == series_id:
        return True
    if _INTERNAL_SERIES_TITLE_RE.match(text):
        return True
    if re.fullmatch(r'\d+', text):
        return True
    return False
