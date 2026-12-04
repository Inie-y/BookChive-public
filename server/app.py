"""BookChive Web UI — Flask backend
Run: python app.py           → localhost only (default, safe)
     python app.py --lan     → LAN access (same WiFi)
     python app.py --tunnel  → remote access via cloudflared tunnel (any network)
"""
import re
import sys
import threading
import subprocess
import webbrowser
import argparse
import socket
import os
from pathlib import Path

# SERVER_ROOT (this file's own dir) goes on sys.path so `import core`/`api`
# etc. resolve -- REPO_ROOT (one level up) is for paths that stayed at the
# true repo root when this file moved under server/ (repo-restructure
# sub-item 2): .env, and (until sub-item 3 moves them under client/) web/
# and design/.
SERVER_ROOT = Path(__file__).parent
REPO_ROOT = SERVER_ROOT.parent
sys.path.insert(0, str(SERVER_ROOT))

# Must run before api.jobs is imported below -- it captures sys.stdout as
# _real_stdout at import time, and _PrintCapture.write() delegates straight
# to that captured stream with no encoding safety net. Without this, a
# print() anywhere (crawl job, startup log, ...) containing an em-dash or
# other char outside the Windows console's codepage crashes the process --
# see .claude/PITFALLS.md and core/console_encoding.py.
from core.console_encoding import ensure_utf8_console
ensure_utf8_console()

try:
    from dotenv import load_dotenv
    load_dotenv(REPO_ROOT / '.env')
except ImportError:
    pass

try:
    from flask import Flask, request, jsonify, send_from_directory, abort
    from werkzeug.exceptions import HTTPException
except ImportError:
    print("Flask not installed. Run: pip install flask")
    sys.exit(1)

# shared.py import initializes global state (SSE, job, cache)
from api.shared import WEB_READER_DIR
from api.jobs import _PrintCapture
from api.cloud_sync import _CF_SYNC_ENABLED, _cf_startup_pull, _push_books_if_enabled
from api.auth import _ADMIN_TOKEN, _ALLOW_REMOTE_WRITES, _require_read_auth, _request_guard, cors_origin_allowed
from api.books         import bp as books_bp
from api.series        import bp as series_bp
from api.trash         import bp as trash_bp
from api.files         import bp as files_bp
from api.run           import bp as run_bp
from api.import_files  import bp as import_bp
from api.custom_images import bp as custom_images_bp
from api.pairings      import bp as pairings_bp

from core.settings import ensure_dirs

# Worker 스레드 출력을 SSE로 브로드캐스트
sys.stdout = _PrintCapture()

# ── Flask app ─────────────────────────────────────────────────────────────────

app = Flask(__name__, static_folder='web', static_url_path='/web')
app.secret_key = os.environ.get('FLASK_SECRET_KEY') or os.urandom(24)

# ── Blueprint 등록 ────────────────────────────────────────────────────────────

for _bp in (
    books_bp,
    series_bp,
    trash_bp,
    files_bp,
    run_bp,
    
    import_bp,
    custom_images_bp,
    pairings_bp,
):
    app.register_blueprint(_bp)


# ── Read auth gate ────────────────────────────────────────────────────────────

# Browsers sign in through Cloudflare Access (checked by the Worker); there is no password login on this app any
# more. A non-loopback caller needs the admin bearer token.
@app.before_request
def _gate_read_auth():
    if not request.path.startswith(('/api/', '/reader/api/')):
        return None
    return _request_guard() or _require_read_auth()


# ── After-request: CORS + Cache-Control ──────────────────────────────────────

