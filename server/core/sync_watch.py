"""sync-watch: push library changes to the phone automatically, without app.py.

Cloudflare sync used to run only from a few triggers (extension capture, some
manage.py commands, app.py start), so anything changed another way reached the
phone only after someone ran `sync-mobile` by hand (user report 2026-10-13).
The watcher notices a change in library/index.json -- rewritten by every library
change -- waits for the library to go quiet, then runs the same sync as
`sync-mobile`; failures back off and retry instead of crashing the loop.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Callable


def index_signature(index_path: Path | str) -> tuple[int, int] | None:
    """(mtime_ns, size) of library/index.json; None while it does not exist."""
    try:
        st = Path(index_path).stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def watch_signature(index_path: Path | str) -> tuple[object, object, object]:
    """What the watcher compares between ticks: the library index, the user's own pictures and the series registry
    (setting a picture or editing a series does not have to touch the index)."""
    from core.custom_images import custom_images_signature
    from core.series_registry import _read_series_dir_signature
    return index_signature(index_path), custom_images_signature(), _read_series_dir_signature()


class SyncWatcher:
    """Decides, one tick at a time, whether to sync. Clock, signature and sync are
    injected so every rule is testable without sleeping or touching the network."""

    def __init__(
        self,
        signature: Callable[[], object],
        sync: Callable[[], bool],
        *,
        debounce: float = 20.0,
        max_wait: float = 600.0,
        base_backoff: float = 60.0,
        max_backoff: float = 900.0,
        clock: Callable[[], float] = time.monotonic,
        log: Callable[..., None] = print,
    ) -> None:
        self._signature = signature
        self._sync = sync
        self._debounce = debounce
        self._max_wait = max_wait
        self._base_backoff = base_backoff
        self._max_backoff = max_backoff
        self._clock = clock
        self._log = log
        self.last_synced_sig: object = None
        self.synced_once = False
        self._pending_sig: object = None
        self._pending_since = 0.0
        self._first_pending_since: float | None = None
        self.failures = 0
        self.next_attempt_at = 0.0

    def tick(self) -> str:
        """One check. Returns 'idle' | 'waiting' | 'backoff' | 'synced' | 'failed'."""
        now = self._clock()
        if now < self.next_attempt_at:
            return 'backoff'
        sig = self._signature()
        if self.synced_once and sig == self.last_synced_sig:
            self._pending_sig = None
            self._first_pending_since = None
            return 'idle'
        if self._first_pending_since is None:
            self._first_pending_since = now
        if sig != self._pending_sig:
            self._pending_sig = sig
            self._pending_since = now
        # The very first pass catches up at once; later changes wait for quiet so a
        # crawl/rebuild that is still writing is not uploaded half-done -- but never longer
        # than max_wait: a long queue drain rewrites index.json every few seconds and would
        # otherwise keep new captures off the phone until the whole queue is done.
        quiet_enough = now - self._pending_since >= self._debounce
        waited_too_long = now - self._first_pending_since >= self._max_wait
        if self.synced_once and not quiet_enough and not waited_too_long:
            return 'waiting'
        try:
            ok = bool(self._sync())
        except Exception as exc:                      # never let one bad pass end the loop
            self._log(f'[sync-watch] sync raised: {exc}')
            ok = False
        if ok:
            # What we SAW before syncing: a write that landed during the upload
            # makes the signature differ next tick and triggers another pass.
            self.last_synced_sig = sig
            self.synced_once = True
            self._pending_sig = None
            self._first_pending_since = None
            self.failures = 0
            self.next_attempt_at = 0.0
            return 'synced'
        self.failures += 1
        wait = min(self._max_backoff, self._base_backoff * 2 ** (self.failures - 1))
        self.next_attempt_at = now + wait
        self._log(f'[sync-watch] sync failed ({self.failures} in a row); retrying in {wait:.0f}s')
        return 'failed'


class OpsLoop:
    """Runs the web-write command queue on its OWN thread.

    One sequential loop (ops, then sync) held the queue back whenever a sync ran: syncs took
    100-2064 s on the user's PC while ~190 queued deletes sat "Waiting" (2026-10-14). A failing
    pass is logged and never stops the loop."""

    def __init__(self, tick: Callable[[], object], interval: float, log: Callable[..., None] = print) -> None:
        self._tick = tick
        self._interval = interval
        self._log = log
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def run_once(self) -> None:
        try:
            self._tick()
        except Exception as exc:              # the queue must never stop the sync, nor the other way round
            self._log(f'command queue pass failed: {exc}')

    def _run(self) -> None:
        while not self._stop.is_set():
            self.run_once()
            self._stop.wait(self._interval)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name='sync-watch-ops', daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)


class SingleInstance:
    """OS-level lock held for the life of the process (released by the OS if it
    dies), so two watchers never upload at once."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._fh = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, 'a+b')
        try:
            if os.name == 'nt':
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        self._fh = fh
        return True

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if os.name == 'nt':
                import msvcrt
                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fh, fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            self._fh.close()
            self._fh = None


