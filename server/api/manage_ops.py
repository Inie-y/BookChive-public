"""Admin op -> manage.py CLI-argument registry, and the subprocess runner
that shells out to it.

Extracted from api/run.py 2026-09-12 (that file was 968 non-blank lines,
well over the 500-line size gate -- see the module boundary rule in
.claude/CLAUDE.md: "public API routes... handle orchestration only").
_MANAGE_OPS is pure declarative data (Admin op id -> {label, manage.py
args}) with zero routing/business logic, and _run_manage_command() is the
one function that consumes it -- a clean, self-contained pair to carve out
first, same pattern as api/series_index_cache.py's extraction from
api/series.py. Imported by name into api/run.py (not just used internally)
so a test monkeypatching api.run._run_manage_command still steers
_job_manage_op(); server/scripts/validate_admin_ops.py reads this file's
own source text directly for _MANAGE_OPS (updated to point here, was
api/run.py) rather than importing it, so keep the dict's literal
`'id': {...}` shape if you touch it.
"""
import os
import re
import subprocess
import sys
from typing import TypedDict

from api.shared import ROOT
from api.jobs import _broadcast


class ManageOpSpec(TypedDict):
    label: str
    args: list[str]


_MANAGE_OPS: dict[str, ManageOpSpec] = {
    'status': {
        'label': 'Status',
        'args': ['status'],
    },
    'rebuild': {
        'label': 'Rebuild changed library files',
        'args': ['rebuild'],
    },
    'rebuild-all': {
        'label': 'Rebuild all library files',
        'args': ['rebuild-all'],
    },
    'sync-index': {
        'label': 'Sync index and search DB',
        'args': ['sync-index'],
    },
    'verify': {
        'label': 'Verify library',
        'args': ['verify'],
    },
    'verify-raw': {
        'label': 'Verify raw files',
        'args': ['verify', '--raw'],
    },
    'audit': {
        'label': 'Audit output',
        'args': ['audit'],
    },
    'validate-paths-strict': {
        'label': 'Validate paths strictly',
        'args': ['validate-paths', '--strict'],
    },
    'clean-dupes-dry': {
        'label': 'Find duplicate library files',
        'args': ['clean-dupes'],
    },
    'clean-dupes-apply': {
        'label': 'Clean duplicate library files',
        'args': ['clean-dupes', '--apply'],
    },
    'refresh-names': {
        'label': 'Refresh library names',
        'args': ['refresh-names'],
    },
    # ── verify extras ──────────────────────────────────────────────────────
    'verify-groups': {
        'label': 'Verify grouping',
        'args': ['verify', '--groups'],
    },
    'verify-sort': {
        'label': 'Verify sort order',
        'args': ['verify', '--sort'],
    },
    'validate-paths': {
        'label': 'Validate paths',
        'args': ['validate-paths'],
    },
    'validate-schema': {
        'label': 'Validate raw schema',
        'args': ['validate-schema'],
    },
    # ── library maintenance ─────────────────────────────────────────────────
    'consolidate-dry': {
        'label': 'Consolidate (dry-run)',
        'args': ['consolidate'],
    },
    'cleanup-chapters-dry': {
        'label': 'Check duplicate chapters',
        'args': ['cleanup-chapters'],
    },
    'cleanup-chapters-apply': {
        'label': 'Fix duplicate chapters',
        'args': ['cleanup-chapters', '--apply'],
    },
    # ── data / migration ────────────────────────────────────────────────────
    'full-rebuild-dry': {
        'label': 'Full rebuild (dry-run)',
        'args': ['full-rebuild'],
    },
    'full-rebuild-apply': {
        'label': 'Full rebuild (apply)',
        'args': ['full-rebuild', '--apply'],
    },
    'clear-locked-content-dry': {
        'label': 'Clear locked content (dry-run)',
        'args': ['clear-locked-content'],
    },
    'clear-locked-content-apply': {
        'label': 'Clear locked content (apply)',
        'args': ['clear-locked-content', '--apply'],
    },
    'push-r2': {
        'label': 'Push to R2',
        'args': ['push-r2'],
    },
    'backfill-covers-dry': {
        'label': 'Backfill covers (dry-run)',
        'args': ['backfill-covers', '--dry-run'],
    },
    'backfill-covers-apply': {
        'label': 'Backfill covers',
        'args': ['backfill-covers', '--apply'],
    },
    'encoding-health-dry': {
        'label': 'Encoding health preview',
        'args': ['encoding-health'],
    },
    'encoding-health-apply': {
        'label': 'Encoding repair',
        'args': ['encoding-health', '--apply'],
    },
    'watch-once': {
        'label': 'Watch (one pass)',
        'args': ['watch'],
    },
    # ── admin / trash ────────────────────────────────────────────────────────
    'trash-list': {
        'label': 'Trash list',
        'args': ['trash', 'list'],
    },
    'trash-purge': {
        'label': 'Trash purge',
        'args': ['trash', 'purge'],
    },
    'trash-restore': {
        'label': 'Trash restore',
        'args': ['trash', 'restore'],
    },
    'delete-entry': {
        'label': 'Delete entry',
        'args': ['delete'],
    },
    'dirty-entry': {
        'label': 'Move to dirty',
        'args': ['dirty'],
    },
    'split-dry': {
        'label': 'Split series (dry-run)',
        'args': ['split'],
    },
    'split-apply': {
        'label': 'Split series (apply)',
        'args': ['split', '--apply'],
    },
    'split-anthology': {
        'label': 'Split anthology',
        'args': ['split-anthology'],
    },
    'split-all-dry': {
        'label': 'Split all mixed series (dry-run)',
        'args': ['split-all'],
    },
    'split-all-apply': {
        'label': 'Split all mixed series (apply)',
        'args': ['split-all', '--apply'],
    },
    'split-all-rebuild': {
        'label': 'Split all mixed series + rebuild',
        'args': ['split-all', '--apply', '--rebuild'],
    },
}


