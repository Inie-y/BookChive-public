"""When a thread was saved here. (When it was posted: core.thread_format.thread_root_published_at.)"""
from __future__ import annotations

import re
import time
from collections.abc import Sequence
from pathlib import Path

from core.identity import first_registered_at

_SUFFIX = ".thread.txt"
_CAPTURE_DATE_RE = re.compile(r"^Date: (\d{4}-\d{2}-\d{2})\s*$", re.M)


def thread_first_added_ms(paths: Sequence[Path]) -> int:
    """Epoch ms the thread was first saved, from the earliest record there is; 0 when there is none.

    The file's mtime is not one: a rewrite or a move to another computer resets it. Two records survive that: the "Date:"
    line the capture writes into each file (a day) and the identity registration (a time, but the day of the move for a
    thread registered only then). The registration wins when it is not later than the capture day."""
    registered = first_registered_at([p.name.removesuffix(_SUFFIX) for p in paths])
    days = [m.group(1) for p in paths if (m := _CAPTURE_DATE_RE.search(p.read_text(encoding="utf-8", errors="replace")))]
    captured = min(days, default="")
    if registered and (not captured or time.strftime("%Y-%m-%d", time.localtime(registered)) <= captured):
        return registered * 1000
    if not captured:
        return 0
    return int(time.mktime(time.strptime(f"{captured} 12", "%Y-%m-%d %H"))) * 1000
