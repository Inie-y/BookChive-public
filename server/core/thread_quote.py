"""The post a tweet quotes: kept under the tweet as one marker line, `[quote-tweet: {json}]`, and drawn by the reader.

The JSON holds url, name, handle, date, text, images (addresses, or saved "images/..." files), quotes (the address of the
post the quoted one quotes in turn) and, when X translated the quoted post, translation ({"language", "text"}). As in a link card (core.link_card), `[ ] < > & *` are written as
\\u escapes, so the line survives every rule that runs over body text.
"""
from __future__ import annotations

import json
import re

from core.link_card import _ESCAPES

PREFIX = "[quote-tweet: "
LINE_RE = re.compile(r"^[ \t]*\[quote-tweet: (\{[^\[\]\n]*\})\][ \t]*$", re.MULTILINE)


def clean(quote: object) -> dict | None:
    """A quote worth keeping, or None: a post address, and only X's own picture addresses or saved files."""
    if not isinstance(quote, dict) or not re.match(r"https://(?:x|twitter)\.com/", str(quote.get("url") or "")):
        return None
    kept = {key: str(quote[key]) for key in ("url", "name", "handle", "date", "text") if quote.get(key)}
    images = [str(i) for i in quote.get("images") or []
              if re.match(r"https://(?:pbs|ton|video)\.twimg\.com/", str(i))
              or (str(i).startswith("images/") and ".." not in str(i))]
    if images:
        kept["images"] = images
    if re.match(r"https://(?:x|twitter)\.com/", str(quote.get("quotes") or "")):
        kept["quotes"] = str(quote["quotes"])
    translation = quote.get("translation")
    if isinstance(translation, dict) and translation.get("text"):
        kept["translation"] = {"language": str(translation.get("language") or ""), "text": str(translation["text"])}
    return kept if kept.get("text") or images else None


def marker(quote: dict) -> str:
    body = json.dumps(quote, ensure_ascii=False)
    # the object itself has two kinds of bracket (the picture list): written as escapes inside strings, and the list
    # as a "||"-joined string
    if isinstance(quote.get("images"), list):
        body = json.dumps({**quote, "images": "||".join(quote["images"])}, ensure_ascii=False)
    return PREFIX + "".join(_ESCAPES.get(ch, ch) for ch in body) + "]"


def parse(line: str) -> dict | None:
    """The quote a marker line holds, or None for any other line."""
    found = LINE_RE.fullmatch(str(line or "").strip())
    if not found:
        return None
    try:
        data = json.loads(found.group(1))
    except ValueError:
        return None
    if isinstance(data.get("images"), str):
        data["images"] = data["images"].split("||")
    return clean(data)


def shown(quote: dict, translated: bool) -> str:
    """The marker the reader gets: one text, the translation when asked for and there is one."""
    own = {key: value for key, value in quote.items() if key != "translation"}
    if translated and quote.get("translation"):
        own["text"] = quote["translation"]["text"]
    return marker(own)
