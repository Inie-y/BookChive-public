"""Follow a log file the way `tail -f` does, for the control panel's live log pane.

Each read_new() returns the complete lines written since the last call. A line the writer has not finished yet waits
for its newline, a truncated or replaced file is read again from the start, and undecodable bytes never raise.
"""
from __future__ import annotations

from pathlib import Path


class LogTail:
    def __init__(self, path: Path | str, tail_bytes: int = 2048) -> None:
        self.path = Path(path)
        self._tail_bytes = tail_bytes
        self._pos: int | None = None          # None until the first successful read (then: start near the end)
        self._partial = b''

    def read_new(self) -> list[str]:
        try:
            size = self.path.stat().st_size
        except OSError:
            self._pos, self._partial = None, b''
            return []
        skip_first = False
        if self._pos is None:
            self._pos = max(0, size - self._tail_bytes)
            skip_first = self._pos > 0        # started mid-file: the first line is cut in half
        elif size < self._pos:                # truncated / replaced
            self._pos, self._partial = 0, b''
        if size == self._pos:
            return []
        try:
            with open(self.path, 'rb') as fh:
                fh.seek(self._pos)
                chunk = fh.read(size - self._pos)
        except OSError:
            return []
        self._pos += len(chunk)
        data = self._partial + chunk
        *complete, self._partial = data.split(b'\n')
        if skip_first and complete:
            complete = complete[1:]
        lines = (raw.decode('utf-8', errors='replace').rstrip('\r') for raw in complete)
        return [line for line in lines if line.strip()]