class Heartbeat:
    """Calls `write` every `interval` seconds on its own thread until stopped.

    A pass can block the main loop for minutes (first catch-up sync, a slow R2
    upload); the status file's last_check_at must keep moving anyway, or a busy
    watcher is reported as "not running"."""

    def __init__(self, write: Callable[[], None], interval: float = 15.0) -> None:
        self._write = write
        self._interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name='sync-watch-heartbeat', daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            self._write()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)


def attach_log_if_headless(log_path: Path | str, stdout=None, stderr=None):
    """Under pythonw (Scheduled Task, no console) stdout/stderr are None and every
    print goes nowhere. Give such a process a log file to write to instead, so a
    hidden watcher can be diagnosed. A process that has a console is untouched.
    Returns the (stdout, stderr) pair to use."""
    if stdout is not None and stderr is not None:
        return stdout, stderr
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = open(path, 'a', encoding='utf-8', buffering=1)
    return (stdout if stdout is not None else stream), (stderr if stderr is not None else stream)


def watcher_health(status_path: Path | str, now: float | None = None, stale_after: float = 120.0) -> dict:
    """Is the watcher alive? Reads the heartbeat it writes every pass.

    state: "never_run" | "running" | "failing" (alive, last sync failed) | "stale"
    (heartbeat older than stale_after: the process is gone or hung)."""
    now = time.time() if now is None else now
    try:
        data = json.loads(Path(status_path).read_text(encoding='utf-8'))
        beat = float(data['last_check_at'])
    except (OSError, ValueError, KeyError, TypeError):
        return {'state': 'never_run', 'age_seconds': None,
                'message': 'sync-watch has never run (start it: python server/manage.py sync-watch)'}
    age = int(now - beat)
    if age > stale_after:
        return {'state': 'stale', 'age_seconds': age,
                'message': f'sync-watch is not running (last heartbeat {age}s ago); changes are NOT reaching the phone'}
    if data.get('last_ok') is False:
        streak = int(data.get('consecutive_failures') or 0)
        return {'state': 'failing', 'age_seconds': age,
                'message': f"sync-watch is running but its last sync failed ({data.get('last_reason')}, {streak} in a row)"}
    return {'state': 'running', 'age_seconds': age, 'message': f'sync-watch is running (heartbeat {age}s ago)'}


def _write_status(path: Path, payload: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + '.tmp')
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(tmp, path)
    except OSError:
        pass            # status is informational; never fail the watcher over it


_PULL_EVERY = 10.0
_last_pull_at = float('-inf')


def pull_due(log: Callable[[str], None], *, clock: Callable[[], float] = time.monotonic,
             pull: Callable[[], dict] | None = None, every: float = _PULL_EVERY) -> bool:
    """Take what the phone saved in D1 (highlights, notes, memo / rating / starred, continue reading)
    at most once per `every` seconds. Until now only app.py's STARTUP read it, so with the PC running the phone's
    records waited for a restart. A failing pass is logged and never stops the queue. True when a pull ran."""
    global _last_pull_at
    now = clock()
    if now - _last_pull_at < every:
        return False
    _last_pull_at = now
    try:
        if pull is None:
            import cloudflare_sync
            pull = cloudflare_sync.pull_phone_changes
        result = pull()
    except Exception as exc:
        log(f'pull from the phone failed: {exc}')
        return True
    if result.get('ok') is False:
        log('pull from the phone: the Worker did not answer, will retry')
        return True
    took = []
    if result.get('annotations'):
        took.append(f"{len(result['annotations'])} highlight/note/bookmark row(s)")
    if result.get('meta_edits'):
        took.append(f"{len(result['meta_edits'])} memo/rating/starred edit(s)")
    if result.get('state_merged'):
        took.append('reading progress')
    if result.get('queue'):
        took.append(f"{len(result['queue'])} crawl link(s)")
    if took:
        log('pulled from the phone: ' + ', '.join(took))
    return True


