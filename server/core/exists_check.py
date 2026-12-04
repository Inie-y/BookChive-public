""""Is this URL already saved?" for a whole list at once (the popup's bulk check, 400+ links of a series).

The one-URL answer (native_host._handle_check_exists) lists the library folder, may list raw/, and reads ALL of library/index.json
(~40 MB) for every URL: 0.34 s each, 2.5 minutes for a 436-episode work before anything starts. This does the same lookups with one
folder listing of each, one read of the index and one JSON read per book that exists. Same answers, same fields, `heal` never
(a bulk check only reports a book the index does not list).
"""
from __future__ import annotations

import json
import os
import re
from bisect import bisect_left
from typing import Any, Iterator

from core import settings
from core import book_meta_store
from core.library_store import _source_key_prefix, generate_file_id

_ID_RE = re.compile(r'"id": "((?:[^"\\]|\\.)*)"')


def _starting_with(sorted_names: list[str], prefix: str) -> Iterator[str]:
    i = bisect_left(sorted_names, prefix)
    while i < len(sorted_names) and sorted_names[i].startswith(prefix):
        yield sorted_names[i]
        i += 1


class ExistsLookup:
    """Reads the library folder, raw/ and the index once; `check(url)` then answers from memory."""

    def __init__(self) -> None:
        self.library = settings.LIBRARY_DIR
        self.raw = settings.RAW_DIR
        try:
            self._library_names = sorted(os.listdir(self.library))
        except OSError:
            self._library_names = []
        try:
            self._raw_ids = sorted(n[:-4] for n in os.listdir(self.raw) if n.endswith(".txt"))
        except OSError:
            self._raw_ids = []
        self._library_set = set(self._library_names)
        self._meta_ids = book_meta_store.ids()
        try:
            text = (self.library / "index.json").read_text(encoding="utf-8")
        except OSError:
            text = ""
        self._indexed = set(_ID_RE.findall(text))

    def _has_metadata(self, file_id: str) -> bool:
        return file_id in self._library_set and file_id in self._meta_ids

    def _listed(self, file_id: str) -> bool:
        return json.dumps(file_id)[1:-1] in self._indexed

    def check(self, url: str) -> dict[str, Any]:
        file_id = generate_file_id(url)
        if not self._has_metadata(file_id):
            prefix = _source_key_prefix(url)
            found = next((n for n in _starting_with(self._library_names, prefix) if self._has_metadata(n)), "") if prefix else ""
            if not found:
                return self._raw_only(url, file_id, prefix)
            file_id = found
        title = ""
        meta = book_meta_store.read(file_id) or {}
        title = str((meta.get("book") or {}).get("title") or "")
        answer: dict[str, Any] = {"ok": True, "exists": True, "file_id": file_id, "title": title}
        if not self._listed(file_id):
            answer["unindexed"] = True
        return answer

    def _raw_only(self, url: str, exact_file_id: str, prefix: str) -> dict[str, Any]:
        raw_id = next(_starting_with(self._raw_ids, prefix), "") if prefix else ""
        if not raw_id:
            return {"ok": True, "exists": False, "file_id": exact_file_id}
        title = ""
        try:
            from core.raw_metadata import split_front_matter
            meta, _ = split_front_matter((self.raw / f"{raw_id}.txt").read_text(encoding="utf-8"))
            title = str((meta or {}).get("title") or "")
        except (OSError, ValueError):
            pass
        return {"ok": True, "exists": True, "raw_only": True, "file_id": raw_id, "title": title}