@app.after_request
def _cors(response):
    origin = request.headers.get('Origin', '')
    if cors_origin_allowed(origin):
        response.headers['Access-Control-Allow-Origin'] = origin
        response.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
        response.headers['Access-Control-Allow-Headers'] = 'Content-Type, Authorization'
    if request.path.startswith(('/api/', '/reader/api/')) and request.path != '/api/proxy/image':
        response.headers['Cache-Control'] = 'no-store, max-age=0'
        response.headers['Pragma'] = 'no-cache'
    elif request.path in ('/', '/reader', '/reader/') or request.path.startswith('/service-worker.js'):
        response.headers['Cache-Control'] = 'no-cache, max-age=0'
    elif request.path in ('/styles.css', '/assets/app.js'):
        # no-store: never cache entry point or styles — stale app.js causes "failed to fetch chunk" errors
        response.headers['Cache-Control'] = 'no-store, max-age=0'
    elif request.path.startswith('/assets/') and request.path.endswith('.js'):
        # Vite chunk names: [name]-[hash].js where hash is 8-char base64url
        if re.search(r'-[A-Za-z0-9_-]{8}\.js$', request.path) and request.path != '/assets/app.js':
            # Content-hashed chunks never change — safe to cache permanently
            response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
    return response


@app.errorhandler(Exception)
def _json_api_error(exc):
    if not request.path.startswith(('/api/', '/reader/api/')):
        if isinstance(exc, HTTPException):
            return exc
        import traceback
        traceback.print_exc()
        return exc.get_response() if hasattr(exc, 'get_response') else ('Internal Server Error', 500)
    if isinstance(exc, HTTPException):
        return jsonify({'error': exc.name, 'message': exc.description}), exc.code or 500
    import traceback
    traceback.print_exc()
    return jsonify({'error': exc.__class__.__name__, 'message': str(exc)}), 500


# ── Static / SPA routes ───────────────────────────────────────────────────────

_INDEX_HTML_CACHE: str = ''
_INDEX_HTML_MTIME: float = 0.0


def _get_index_html() -> str:
    global _INDEX_HTML_CACHE, _INDEX_HTML_MTIME
    path = REPO_ROOT / 'web' / 'index.html'
    try:
        mtime = path.stat().st_mtime
        if not _INDEX_HTML_CACHE or mtime != _INDEX_HTML_MTIME:
            _INDEX_HTML_CACHE = path.read_text(encoding='utf-8')
            _INDEX_HTML_MTIME = mtime
    except OSError:
        pass
    return _INDEX_HTML_CACHE


@app.route('/')
@app.route('/admin')
@app.route('/admin/')
@app.route('/reader/')
@app.route('/reader')
def index():
    return _get_index_html()


@app.route('/assets/<path:filename>')
def web_assets(filename):
    return send_from_directory(REPO_ROOT / 'web' / 'assets', filename)


@app.route('/styles.css')
def web_styles():
    return send_from_directory(REPO_ROOT / 'web', 'styles.css')


@app.route('/manifest.webmanifest')
def web_manifest():
    return send_from_directory(REPO_ROOT / 'web', 'manifest.webmanifest')


@app.route('/service-worker.js')
def web_sw():
    return send_from_directory(REPO_ROOT / 'web', 'service-worker.js')


@app.route('/icons/<path:filename>')
def web_icons(filename):
    return send_from_directory(REPO_ROOT / 'web' / 'icons', filename)


_DESIGN_ALLOWED_EXTS = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.ico'}

@app.route('/design/<path:filename>')
def design_static(filename):
    ext = os.path.splitext(filename)[1].lower()
    if ext not in _DESIGN_ALLOWED_EXTS:
        return jsonify({'error': 'not found'}), 404
    return send_from_directory(REPO_ROOT / 'design', filename)


@app.route('/reader/<path:filename>')
def reader_static(filename):
    if WEB_READER_DIR.exists():
        return send_from_directory(WEB_READER_DIR, filename)
    return send_from_directory(REPO_ROOT / 'web', filename)