_HEAL_EVERY = 1800.0
_last_heal_at = float('-inf')


def series_heal_due(log: Callable[[str], None], *, clock: Callable[[], float] = time.monotonic,
                    heal: Callable[[], int] | None = None, every: float = _HEAL_EVERY) -> bool:
    """Repair index rows whose series fields no longer match the series registry, at most once per `every`
    seconds (the first call runs at once). A series edit made while another process holds the index lock can
    lose its index refresh; sync-watch is the process that stays up, so it is the one that notices (2026-10-21,
    see core.library_index.find_stale_series_rows). A failing pass is logged and tried again next time. True when it ran."""
    global _last_heal_at
    now = clock()
    if now - _last_heal_at < every:
        return False
    _last_heal_at = now
    try:
        if heal is None:
            from core.library_index import heal_stale_series_rows
            heal = heal_stale_series_rows
        healed = heal()
    except Exception as exc:
        log(f'series field check failed: {exc}')
        return True
    if healed:
        log(f'repaired the series fields of {healed} index row(s)')
    return True


_RECONCILE_EVERY = 1800.0
_last_reconcile_at = float('-inf')


def annotations_reconcile_due(log: Callable[[str], None], *, clock: Callable[[], float] = time.monotonic,
                              reconcile: Callable[[], dict] | None = None, every: float = _RECONCILE_EVERY) -> bool:
    """Push the highlights / notes the site lacks, at most once per `every` seconds (the first call runs at once):
    an annotation is pushed only when edited, so one failed push stayed missing for good. True when it ran."""
    global _last_reconcile_at
    now = clock()
    if now - _last_reconcile_at < every:
        return False
    _last_reconcile_at = now
    try:
        if reconcile is None:
            from core.annotation_reconcile import reconcile as run_reconcile
            reconcile = run_reconcile
        result = reconcile()
    except Exception as exc:
        log(f'annotation check failed: {exc}')
        return True
    if result.get('ok') is False:
        log('annotation check: the Worker did not answer, will retry')
    elif result.get('pushed') or result.get('failed'):
        log(f"sent {result.get('pushed', 0)} missing highlight/note row(s) to the site" + (f", {result['failed']} failed" if result.get('failed') else ''))
    return True


_PRUNE_EVERY = 86400.0
_last_prune_at = float('-inf')


def backup_prune_due(log: Callable[[str], None], *, clock: Callable[[], float] = time.monotonic,
                     prune: Callable[[], int] | None = None, every: float = _PRUNE_EVERY) -> bool:
    """Delete backups older than the retention setting, at most once per `every` seconds (the first call runs at
    once). Nothing ran this on its own, so old backups piled up. True when it ran."""
    global _last_prune_at
    now = clock()
    if now - _last_prune_at < every:
        return False
    _last_prune_at = now
    try:
        if prune is None:
            from core.backup_prune import prune_configured_backups
            prune = prune_configured_backups
        deleted = prune()
    except Exception as exc:
        log(f'deleting old backups failed: {exc}')
        return True
    if deleted:
        log(f'deleted {deleted} old backup file(s)')
    return True


_PAIRINGS_EVERY = 1800.0
_last_pairings_at = float('-inf')


def pairings_due(log: Callable[[str], None], *, clock: Callable[[], float] = time.monotonic,
                 learn: Callable[[], int] | None = None, every: float = _PAIRINGS_EVERY) -> bool:
    """Learn new pairing names from newly saved tags and fill them in, at most once per `every` seconds (the first call
    runs at once). True when it ran."""
    global _last_pairings_at
    now = clock()
    if now - _last_pairings_at < every:
        return False
    _last_pairings_at = now
    try:
        if learn is None:
            from core.library_index import learn_pairings
            learn = learn_pairings
        changed = learn()
    except Exception as exc:
        log(f'learning pairings failed: {exc}')
        return True
    if changed:
        log(f'filled the pairing of {changed} book(s) from their tags')
    return True


