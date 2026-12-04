"""Platform credential storage — cookies and tokens in bookchive.db.

Each platform's cookies are stored per-name in platform_credentials.
The table is keyed by (platform, name) so individual cookies can be
updated without replacing the entire set.

Usage:
    from core.auth_store import store_cookies, get_cookie_header, get_cookies, get_status
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time

from core.db_paths import connect_lifecycle_db, resolve_bookchive_db_path

_DB_PATH = resolve_bookchive_db_path()
_log = logging.getLogger(__name__)

# Cookie fields Selenium's add_cookie() accepts (others cause WebDriverException)
_SELENIUM_COOKIE_KEYS = frozenset({
    'name', 'value', 'domain', 'path', 'secure', 'httpOnly', 'expiry', 'sameSite',
})

# Postype session cookie names (as of 2025+, SPA-based site) — single source
# shared with core/postype_auth.py's capture flows and get_session_expiry()
# below, so the "what counts as a session cookie" list is never copy-pasted.
POSTYPE_SESSION_COOKIE_NAMES = frozenset({
    'PSE3', 'ps_at',
    '_postype_session', 'remember_user_token', 'auth_token',  # legacy fallback
})


def _db() -> sqlite3.Connection:
    return connect_lifecycle_db(_DB_PATH)


def ensure_tables() -> None:
    con = _db()
    con.execute("""
        CREATE TABLE IF NOT EXISTS platform_credentials (
            platform    TEXT NOT NULL,
            key         TEXT NOT NULL,
            value       TEXT NOT NULL,
            updated_at  INTEGER NOT NULL,
            PRIMARY KEY (platform, key)
        )
    """)
    con.commit()
    con.close()


def store_cookies(platform: str, cookies: list[dict]) -> int:
    """Store cookies from driver.get_cookies(). Returns the count saved."""
    ensure_tables()
    if not cookies:
        return 0
    now = int(time.time())
    con = _db()
    stored = 0
    for cookie in cookies:
        name = cookie.get('name', '')
        if not name:
            continue
        con.execute(
            "INSERT OR REPLACE INTO platform_credentials (platform, key, value, updated_at)"
            " VALUES (?, ?, ?, ?)",
            (platform, name, json.dumps(cookie), now),
        )
        stored += 1
    con.commit()
    con.close()
    return stored


def get_cookies(platform: str) -> list[dict]:
    """Return stored cookies (excludes saved login credentials)."""
    try:
        ensure_tables()
        con = _db()
        rows = con.execute(
            "SELECT value FROM platform_credentials"
            " WHERE platform = ? AND key NOT LIKE '__cred__%'",
            (platform,),
        ).fetchall()
        con.close()
        result = []
        for row in rows:
            try:
                result.append(json.loads(row[0]))
            except Exception:
                pass
        return result
    except Exception as _e:
        _log.warning("get_cookies failed for platform=%r: %s", platform, _e)
        return []




def get_cookie_header(platform: str) -> str:
    """Return a Cookie header string (name=value; ...) for requests sessions."""
    cookies = get_cookies(platform)
    parts = [
        f"{c['name']}={c['value']}"
        for c in cookies
        if c.get('name') and c.get('value') is not None
    ]
    return '; '.join(parts)


def get_session_expiry(platform: str) -> dict:
    """Check whether the platform's stored session cookies have expired.

    Returns {'expired': bool, 'expires_at': int|None, 'checked_cookie': str|None}.
    Looks only at cookies named in POSTYPE_SESSION_COOKIE_NAMES that carry an
    'expiry' timestamp, and reports the earliest-expiring one — that cookie is
    what actually gates access (see DEVLOG: PSE3 expired same-day while ps_at
    stayed valid for weeks, and the session was still dead). If none of the
    stored cookies match a known session-cookie name, treated as expired
    (unverifiable session should not be trusted silently).
    """
    cookies = get_cookies(platform)
    session_cookies = [
        c for c in cookies
        if c.get('name') in POSTYPE_SESSION_COOKIE_NAMES and c.get('expiry')
    ]
    if not session_cookies:
        return {'expired': True, 'expires_at': None, 'checked_cookie': None}
    earliest = min(session_cookies, key=lambda c: c['expiry'])
    return {
        'expired': int(earliest['expiry']) < int(time.time()),
        'expires_at': int(earliest['expiry']),
        'checked_cookie': earliest.get('name'),
    }


def get_status(platform: str) -> dict:
    """Return connection status dict for a platform (excludes stored credentials from count)."""
    try:
        ensure_tables()
        con = _db()
        row = con.execute(
            "SELECT COUNT(*) as cnt, MAX(updated_at) as last_saved"
            " FROM platform_credentials WHERE platform = ? AND key NOT LIKE '__cred__%'",
            (platform,),
        ).fetchone()
        con.close()
        has_cred = _has_saved_credential(platform)
        if row and row['cnt'] > 0:
            expiry = get_session_expiry(platform)
            return {
                'connected': True,
                'cookie_count': row['cnt'],
                'last_saved': row['last_saved'],
                'has_credential': has_cred,
                'session_expired': expiry['expired'],
                'session_expires_at': expiry['expires_at'],
            }
    except Exception as _e:
        _log.warning("get_status failed for platform=%r, falling back to disconnected: %s", platform, _e)
    return {
        'connected': False, 'cookie_count': 0, 'last_saved': None,
        'has_credential': _has_saved_credential(platform),
        'session_expired': True, 'session_expires_at': None,
    }


def clear_platform(platform: str) -> None:
    """Delete all stored credentials for a platform (cookies only, keeps saved login credentials)."""
    try:
        ensure_tables()
        con = _db()
        con.execute(
            "DELETE FROM platform_credentials WHERE platform = ? AND key NOT LIKE '__cred__%'",
            (platform,),
        )
        con.commit()
        con.close()
    except Exception as _e:
        _log.warning("clear_platform failed for platform=%r: %s", platform, _e)


def store_credential(platform: str, key: str, value: str) -> None:
    """Store a login credential (email/password) for a platform."""
    ensure_tables()
    now = int(time.time())
    con = _db()
    con.execute(
        "INSERT OR REPLACE INTO platform_credentials (platform, key, value, updated_at)"
        " VALUES (?, ?, ?, ?)",
        (platform, f'__cred__{key}', json.dumps(value), now),
    )
    con.commit()
    con.close()


def get_credential(platform: str, key: str) -> str | None:
    """Return a stored login credential value, or None if not found."""
    try:
        ensure_tables()
        con = _db()
        row = con.execute(
            "SELECT value FROM platform_credentials WHERE platform = ? AND key = ?",
            (platform, f'__cred__{key}'),
        ).fetchone()
        con.close()
        if row:
            return json.loads(row[0])
    except Exception as _e:
        _log.warning("get_credential failed for platform=%r key=%r: %s", platform, key, _e)
    return None


def _has_saved_credential(platform: str) -> bool:
    """Return True if email+password are saved for this platform."""
    try:
        ensure_tables()
        con = _db()
        row = con.execute(
            "SELECT COUNT(*) as cnt FROM platform_credentials"
            " WHERE platform = ? AND key IN ('__cred__email', '__cred__password')",
            (platform,),
        ).fetchone()
        con.close()
        return bool(row and row['cnt'] >= 2)
    except Exception:
        return False
