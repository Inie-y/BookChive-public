"""Shared globals and job management for all BookChive API blueprints.

Auth helpers have been extracted to api/auth.py.
Library cache and records have been extracted to api/library_cache.py.
Reader state helpers have been extracted to api/state_helpers.py.
Symbols are re-exported here for backward compatibility.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.settings import LIBRARY_DIR, TRASH_DIR, RAW_DIR, LINKS_PLAIN, OVERRIDES_DIR, load_settings, save_settings  # noqa: F401

WEB_READER_DIR = ROOT / 'web_reader'

# ── Cloudflare sync (extracted to api/cloud_sync.py — re-exported for backward compatibility) ──

from api.cloud_sync import (  # noqa: E402, F401
    _CF_SYNC_ENABLED, _cf_startup_pull,
    _save_and_push_state, _push_books_if_enabled,
)

# ── Job/SSE system (extracted to api/jobs.py — re-exported for backward compatibility) ──

from api.jobs import (  # noqa: E402, F401
    _JOB_GROUPS, _running_jobs, _queued_jobs, _running_lock, _cancel_event,
    _sse_clients, _sse_lock, _log_buffer, _capture_thread_ids, _MAX_SSE_CLIENTS,
    _append_log, _format_log_event, _PrintCapture,
    _broadcast, _make_progress, _run_job,
)

# ── Auth (extracted to api/auth.py — re-exported for backward compatibility) ──

from api.auth import (  # noqa: E402, F401
    _MAX_IMPORT_TEXT, _UPLOAD_TOKEN, _ADMIN_TOKEN, _ALLOW_REMOTE_WRITES,
    _check_upload_token, _check_admin_token, _is_loopback_request,
    _require_read_auth, _require_admin_for_remote_mutation,
)

# ── Library cache (extracted to api/library_cache.py — re-exported for backward compatibility) ──

from api.library_cache import (  # noqa: E402, F401
    _library_cache_lock, _library_cache, _LIBRARY_CACHE_MAX_ENTRIES, _signature_cache,
    _API_CACHE_STRIP, _thread_meta_cache,
    _invalidate_library_cache,
    _library_index_signature, _paths_signature,
    _dir_signature, _cached_path_signature, _raw_text_signature, _override_signature,
    _library_cache_store, _library_response_etag, _etagged_json,
    _get_thread_meta, _library_records_response,
)

# ── Reader state (extracted to api/state_helpers.py — re-exported for backward compatibility) ──

from api.state_helpers import (  # noqa: E402, F401
    _normalise_reader_state, _book_progress,
)
