"""
HTML attribute/metadata extraction and URL normalization.

Moved from core/utils.py — these belong together as an HTML parsing domain unit:
  - normalize_extracted_url: convert href/src to absolute URL
  - html_attr_value: extract attribute value from HTML tag string
  - html_meta_map: parse <meta> tags into {name: content} dict
  - html_title: extract <title> text from HTML
"""
import html as _html
import re
from typing import Any
from urllib.parse import urljoin


def normalize_extracted_url(value: Any, base_url: str) -> str:
    """Normalize an HTML href/src attribute value to an absolute URL.

    Returns empty string if the value has no valid http(s) scheme after resolution.
    """
    value = _html.unescape(str(value or '')).strip()
    if not value:
        return ''
    if value.startswith(('javascript:', '#', 'data:', 'mailto:', 'tel:')):
        return ''
    value = urljoin(base_url, value)
    value = re.sub(r'[\s)\],.;]+$', '', value)
    if not re.match(r'^https?://', value, flags=re.IGNORECASE):
        return ''
    return value


def html_attr_value(tag_text: str, attr_name: str) -> str:
    """Extract an attribute value from an HTML tag string."""
    m = re.search(r'\s' + re.escape(attr_name) + r'\s*=\s*["\']([^"\']*)["\']',
                  tag_text, flags=re.IGNORECASE | re.DOTALL)
    if not m:
        return ''
    return _html.unescape(m.group(1)).strip()


def html_meta_map(text: str) -> dict:
    """Parse <meta> tags from HTML into a {property/name: content} dict."""
    result = {}
    for m in re.finditer(r'<meta\b[^>]*>', text or '', flags=re.IGNORECASE | re.DOTALL):
        tag = m.group(0)
        key = html_attr_value(tag, 'property') or html_attr_value(tag, 'name') or html_attr_value(tag, 'itemprop')
        value = html_attr_value(tag, 'content')
        if key and value:
            result[key.casefold()] = value
    return result


def html_title(text: str) -> str:
    """Extract <title> text from HTML."""
    m = re.search(r'<title[^>]*>(.*?)</title>', text or '', flags=re.IGNORECASE | re.DOTALL)
    if not m:
        return ''
    return re.sub(r'\s+', ' ', _html.unescape(re.sub(r'<[^>]+>', ' ', m.group(1)))).strip()