_LINE_SPLIT_RE = re.compile(r'\r\n|\r|\n')


def _run_manage_command(args: list[str]) -> str:
    cmd = [sys.executable, '-u', str(ROOT / 'manage.py'), *args]
    env = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONUNBUFFERED': '1'}
    proc = subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
    )
    if proc.stdout is None:
        raise RuntimeError('manage.py stdout pipe was not created')

    # Read raw bytes (not text-mode line iteration) -- text-mode
    # universal-newline iteration would silently normalize tqdm's \r-only
    # progress updates to \n before we ever get to split lines below.
    lines: list[str] = []
    pending = ''
    while True:
        chunk = proc.stdout.read(4096)
        if not chunk:
            break
        text = chunk.decode('utf-8', errors='replace')
        pending += text
        *complete, pending = _LINE_SPLIT_RE.split(pending)
        for line in complete:
            lines.append(line)
            stripped = line.strip()
            if stripped:
                _broadcast({'type': 'progress', 'message': stripped, 'detail': '', 'value': None, 'maximum': None})
    if pending.strip():
        lines.append(pending)
        _broadcast({'type': 'progress', 'message': pending.strip(), 'detail': '', 'value': None, 'maximum': None})
    proc.wait()
    if proc.returncode != 0:
        output = '\n'.join(lines).strip()
        raise RuntimeError(output or f'manage.py exited {proc.returncode}')
    # Commands that emit a [STATUS_JSON] marker (see DEVLOG [Cleaning P14])
    # already streamed every line live via _broadcast() above, and the
    # frontend renders that marker as a structured summary card. The full
    # joined stdout would otherwise become the job's "result", which
    # api/jobs.py:_format_log_event() squashes onto one line and truncates
    # at 300 chars -- unreadable for a multi-section report. Returning a
    # short result here avoids that redundant, mangled duplicate.
    if any(line.startswith('[STATUS_JSON]') for line in lines):
        return ''
    return '\n'.join(lines).strip() or 'Done'