@app.route('/<path:page>')
def spa_fallback(page):
    """SPA catch-all: design/app.tsx's own history-based router (screenFromPath()/
    SCREEN_PATHS/pushState — no react-router) already generates real URLs for
    every screen (/library, /library/author, /library/book, /library/edit,
    /library/read, /notes, /management, /search), but until this route only
    a hardcoded list above (/, /admin, /reader) actually served the app shell
    for those paths at the HTTP level. Every other one 404'd outright on a
    bookmark, a typed URL, or a plain page refresh -- the client router only
    ever ran once the shell was already loaded via one of those 3 paths, so
    landing directly on any other path had nothing to bootstrap it.

    Werkzeug's routing prefers the most specific matching rule regardless of
    registration order, so this catches only what nothing more specific
    above already claims (/api/*, /reader/api/*, /assets/*, /design/*,
    /sync/*, /reader/<file> all keep matching their own literal-prefixed
    routes first) -- except a genuinely-unmatched /api/ or /reader/api/ path,
    which WOULD otherwise fall through here with no more specific rule left
    to claim it. Explicitly 404s those instead of silently serving HTML for
    a broken API call; the existing _json_api_error handler above already
    renders that 404 as JSON for exactly those two prefixes.
    """
    if page.startswith('api/') or page.startswith('reader/api/'):
        abort(404)
    return _get_index_html()


# ── Network helpers ──────────────────────────────────────────────────────────

