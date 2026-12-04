"""A built book as its parts: the header, and one chapter after another.

The store keeps these parts (core.book_body_store: one row per chapter), and everything that reads or edits chapters works
on them. A rule line ("────") is only how the parts are written as one text -- a raw file, an exported or trashed
output.txt, the text the renderer hands over -- so it is read and written here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

RULE = "─" * 40
_BOUNDARY = re.compile(r"\n\s*─{20,}\s*\n")
_RULE_LINE = re.compile(r"(?m)^([ \t]*)─{20,}([ \t]*)$")       # a line that would read back as a boundary
_BETWEEN = f"\n\n{RULE}\n\n"


@dataclass
class Chapter:
    heading: str                 # the first line, usually "3. Title"
    body: str = ""               # everything under it, as written (it begins with the blank line)

    @classmethod
    def titled(cls, heading: str, text: str) -> "Chapter":
        text = text.rstrip()
        return cls(heading, f"\n{text}" if text else "")

    @property
    def section(self) -> str:
        return f"{self.heading}\n{self.body}" if self.body else self.heading


@dataclass
class BookDoc:
    header: str                  # front matter and contents list; the whole text when there are no chapters
    chapters: list[Chapter] = field(default_factory=list)


def split(text: str, maxsplit: int = 0) -> list[str]:
    """The pieces of a text between its rule lines, as written: the header first. A rule on the first or last line counts."""
    pieces = _BOUNDARY.split(f"\n{text}\n", maxsplit)
    pieces[0] = pieces[0].removeprefix("\n")
    pieces[-1] = pieces[-1].removesuffix("\n")
    return pieces


def from_text(text: str) -> BookDoc:
    parts = [part.strip() for part in _BOUNDARY.split(text) if part.strip()]
    if len(parts) < 2:
        return BookDoc(text)
    chapters = []
    for part in parts[1:]:
        heading, _, body = part.partition("\n")
        chapters.append(Chapter(heading, body))
    return BookDoc(parts[0], chapters)


def to_text(doc: BookDoc) -> str:
    if not doc.chapters:
        return doc.header
    # a rule drawn inside a chapter is kept one character short, so the text reads back as the same chapters
    sections = [_RULE_LINE.sub(lambda m: m.group(1) + "─" * 19 + m.group(2), c.section) for c in doc.chapters]
    return doc.header + _BETWEEN + _BETWEEN.join(sections) + f"\n\n{RULE}\n"
