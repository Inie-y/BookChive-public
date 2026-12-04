"""Auth helpers for BookChive API blueprints.

Extracted from api/shared.py. All symbols are re-exported from api/shared.py
for backward compatibility; callers should gradually migrate to import from here.
"""
import os
import hmac
import hashlib
from urllib.parse import urlparse

from flask import request, jsonify
from flask.typing import ResponseReturnValue
from flask.wrappers import Request


_MAX_IMPORT_TEXT = 500_000
_UPLOAD_TOKEN = os.environ.get('BOOKCHIVE_UPLOAD_TOKEN', '')
_ADMIN_TOKEN = os.environ.get('BOOKCHIVE_ADMIN_TOKEN', '') or _UPLOAD_TOKEN
_ALLOW_REMOTE_WRITES = os.environ.get('BOOKCHIVE_ALLOW_REMOTE_WRITES', '').strip() == '1'

def _check_upload_token(req: Request) -> bool:
    if not _UPLOAD_TOKEN:
        return False
    auth = req.headers.get('Authorization', '')
    if not auth.startswith('Bearer '):
        return False
    provided = auth[len('Bearer '):]
    return hmac.compare_digest(
        hashlib.sha256(provided.encode()).digest(),
        hashlib.sha256(_UPLOAD_TOKEN.encode()).digest(),
    )


def _check_admin_token(req: Request) -> bool:
    if not _ADMIN_TOKEN:
        return False
    auth = req.headers.get('Authorization', '')
    if not auth.startswith('Bearer '):
        return False
    provided = auth[len('Bearer '):]
    return hmac.compare_digest(
        hashlib.sha256(provided.encode()).digest(),
        hashlib.sha256(_ADMIN_TOKEN.encode()).digest(),
    )


# A reverse proxy or tunnel (cloudflared) connects from 127.0.0.1, so the TCP peer alone makes every internet caller look local.
# These headers are added by the proxy, never by a browser talking to the local server directly.
_PROXY_HEADERS = ('X-Forwarded-For', 'X-Forwarded-Host', 'Forwarded', 'X-Real-Ip', 'CF-Connecting-IP', 'CF-Ray')
_LOCAL_HOSTNAMES = frozenset({'localhost', '127.0.0.1', '::1'})
_SAFE_METHODS = frozenset({'GET', 'HEAD', 'OPTIONS'})


def _is_loopback_request(req: Request) -> bool:
    # remote_addr is the actual TCP peer address -- not spoofable by a client
    # without owning the network path. req.host (the Host header) used to be
    # OR'd in here too, but that's an application-layer value the client sets
    # arbitrarily (no ProxyFix/SERVER_NAME trust configured in app.py), so a
    # real remote client sending `Host: localhost` could impersonate loopback
    # and bypass every admin-mutation guard (see DEVLOG [Security] and
    # tests/test_is_loopback_request_host_spoofing.py).
    if any(req.headers.get(h) for h in _PROXY_HEADERS):
        return False
    remote = (req.remote_addr or '').strip().lower()
    return remote in _LOCAL_HOSTNAMES


def _hostname_of(value: str) -> str:
    try:
        return (urlparse(value if '//' in value else '//' + value).hostname or '').lower()
    except ValueError:
        return ''


def cors_origin_allowed(origin: str) -> bool:
    """Exact-host match: a prefix test let `http://localhost.evil.example` read the API from a victim's browser."""
    if not origin:
        return False
    if origin.startswith('chrome-extension://'):
        return True
    parsed = urlparse(origin)
    return parsed.scheme in ('http', 'https') and (parsed.hostname or '').lower() in _LOCAL_HOSTNAMES


def _request_guard() -> ResponseReturnValue | None:
    """Browser-borne attacks on a local server. 403 when the request looks like one, None otherwise.

    DNS rebinding: a request from the loopback peer must name itself localhost, or a page on an attacker's domain
    that re-points its DNS at 127.0.0.1 would be treated as local. CSRF: a browser tags every cross-origin write with
    Origin, so a write from a foreign page is refused (curl, the PC sync and the native host send no Origin).
    """
    if _is_loopback_request(request) and _hostname_of(request.host) not in _LOCAL_HOSTNAMES:
        return jsonify({'error': 'forbidden host'}), 403
    origin = request.headers.get('Origin')
    if origin and request.method not in _SAFE_METHODS:
        if not (cors_origin_allowed(origin) or _hostname_of(origin) == _hostname_of(request.host)):
            return jsonify({'error': 'forbidden origin'}), 403
    return None


def _require_read_auth() -> ResponseReturnValue | None:
    """Return 401 if a non-loopback request has no admin bearer token. Return None if OK."""
    if not _ADMIN_TOKEN:
        return None  # no token configured → open
    if _is_loopback_request(request):
        return None  # local access always OK
    if _check_admin_token(request):
        return None
    return jsonify({'error': 'unauthorized'}), 401


def _require_admin_for_remote_mutation() -> ResponseReturnValue | None:
    if _is_loopback_request(request):
        return None
    if _ADMIN_TOKEN and _check_admin_token(request):
        return None
    if not _ADMIN_TOKEN and _ALLOW_REMOTE_WRITES:
        return None
    return jsonify({'error': 'admin token required'}), 403