def run_sync_watch(
    poll: float = 5.0, debounce: float = 10.0, workers: int = 10, once: bool = False,
    ops_tick: Callable[[], object] | None = None,
) -> int:
    """Run until Ctrl+C (or one pass with once=True). Exit code: 0 ok, 1 the pass
    failed (once), 2 another watcher already runs.

    The command queue (writes queued from the web while the PC was off, see
    core/ops_queue.py) runs on its own thread so a long sync never delays it; a sync
    still starts once the library has been quiet for `debounce` seconds, or after 10
    minutes of continuous changes. With once=True the pass is sequential (ops, then
    sync) so what an op changed reaches the phone in the same pass. ops_tick is
    injectable for tests."""
    from core.settings import LIBRARY_DIR, SYNC_WATCH_LOCK_FILE, SYNC_WATCH_STATUS_FILE
    from core.sync_mobile import run_sync_mobile

    lock = SingleInstance(SYNC_WATCH_LOCK_FILE)
    if not lock.acquire():
        print('[sync-watch] another sync-watch is already running; exiting')
        return 2

    index = Path(LIBRARY_DIR) / 'index.json'
    state = {'pid': os.getpid(), 'started_at': time.time(), 'last_sync_at': None,
             'last_ok': None, 'last_reason': None, 'last_errors': 0, 'consecutive_failures': 0}

    def stamp(msg: str) -> None:
        print(f"[sync-watch {time.strftime('%H:%M:%S')}] {msg}", flush=True)

    def sync() -> bool:
        stamp('library changed -> syncing')
        try:
            from core.annotation_relink import relink_due
            relink_due(log=stamp)
        except Exception as exc:
            stamp(f'relink of orphaned highlights failed: {exc}')
        result = run_sync_mobile(workers=workers)
        state.update(last_sync_at=time.time(), last_ok=result.ok, last_reason=result.reason, last_errors=result.errors)
        try:        # also tell your-domain.example, so Settings can show it while this PC is off
            import cloudflare_sync
            if cloudflare_sync._SYNC_TOKEN:
                cloudflare_sync._post('/api/sync-status', {k: state[k] for k in (
                    'last_sync_at', 'last_ok', 'last_reason', 'consecutive_failures')})
        except Exception as exc:
            stamp(f'could not record the sync time on your-domain.example: {exc}')
        stamp(f'sync {result.reason} in {result.seconds:.1f}s' + (f' ({result.errors} R2 error(s), will retry)' if result.errors else ''))
        return result.ok

    def default_ops_tick() -> None:
        import cloudflare_sync
        if cloudflare_sync._SYNC_TOKEN:       # no token = no queue to read
            from core.ops_queue import run_pending_ops
            run_pending_ops(log=stamp)
            pull_due(stamp)
            annotations_reconcile_due(stamp)
        series_heal_due(stamp)
        backup_prune_due(stamp)
        pairings_due(stamp)

    status_lock = threading.Lock()

    def beat() -> None:
        with status_lock:
            state['last_check_at'] = time.time()
            _write_status(Path(SYNC_WATCH_STATUS_FILE), state)

    run_ops = ops_tick or default_ops_tick
    ops_loop = OpsLoop(run_ops, interval=poll, log=stamp)
    watcher = SyncWatcher(lambda: watch_signature(index), sync, debounce=debounce, log=stamp)
    heartbeat = Heartbeat(beat)
    beat()                                    # alive from the first moment, before any slow work
    heartbeat.start()
    stamp(f'watching {index} (poll {poll:.0f}s, quiet {debounce:.0f}s); Ctrl+C to stop')
    try:
        if not once:
            ops_loop.start()                  # independent of how long a sync takes
        while True:
            if once:
                ops_loop.run_once()           # one-shot: ops first, then the sync, in order
            outcome = watcher.tick()
            state['consecutive_failures'] = watcher.failures
            beat()
            if once:
                return 0 if outcome in ('synced', 'idle') else 1
            time.sleep(poll)
    except KeyboardInterrupt:
        stamp('stopped')
        return 0
    finally:
        ops_loop.stop()
        heartbeat.stop()
        lock.release()
