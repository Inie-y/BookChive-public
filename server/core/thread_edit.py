"""What the user changed in a saved thread: its facts (title, author, tags ...) and the text of single posts.

A thread is a book built from data/raw/*.thread.txt on every request, with no library/ entry to edit. The changes are kept
in the thread's override file and laid over the built book, so a re-crawl neither undoes them nor hides new posts. Post
text is kept per post id ("thread_edits").
"""
from __future__ import annotations

import re

from core.overrides import load_override, save_override

META_FIELDS = ("title", "subtitle", "author", "adult", "tags", "fandom", "pairing", "date", "source")
BETWEEN_POSTS = "\n\n" + "─" * 22 + "\n\n"          # what the merged text of a thread has between two posts
_POST = re.compile(r"(?m)^\[tweet_id: (\d+)\][ \t]*$")
_DATE = re.compile(r"\A\s*(\[tweet_date: [^\]\n]*\])[ \t]*\n?")
_TRAILING_RULE = re.compile(r"(?:\n[ \t]*─{10,}[ \t]*)+\s*\Z")


def meta_overrides(book_id: str, own: dict | None = None) -> dict:
    """The user's facts for a thread, in the shape of its book metadata."""
    own = load_override(book_id) if own is None else own
    found = {key: own[key] for key in META_FIELDS if own.get(key) is not None}
    if found.get("author"):      # credited to someone else: the posting account's name and picture are not theirs
        found.update(displayName=found["author"], authorHandle="", authorAvatar="")
    return found


def edits_of(book_id: str) -> dict[str, str]:
    return dict(load_override(book_id).get("thread_edits") or {})


def posts(body: str, first_id: str) -> list[list[str]]:
    """[[post id, date marker line or "", text]] of a thread's merged text; the first post has no marker of its own."""
    pieces = _POST.split("\n" + body)
    found = []
    for post_id, raw in [(str(first_id), pieces[0]), *zip(pieces[1::2], pieces[2::2])]:
        dated = _DATE.match(raw)
        text = raw[dated.end():] if dated else raw
        found.append([post_id, dated.group(1) if dated else "", _TRAILING_RULE.sub("", text).strip()])
    return found


def apply(body: str, first_id: str, edits: dict[str, str]) -> str:
    """The merged text with the user's version of each edited post."""
    if not edits:
        return body
    parts = []
    for n, (post_id, date, text) in enumerate(posts(body, first_id)):
        marker = f"[tweet_id: {post_id}]\n" + (f"{date}\n" if date else "") if n else ""
        parts.append(marker + edits.get(post_id, text))
    return BETWEEN_POSTS.join(parts)


def _same(text: str) -> str:
    return re.sub(r"\n{2,}", "\n", "\n".join(line.rstrip() for line in text.strip().splitlines()))


def save_text(book_id: str, shown: str, edited: str, first_id: str) -> int:
    """Keep the posts that differ between the text the reader shows and the edited one; the number of them.
    ValueError when the lines that tell the posts apart were changed."""
    before = {post_id: text for post_id, _, text in posts(shown, first_id)}
    after = posts(edited.replace("\r\n", "\n"), first_id)
    if [post_id for post_id, _, _ in after] != list(before):
        raise ValueError("Keep the [tweet_id: ...] lines as they are: they tell the posts apart. "
                         "To remove a post, delete it in the reader.")
    changed = {post_id: text for post_id, _, text in after if _same(text) != _same(before[post_id])}
    if changed:
        save_override(book_id, {"thread_edits": {**edits_of(book_id), **changed}})
    return len(changed)