def _local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('8.8.8.8', 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return '127.0.0.1'


def _print_qr(url: str) -> None:
    try:
        import qrcode
        qr = qrcode.QRCode(border=2)
        qr.add_data(url)
        qr.make(fit=True)
        print()
        qr.print_ascii(invert=True)
    except ImportError:
        print(f'\n  (Install "qrcode" for a terminal QR code: pip install qrcode)')


def _start_cloudflared(port: int):
    try:
        proc = subprocess.Popen(
            ['cloudflared', 'tunnel', '--url', f'http://localhost:{port}'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
    except FileNotFoundError:
        return None, None
    tunnel_url = None
    for _ in range(60):
        line = proc.stderr.readline()
        if not line:
            break
        m = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com', line)
        if m:
            tunnel_url = m.group(0)
            break
    threading.Thread(target=proc.stderr.read, daemon=True).start()
    return proc, tunnel_url


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='BookChive web server')
    _default_port = int(os.environ.get('PORT', 8764))
    parser.add_argument('--port', type=int, default=_default_port)
    parser.add_argument('--lan', action='store_true')
    parser.add_argument('--tunnel', action='store_true')
    args = parser.parse_args()

    ensure_dirs()
    port = args.port

    # 만료된 trash 정리
    try:
        from api.trash import _purge_old_trash
        purged = _purge_old_trash()
        if purged:
            print(f'[trash] {purged}개 만료 항목 삭제')
    except Exception as _te:
        print(f'[trash] purge 실패: {_te}')

    # Disk housekeeping (core/cache_hygiene.py): a dead index build file, the image proxy cache, the crawler's Chrome caches.
    # The version that used to be here looked for *.building.* in data/ while they live in data/var/, so it never found one.
    def _housekeeping_loop():
        import time as _time
        from core.cache_hygiene import HOUSEKEEPING_EVERY_S, run_housekeeping
        while True:
            run_housekeeping()
            _time.sleep(HOUSEKEEPING_EVERY_S)
    threading.Thread(target=_housekeeping_loop, daemon=True).start()

    # Validate index.json on startup: auto-heal ghost entries in background.
    def _validate_index():
        try:
            from core.library_index import heal_index_if_stale
            if heal_index_if_stale():
                from core.library_search import rebuild_search_db
                rebuild_search_db()
        except Exception as _ve:
            print(f'[startup] index validation failed: {_ve}')
        try:
            from core.library_index import heal_stale_series_rows
            healed = heal_stale_series_rows()
            if healed:
                print(f'[startup] repaired the series fields of {healed} index row(s)')
        except Exception as _se:
            print(f'[startup] series field check failed: {_se}')

    # Pre-warm library cache so the first browser request hits cache instead of cold path.
    # Warms: _index_cache, _thread_meta_cache, signature caches (~1.5s total).
    def _warm_library_cache():
        try:
            import time as _wt
            _t0 = _wt.time()
            from core.library_index import load_library_index
            items = load_library_index()
            from api.shared import _get_thread_meta, _library_index_signature, _override_signature, _raw_text_signature
            library_ids = {item['id'] for item in items}
            _get_thread_meta(library_ids)
            _library_index_signature()
            _override_signature()
            _raw_text_signature()
            # The file->series index reads every series file once (~15 s cold); do it now, not on the first Merge.
            from core.series_registry import file_series_index
            file_series_index()
            # The merge-suggestion list (7-18 s cold): compute it now so the first Merge tab opens instantly.
            from api.series import _refresh_suggestions_in_background
            _refresh_suggestions_in_background()
            print(f'[startup] library cache warmed ({len(items)} items) in {round(_wt.time()-_t0,2)}s')
        except Exception as _we:
            print(f'[startup] cache warm failed: {_we}')

    # One thread, one step after the other: the heal and the warm-up are CPU work, and run side by side with the
    # request thread they split the GIL three ways (measured 2026-11-16: the first minute of requests crawled).
    def _startup_background():
        _validate_index()
        _warm_library_cache()
    threading.Thread(target=_startup_background, daemon=True).start()

    # D1 startup sync + R2 book content push
    if _CF_SYNC_ENABLED:
        from cloudflare_sync import _SYNC_TOKEN as _cf_sync_token
        if not _cf_sync_token:
            print('[cf_sync] WARNING: CF_SYNC_TOKEN is empty in .env - cloud sync (D1/R2 push) is silently disabled')
        def _startup_sync():
            result = _cf_startup_pull()
            if result.get('queue'):
                print(f"[cf_sync] 큐 {len(result['queue'])}개 links.txt 추가")
            if result.get('meta_edits'):
                print(f"[cf_sync] fandom/pairing {len(result['meta_edits'])}개 적용")
            _push_books_if_enabled()
            from cloudflare_sync import push_all_books_to_r2
            push_all_books_to_r2()
        threading.Thread(target=_startup_sync, daemon=True).start()

    _is_cloud = 'PORT' in os.environ
    if _is_cloud or args.lan or args.tunnel:
        host = '0.0.0.0'
        if not _ADMIN_TOKEN:
            # Reads are open without a token, so a network-facing server without one would hand out the whole library.
            print('  Refusing to listen on the network without BOOKCHIVE_ADMIN_TOKEN (set a long random value in .env).')
            sys.exit(2)
        lan_ip = _local_ip()
        lan_url = f'http://{lan_ip}:{port}/'
    else:
        host = '127.0.0.1'
        lan_url = None

    local_url = f'http://127.0.0.1:{port}/'

    tunnel_proc, tunnel_url = None, None
    if args.tunnel:
        print('\n  Starting cloudflared tunnel…')
        tunnel_proc, tunnel_url = _start_cloudflared(port)
        if tunnel_proc is None:
            print('\n  ⚠  cloudflared not found.')
        elif tunnel_url is None:
            print('\n  ⚠  cloudflared started but tunnel URL not detected.')

    print('\n' + '─' * 52)
    print(f'  BookChive')
    print('─' * 52)
    print(f'  Local   →  {local_url}')
    if lan_url:
        print(f'  LAN     →  {lan_url}')
    if tunnel_url:
        print(f'  Remote  →  {tunnel_url}')
    print('─' * 52)

    _has_token = bool(_ADMIN_TOKEN)
    _remote_mode = _is_cloud or args.lan or args.tunnel
    if _has_token:
        print(f'  Auth    →  token set (BOOKCHIVE_ADMIN_TOKEN)')
    elif _remote_mode and _ALLOW_REMOTE_WRITES:
        print(f'  Auth    →  ⚠  NO TOKEN — remote writes open (ALLOW_REMOTE_WRITES=1)')
    elif _remote_mode:
        print(f'  Auth    →  loopback-only (set BOOKCHIVE_ADMIN_TOKEN for remote writes)')
    else:
        print(f'  Auth    →  local only')
    print('─' * 52)

    if tunnel_url:
        print(f'\n  Scan to open on any device:\n  {tunnel_url}')
        _print_qr(tunnel_url)
    elif lan_url:
        print(f'\n  Scan to open on same-WiFi devices:\n  {lan_url}')
        _print_qr(lan_url)

    print()
    threading.Timer(2.5, lambda: webbrowser.open(local_url)).start()

    if tunnel_proc:
        import atexit
        atexit.register(tunnel_proc.terminate)

    app.run(host=host, port=port, debug=False, threaded=True, use_reloader=False)
