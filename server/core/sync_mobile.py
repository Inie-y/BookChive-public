"""One full "make the phone current" pass, shared by `manage.py sync-mobile` and
`manage.py sync-watch` so the manual command and the automatic one can never
diverge.

R2 bodies first, then the D1 book list: the list is what the mobile app renders,
so it must never reference a book whose body is not in R2 yet.
"""
from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass
class SyncResult:
    ok: bool           # False on no_token or any R2 error (the next run retries)
    reason: str        # "ok" | "no_token" | "r2_errors"
    errors: int
    seconds: float


def run_sync_mobile(workers: int = 10, full: bool = False) -> SyncResult:
    from cloudflare_sync import push_all_books_to_r2
    from api.cloud_sync import _push_books_if_enabled

    started = time.monotonic()
    r2 = push_all_books_to_r2(workers=workers)
    r2_done = time.monotonic()
    if r2.get('reason') == 'no_token':
        return SyncResult(False, 'no_token', 0, time.monotonic() - started)
    # Pictures the user set by hand go up before the rows and snapshots that point at them.
    from core.custom_image_push import push_custom_images
    custom_failed = push_custom_images()[1]
    # wait=True: the caller may exit right after, which would kill a daemon thread.
    # Only changed D1 rows are sent (cloudflare_sync.push_books); full=True re-sends every row.
    if full:
        _push_books_if_enabled(wait=True, only_changed=False)
    else:
        _push_books_if_enabled(wait=True)
    books_done = time.monotonic()
    # your-domain.example cannot compute merge suggestions; give it the PC's list. Never fatal: the
    # book sync above already succeeded and the next pass retries.
    from core import series_snapshot, suggestion_snapshot
    suggestion_snapshot.push_suggestions_if_changed()
    suggestions_done = time.monotonic()
    # Same for the series list and each series' detail, so the phone's Series screen works while the PC is off.
    series_snapshot.push_series_if_changed()
    finished = time.monotonic()
    # One line per pass: a no-change sync once took 190 s and the log showed only the R2 phase.
    print(f'[sync] phases: r2 {r2_done - started:.0f}s, books {books_done - r2_done:.0f}s, '
          f'suggestions {suggestions_done - books_done:.0f}s, series {finished - suggestions_done:.0f}s', flush=True)
    errors = int(r2.get('errors', 0) or 0) + custom_failed
    return SyncResult(errors == 0, 'ok' if errors == 0 else 'r2_errors', errors, finished - started)
