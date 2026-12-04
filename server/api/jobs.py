"""Job queue and SSE broadcast system for BookChive API.

Extracted from api/shared.py. All symbols are re-exported from api/shared.py
for backward compatibility; callers should gradually migrate to import from here.

Global mutable state (_running_jobs, _sse_clients, etc.) is module-level so that
all blueprints share a single namespace — Python module caching guarantees
the same object is referenced everywhere as long as callers never rebind the name.
"""
import io
import json
import queue
import sys
import threading
import uuid
from collections import deque, OrderedDict
from collections.abc import Callable
from typing import Any


_JOB_GROUPS: dict[str, str] = {
    'links-txt':         'links',
    'add-link':          'links',   'retry-failed':      'links',
    'consolidate':       'output',  'consolidate-author':'output',
    'rename':            'output',  'retag':             'output',
    'fill-fandom':       'output',  'cleanup-dupes':     'output',
    'recover-apply':     'output',  'clean-batch':       'output',
    'process-selected':  'output',  'preview-files':     'output',
    'prune-backups':     'output',  'import-text':       'output',
    'strip-meta':        'output',  'resort':            'output',
    'rebuild-index':     'output',  'rebuild-db':        'output',
    'manage-op':         'output',  'book-recrawl':      'output',
    'page-links':        'links',
    'login-browser':     'browser', 'postype-adult':     'browser',
    'postype-diag':      'browser', 'x-connect':         'browser',
}

_running_jobs: dict[str, dict[str, str | None]] = {}
_queued_jobs: deque[dict[str, Any]] = deque()
_running_lock = threading.Lock()
_cancel_event = threading.Event()
_sse_clients: list[queue.Queue[dict[str, Any]]] = []
_sse_lock = threading.Lock()
_log_buffer: deque[str] = deque(maxlen=500)
_capture_thread_ids: set[int | None] = set()
_MAX_SSE_CLIENTS = 20

# Per-job terminal-state store, keyed by job_id -- see DEVLOG [Cleaning] Part①.
# Previously a job's actual result only reached the frontend by scraping
# _log_buffer for a hardcoded label string, which silently broke if the
# anchor line got evicted (the buffer is shared/capped at 500 lines across
# every job in the session) or if the frontend's copy of the label string
# drifted from the backend's. This lets a caller that knows its own job_id
# (returned by the /api/run/<action> POST) ask for that job's result
# directly instead. Bounded like _log_buffer so a long-running server
# doesn't accumulate one entry per job forever.
_JOB_RESULTS_MAX = 200
_job_results: 'OrderedDict[str, dict[str, Any]]' = OrderedDict()
_job_results_lock = threading.Lock()

_real_stdout = sys.stdout


def _store_job_result(job_id: str, payload: dict[str, Any]) -> None:
    with _job_results_lock:
        _job_results[job_id] = payload
        _job_results.move_to_end(job_id)
        while len(_job_results) > _JOB_RESULTS_MAX:
            _job_results.popitem(last=False)


def get_job_result(job_id: str) -> dict[str, Any] | None:
    with _job_results_lock:
        return _job_results.get(job_id)


def _append_log(line: object) -> None:
    text = str(line or '').strip()
    if text:
        _log_buffer.append(text)


class _LogEventFields:
    __slots__ = ('label', 'message', 'detail', 'result')

    def __init__(self, msg: dict) -> None:
        self.label = str(msg.get('label') or '').strip()
        self.message = str(msg.get('message') or '').strip()
        self.detail = str(msg.get('detail') or '').strip()
        self.result = str(msg.get('result') or '').strip()


def _format_start_event(f: _LogEventFields) -> str:
    return f'[start] {f.label}' if f.label else ''


def _format_queued_event(f: _LogEventFields) -> str:
    return f'[queued] {f.label}' if f.label else 'queued'


def _format_done_event(f: _LogEventFields) -> str:
    if not f.result:
        return f'[done] {f.label}' if f.label else ''
    summary = ' '.join(f.result.splitlines()).strip()
    if len(summary) > 300:
        summary = summary[:297] + '...'
    return f'[done] {f.label}: {summary}' if f.label else summary


def _format_cancelled_event(f: _LogEventFields) -> str:
    return f'[cancelled] {f.label}' if f.label else 'cancelled'


def _format_error_event(f: _LogEventFields) -> str:
    if f.label and f.message:
        return f'[error] {f.label}: {f.message}'
    return f.message or f.label


def _format_progress_event(f: _LogEventFields) -> str:
    return f'{f.message} {f.detail}'.strip()


def _format_force_reset_event(f: _LogEventFields) -> str:
    return f.label or f.message


_LOG_EVENT_FORMATTERS: dict[str, Callable[[_LogEventFields], str]] = {
    'start': _format_start_event,
    'queued': _format_queued_event,
    'done': _format_done_event,
    'cancelled': _format_cancelled_event,
    'error': _format_error_event,
    'progress': _format_progress_event,
    'log': _format_progress_event,
    'force-reset': _format_force_reset_event,
}


