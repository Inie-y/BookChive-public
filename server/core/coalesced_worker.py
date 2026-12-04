"""Run slow follow-up work after a request has answered, folding a burst of requests into at most two runs.

A save that has to rewrite a 14 MB index (1.7-4 s) must not keep the click waiting: the route stores the user's change,
answers, and hands the affected keys to a CoalescedWorker. One background thread drains a set of pending keys; keys that
arrive while a run is in flight are picked up by that same thread before it exits, so N quick saves cost at most two runs
instead of N. Used by api/series.py (index rows after a series edit) and api/books.py (index row after a book save).
"""
from __future__ import annotations

import threading
from collections.abc import Callable, Iterable


class CoalescedWorker:
    def __init__(self, process: Callable[[list[str]], None], name: str) -> None:
        # `process` is looked up at run time (tests replace it); it gets a sorted, de-duplicated batch of keys.
        self.process = process
        self._name = name
        self._lock = threading.Lock()
        self._pending: set[str] = set()
        self._thread: threading.Thread | None = None

    def add(self, keys: Iterable[str | None]) -> None:
        wanted = {str(key) for key in keys if key}
        if not wanted:
            return
        with self._lock:
            self._pending.update(wanted)
            if self._thread is not None:
                return                      # the running thread will pick these up before it exits
            self._thread = threading.Thread(target=self._drain, name=self._name, daemon=True)
            self._thread.start()

    def join(self, timeout: float | None = None) -> None:
        """Wait until nothing is pending or running (tests; shutdown)."""
        while True:
            with self._lock:
                thread = self._thread
            if thread is None:
                return
            thread.join(timeout)
            if timeout is not None:
                return

    def _drain(self) -> None:
        while True:
            with self._lock:
                batch = sorted(self._pending)
                self._pending.clear()
                if not batch:
                    self._thread = None     # decided under the lock: a later add() starts a new thread
                    return
            try:
                self.process(batch)
            except Exception as exc:        # one failed run must not stop later ones; it is reported, not swallowed
                print(f"[{self._name}] run failed for {len(batch)} key(s): {exc}")
