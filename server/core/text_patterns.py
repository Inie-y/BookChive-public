"""Small shared regex patterns used across crawl/link/merge modules.

URL_RE started as an identical literal copied into text_extractor.py,
core/link_collector.py (twice, in two different functions), core/merge.py,
and core/blocked_urls.py -- five copies of the same "extract a bare URL from
free text" pattern with no shared source (devlogs/TODO.md [Dup]). Import it
from here instead of redefining it.
"""
import re

URL_RE = re.compile(r'https?://[^\s<>"\'\]\)]+', re.IGNORECASE)

# Postype's own "no image set" placeholder (its generic empty_thumbnail /
# avatar_blank / blog_blank assets). Was independently re-defined in
# core/postype_http.py, scripts/scan_blank_author_avatar.py, and
# scripts/scan_blank_cover_placeholders.py -- see devlogs/TODO.md [Bug,
# 원인 확정] for the incident (111 covers + 200 avatars silently stored this
# placeholder as if it were real) that this duplication traces back to.
# extensions/bookchive/content_extract_article.js keeps its own JS copy
# (BLANK_IMAGE_RE) since it can't import Python.
BLANK_PLACEHOLDER_RE = re.compile(r'avatar_blank|blog_blank|empty_thumbnail', re.IGNORECASE)

# A URL that is a real animated gif (extension at the end, query string/
# fragment allowed). Used by core/html_render.py to classify <img> markers
# at crawl time -> [움짤:] instead of [삽화:], so the download takes the
# transcode-to-mp4 path in core/image_store.py. See devlogs/TODO.md gif backend TODO.
GIF_URL_RE = re.compile(r'\.gif(?:[?#]|$)', re.IGNORECASE)