def _format_log_event(msg: dict) -> str:
    formatter = _LOG_EVENT_FORMATTERS.get(str(msg.get('type') or ''))
    return formatter(_LogEventFields(msg)) if formatter else ''


class _PrintCapture(io.TextIOBase):
    """Captures print() in worker threads and broadcasts each line as SSE progress."""
    def write(self, text: str) -> int:
        _real_stdout.write(text)
        _real_stdout.flush()
        if threading.current_thread().ident in _capture_thread_ids:
            for line in text.splitlines():
                line = line.strip()
                if line:
                    _broadcast({'type': 'progress', 'message': line, 'detail': '', 'value': None, 'maximum': None})
        return len(text)

    def flush(self) -> None:
        _real_stdout.flush()

    def writable(self) -> bool:
        return True

    @property
    def encoding(self) -> str:  # type: ignore[override]
        return getattr(_real_stdout, 'encoding', 'utf-8') or 'utf-8'

    @property
    def errors(self) -> str:  # type: ignore[override]
        return getattr(_real_stdout, 'errors', 'replace')


def _broadcast(msg: dict[str, Any]) -> None:
    _STR_FIELDS = ('type', 'job_id', 'label', 'message', 'detail', 'result')
    safe: dict = {}
    for k, v in msg.items():
        if k in _STR_FIELDS:
            safe[k] = str(v) if v is not None else ''
        elif k in ('value', 'maximum'):
            safe[k] = int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        else:
            safe[k] = v
    _append_log(_format_log_event(safe))
    with _sse_lock:
        for q in list(_sse_clients):
            q.put(safe)


def _make_progress(job_id: str = '') -> Callable[..., None]:
    def cb(
        message: object = None,
        detail: object = None,
        value: object = None,
        maximum: object = None,
        **kw: Any,
    ) -> None:
        _broadcast({
            'type': 'progress', 'job_id': job_id,
            'message': message, 'detail': detail,
            'value': value, 'maximum': maximum,
        })
    return cb


def _run_job(
    label: str,
    fn: Callable[[], Any],
    action: str = '',
    job_id: str = '',
) -> tuple[bool, str]:
    group = _JOB_GROUPS.get(action)
    if not job_id:
        job_id = uuid.uuid4().hex[:8]

    job = {'job_id': job_id, 'label': label, 'group': group, 'fn': fn}

    def launch(next_job: dict[str, Any]) -> None:
        next_job_id = str(next_job['job_id'])
        next_label = str(next_job['label'])
        next_fn = next_job['fn']

        def worker() -> None:
            tid = threading.current_thread().ident
            with _running_lock:
                _capture_thread_ids.add(tid)
            event = {'type': 'start', 'label': next_label, 'job_id': next_job_id}
            _broadcast(event)
            try:
                result = next_fn()
                if _cancel_event.is_set():
                    event = {'type': 'cancelled', 'label': next_label, 'job_id': next_job_id}
                    _broadcast(event)
                    _store_job_result(next_job_id, {'status': 'cancelled', 'label': next_label})
                else:
                    # A job function may return a dict of structured data
                    # instead of a plain string when it wants a caller who
                    # knows its job_id (see get_job_result()) to receive
                    # that structured data as-is, rather than only the
                    # flattened text every job's [done] log line gets.
                    if isinstance(result, dict):
                        text = json.dumps(result, ensure_ascii=False)
                        stored_result: Any = result
                    else:
                        text = str(result) if result is not None else ''
                        stored_result = text
                    event = {'type': 'done', 'label': next_label, 'result': text, 'job_id': next_job_id}
                    _broadcast(event)
                    _store_job_result(next_job_id, {'status': 'done', 'label': next_label, 'result': stored_result})
            except Exception as e:
                event = {'type': 'error', 'label': next_label, 'message': str(e), 'job_id': next_job_id}
                _broadcast(event)
                _store_job_result(next_job_id, {'status': 'error', 'label': next_label, 'message': str(e)})
            finally:
                queued_next = None
                with _running_lock:
                    _capture_thread_ids.discard(tid)
                    _running_jobs.pop(next_job_id, None)
                    if _queued_jobs:
                        queued_next = _queued_jobs.popleft()
                        queued_id = str(queued_next['job_id'])
                        _running_jobs[queued_id] = {'label': str(queued_next['label']), 'group': queued_next.get('group')}
                        _cancel_event.clear()
                    else:
                        _cancel_event.clear()
                if queued_next is not None:
                    launch(queued_next)

        threading.Thread(target=worker, daemon=True).start()

    queued = False
    with _running_lock:
        if _running_jobs:
            _queued_jobs.append(job)
            queued = True
        else:
            _running_jobs[job_id] = {'label': label, 'group': group}

    if queued:
        _broadcast({'type': 'queued', 'label': label, 'job_id': job_id})
        return True, job_id

    launch(job)
    return True, job_id
