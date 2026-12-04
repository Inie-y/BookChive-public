"""File listing, download, search, proxy image, sync upload/list, settings."""
import re
import sys
import time
from pathlib import Path
from typing import Any

from flask import Blueprint, request, jsonify, send_from_directory, Response
from flask.typing import ResponseReturnValue

from api.shared import RAW_DIR, _library_records_response, _etagged_json
from api.jobs import _running_jobs, _running_lock, _queued_jobs
from api.image_paths import existing_image_path
from api.auth import _check_upload_token, _require_admin_for_remote_mutation
from core.library_search import search_library_page, VALID_SEARCH_MODES
from core.settings import (
    load_settings, save_settings, INT_SETTING_RANGES, PROXY_IMAGE_CACHE_DIR, SYNC_WATCH_STATUS_FILE,
)
from core.sync_status import sync_status
from db import search_output_chapters

bp = Blueprint('files', __name__)
_MAX_PROXY_IMAGE_BYTES = 12 * 1024 * 1024

_PROXY_CACHE_DIR = PROXY_IMAGE_CACHE_DIR
_MIME_TO_EXT: dict[str, str] = {
    'image/jpeg': 'jpg', 'image/png': 'png', 'image/gif': 'gif',
    'image/webp': 'webp', 'image/avif': 'avif', 'image/svg+xml': 'svg',
    'image/bmp': 'bmp', 'image/tiff': 'tif',
}
_EXT_TO_MIME: dict[str, str] = {v: k for k, v in _MIME_TO_EXT.items()}


@bp.route('/api/status')
def api_status() -> ResponseReturnValue:
    """Polled by AdminScreen every 1-3s (and by Settings): cheap in-memory job state plus the tiny
    sync-watch heartbeat file. Nothing here scans raw/ or reads failed.log -- the old status row
    that needed those counts was removed (user, 2026-10-15)."""
    with _running_lock:
        running_jobs = [{'label': j['label']} for j in _running_jobs.values()]
        queued_jobs = [{'label': str(j['label']), 'job_id': str(j['job_id'])} for j in _queued_jobs]
    return jsonify({
        'running': bool(running_jobs),
        'running_jobs': running_jobs,
        'queued_count': len(queued_jobs),
        'queued_jobs': queued_jobs,
        'sync': sync_status(SYNC_WATCH_STATUS_FILE, now=time.time()),
    })


@bp.route('/api/files/output/images/<path:filename>')
def serve_output_image(filename: str) -> ResponseReturnValue:
    try:
        # Output images are currently backed by raw/images.
        img_root = (RAW_DIR / 'images').resolve()
        path = existing_image_path(img_root, filename)
        if not path:
            return jsonify({'error': 'not found'}), 404
        return send_from_directory(str(img_root), path.relative_to(img_root).as_posix())
    except Exception:
        return jsonify({'error': 'not found'}), 404


_IMAGE_PROXY_REFERERS = {
    # Keep this map and server/cloudflare/src/worker.js (ALLOWED_PROXY_DOMAINS / IMAGE_PROXY_REFERERS) IDENTICAL:
    # tests/test_image_proxy_allowlist_sync.py fails when they drift (they did: Joara covers, X thread images).
    'cloudfront.net':   'https://www.postype.com/',
    'postype.com':      'https://www.postype.com/',
    'joara.com':        'https://www.joara.com/',
    'meconomynews.com': 'https://www.google.com/',
    'pstatic.net':      'https://blog.naver.com/',
    'naver.net':        'https://blog.naver.com/',
    'dcinside.com':     'https://gall.dcinside.com/',
    'kakaocdn.net':     'https://brunch.co.kr/',
    'twimg.com':        'https://twitter.com/',
    'tumblr.com':       'https://www.tumblr.com/',
    'blogspot.com':     'https://www.blogger.com/',
    'imgur.com':        'https://imgur.com/',
}


@bp.route('/api/tts', methods=['POST'])
def api_tts() -> ResponseReturnValue:
    """The online read-aloud voice: {text} -> audio/wav (core/gemini_tts.py)."""
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    from core.gemini_tts import SpeechError, speech
    try:
        audio = speech(str((request.get_json(silent=True) or {}).get('text') or ''))
    except SpeechError as exc:
        return jsonify({'error': str(exc)}), exc.status
    return Response(audio, content_type='audio/wav')


@bp.route('/api/proxy/image')
def proxy_image() -> ResponseReturnValue:
    from urllib.request import urlopen, Request as UrlRequest
    from urllib.error import URLError
    import urllib.parse
    import hashlib

    url = request.args.get('url', '').strip()
    if not url or not url.startswith(('http://', 'https://')):
        return jsonify({'error': 'invalid url'}), 400

    parsed_host = urllib.parse.urlparse(url).hostname or ''
    allowed = set(_IMAGE_PROXY_REFERERS.keys())
    if not any(parsed_host.endswith(d) for d in allowed):
        return jsonify({'error': 'domain not allowed'}), 403

    # ── Disk cache check ─────────────────────────────────────────────────────
    _PROXY_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    url_hash = hashlib.sha256(url.encode()).hexdigest()[:40]
    for cached in _PROXY_CACHE_DIR.glob(f'{url_hash}.*'):
        if cached.suffix == '.tmp':
            continue
        ext = cached.suffix.lstrip('.')
        mime = _EXT_TO_MIME.get(ext, 'image/jpeg')
        r = send_from_directory(str(_PROXY_CACHE_DIR), cached.name)
        r.headers['Cache-Control'] = 'public, max-age=604800'  # 7 days
        r.headers['Content-Type'] = mime
        return r

    # ── Fetch from origin (open connection, read headers only) ───────────────
    referer = next(
        (v for k, v in _IMAGE_PROXY_REFERERS.items() if parsed_host.endswith(k)),
        'https://www.google.com/'
    )
    _SAFE_IMAGE_TYPES = {
        'image/jpeg', 'image/png', 'image/gif', 'image/webp',
        'image/avif', 'image/svg+xml', 'image/bmp', 'image/tiff',
    }
    try:
        req = UrlRequest(url, headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Referer': referer,
            'Accept': 'image/avif,image/webp,image/apng,image/*,*/*;q=0.8',
        })
        origin_resp = urlopen(req, timeout=15)
    except (URLError, Exception) as exc:
        print(f'[proxy_image] fetch failed for {url}: {exc}', file=sys.stderr)
        return jsonify({'error': 'fetch failed'}), 502

    raw_ct = origin_resp.headers.get('Content-Type', 'image/jpeg')
    cl_str = origin_resp.headers.get('Content-Length', '')
    try:
        if cl_str and int(cl_str) > _MAX_PROXY_IMAGE_BYTES:
            origin_resp.close()
            return jsonify({'error': 'image too large'}), 413
    except (TypeError, ValueError):
        pass
    mime = raw_ct.split(';')[0].strip().lower()
    content_type = mime if mime in _SAFE_IMAGE_TYPES else 'image/jpeg'
    ext = _MIME_TO_EXT.get(content_type, 'jpg')
    cache_file = _PROXY_CACHE_DIR / f'{url_hash}.{ext}'
    tmp_file   = _PROXY_CACHE_DIR / f'{url_hash}.tmp'

    # ── Read body into buffer, enforce size limit before responding ──────────
    chunks: list[bytes] = []
    total: int = 0
    try:
        while True:
            chunk = origin_resp.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > _MAX_PROXY_IMAGE_BYTES:
                return jsonify({'error': 'image too large'}), 413
            chunks.append(chunk)
    finally:
        origin_resp.close()

    body = b''.join(chunks)
    try:
        tmp_file.write_bytes(body)
        tmp_file.replace(cache_file)
    except OSError:
        pass

    return Response(body, content_type=content_type,
                    headers={'Cache-Control': 'public, max-age=604800'})


@bp.route('/api/meta/facets')
def meta_facets() -> ResponseReturnValue:
    """Return all unique authors and tags from the full library index. Used by search suggestions."""
    from core.library_index import load_library_index
    books = load_library_index()
    from core.series_registry import file_series_index
    from core.tag_facets import common_tag_counts, count_tags_by_work, latest_added_by_tag
    authors: dict[str, int] = {}
    for b in books:
        a = str(b.get('author') or '').strip()
        if a and a != 'Unknown':
            authors[a] = authors.get(a, 0) + 1
    # One count per work (a series counts once), not per file: a 300-chapter novel is one entry in a tag's count.
    tags = count_tags_by_work(books, file_series_index())
    sorted_authors = sorted(authors.items(), key=lambda x: (-x[1], x[0]))
    common, singles = common_tag_counts(tags, latest_added_by_tag(books))
    return jsonify({
        'authors': [{'name': n, 'count': c} for n, c in sorted_authors],
        # every tag name, most-used first: typing suggestions can still find a tag only one work has
        'tags': [name for name, _count in sorted(tags.items(), key=lambda x: (-x[1], x[0]))],
        # the search page's tag list: only tags of 2+ works, newest-added first (the count only shades the chip);
        # `tag_singles` = how many rarer ones it leaves out
        'tag_counts': [{'name': n, 'count': c} for n, c in common],
        'tag_singles': singles,
    })


@bp.route('/api/library/version')
def library_version() -> ResponseReturnValue:
    """A short value that changes whenever the library list does (the same signatures the list cache is keyed on). The app keeps
    the list on the device and asks this first: an unchanged value means the 34 MB list need not be downloaded again."""
    import hashlib
    from api.library_cache import (
        _library_index_signature, _override_signature, _raw_text_signature, _series_registry_signature,
    )
    from core.custom_images import custom_images_signature
    signature = repr((_library_index_signature(), _override_signature(), _raw_text_signature(), _series_registry_signature(),
                      custom_images_signature()))
    return jsonify({'version': hashlib.sha1(signature.encode('utf-8')).hexdigest()[:16]})


@bp.route('/api/files/output')
def list_output_files() -> ResponseReturnValue:
    q = request.args.get('q', '').strip()
    tag = request.args.get('tag', '').strip()
    fandom = request.args.get('fandom', '').strip()
    pairing = request.args.get('pairing', '').strip()
    mode = request.args.get('mode', 'all').strip()
    series = request.args.get('series', '').strip()
    author = request.args.get('author', '').strip()
    try:
        offset = max(0, int(request.args.get('offset', 0)))
        limit  = max(1, min(5000, int(request.args.get('limit', 100))))
    except (ValueError, TypeError):
        offset, limit = 0, 100
    try:
        payload = _library_records_response(
            q=q, tag=tag, fandom=fandom, pairing=pairing, offset=offset, limit=limit, mode=mode, series=series, author=author,
        )
        # ?fields=id,title,... : only those keys per row (the Edit tab reads 12 of ~30; see core.row_projection)
        from core.row_projection import parse_fields, project_rows
        fields = parse_fields(request.args.get('fields', ''))
        if fields and isinstance(payload.get('items'), list):
            payload = {**payload, 'items': project_rows(payload['items'], fields)}
        return _etagged_json(payload)
    except Exception as exc:
        print(f'[api/files/output] DB response failed, falling back to file scan: {exc}', file=sys.stderr)
        from mobile_reader import list_books
        q_key = q.casefold()
        tag_key = tag.casefold()
        pairing_key = pairing.casefold()
        books: list[dict[str, Any]] = []
        for book in list_books():
            tags = [str(t) for t in book.get('tags') or []]
            pairing_list = [str(p) for p in book.get('pairing') or []]
            if q_key and not (
                q_key in str(book.get('fileName', '')).casefold()
                or q_key in str(book.get('title', '')).casefold()
                or q_key in str(book.get('author', '')).casefold()
            ):
                continue
            if tag_key and tag_key != 'all' and tag_key not in [t.casefold() for t in tags]:
                continue
            if pairing_key and pairing_key not in [p.casefold() for p in pairing_list]:
                continue
            books.append({
                'id': book.get('id') or book.get('fileName'),
                'name': book.get('fileName'),
                'fileName': book.get('fileName'),
                'path': book.get('path') or str((RAW_DIR / str(book.get('fileName') or '')).resolve()),
                'title': book.get('title'),
                'author': book.get('author'),
                'tags': tags,
                'modified': book.get('modified'),
                'modifiedNs': book.get('modifiedNs'),
                'chapterCount': book.get('chapterCount', 0),
                'adult': bool(book.get('adult')),
            })
        total = len(books)
        page = books[offset:offset + limit]
        return jsonify({'items': page, 'total': total, 'hasMore': (offset + limit) < total,
                        'offset': offset, 'limit': limit,
                        'fallback': True, 'degraded_reason': 'db_failed', 'source': 'file_scan'})


@bp.route('/api/files/raw', methods=['DELETE'])
def delete_raw_archive_files() -> ResponseReturnValue:
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    from core.output import backup_existing_file, _invalidate_parse_cache
    data = request.get_json(silent=True) or {}
    ids = data.get('ids', [])
    if not isinstance(ids, list):
        return jsonify({'error': 'ids must be a list'}), 400
    deleted: list[str] = []
    errors: list[dict[str, str]] = []
    raw_root = RAW_DIR.resolve()
    for name in ids:
        if not isinstance(name, str) or re.search(r'[/\\]|\.\.', name) or not name.endswith('.txt'):
            errors.append({'name': name, 'error': 'invalid filename'})
            continue
        try:
            path = (RAW_DIR / name).resolve()
            if not path.is_relative_to(raw_root):
                errors.append({'name': name, 'error': 'invalid filename'})
                continue
        except Exception:
            errors.append({'name': name, 'error': 'invalid filename'})
            continue
        if not path.exists():
            errors.append({'name': name, 'error': 'not found'})
            continue
        try:
            backup_existing_file(path)
            path.unlink(missing_ok=True)
            _invalidate_parse_cache(path)
            deleted.append(name)
        except Exception as exc:
            errors.append({'name': name, 'error': str(exc)})
    status = 207 if errors and deleted else 200
    return jsonify({'target': 'raw', 'deleted': len(deleted), 'deleted_ids': deleted, 'errors': errors}), status


@bp.route('/api/search/fulltext')
def search_fulltext() -> ResponseReturnValue:
    q = request.args.get('q', '').strip()
    mode = request.args.get('mode', 'all').strip()
    if mode not in VALID_SEARCH_MODES:
        print(f'[api/search/fulltext] unknown mode {mode!r}, defaulting to all', file=sys.stderr)
        mode = 'all'
    try:
        limit = max(1, min(100, int(request.args.get('limit', 50))))
    except (ValueError, TypeError):
        limit = 50
    try:
        offset = max(0, int(request.args.get('offset', 0)))
    except (ValueError, TypeError):
        offset = 0
    if not q:
        return jsonify({'items': [], 'total': 0, 'query': ''})
    try:
        # `total` is the number of ALL matches (not of this page), so the Search page can show numbered pages.
        items, total = search_library_page(q, limit=limit, mode=mode, offset=offset)
        return jsonify({'items': items, 'total': total, 'offset': offset, 'limit': limit, 'query': q})
    except Exception as exc:
        print(f'[api/search/fulltext] failed: {exc}', file=sys.stderr)
        try:
            items = search_output_chapters(q, limit=limit)
            return jsonify({'items': items, 'total': len(items), 'query': q,
                            'fallback': True, 'degraded_reason': 'fts_failed', 'source': 'chapter_scan'})
        except Exception:
            return jsonify({'error': 'search failed', 'items': [], 'total': 0, 'query': q}), 500


def _raw_file(name: str) -> tuple[Path, ResponseReturnValue | None]:
    """The file `name` in raw/, or the error response when the name is unsafe or no such file exists."""
    invalid = (jsonify({'error': 'invalid filename'}), 400)
    if not name or re.search(r'[/\\]|\.\.', name):
        return RAW_DIR, invalid
    try:
        path = (RAW_DIR / name).resolve()
        if not path.is_relative_to(RAW_DIR.resolve()):
            return RAW_DIR, invalid
    except Exception:
        return RAW_DIR, invalid
    if not path.exists():
        return path, (jsonify({'error': 'file not found'}), 404)
    return path, None


@bp.route('/api/download')
def download_file() -> ResponseReturnValue:
    from urllib.parse import quote as _quote
    name = request.args.get('name', '').strip()
    clean = request.args.get('clean', '0') == '1'
    if not name.endswith('.txt'):
        return jsonify({'error': 'invalid filename'}), 400
    path, problem = _raw_file(name)
    if problem:
        return problem
    encoded_name = _quote(name, safe='')
    cd = f"attachment; filename*=UTF-8''{encoded_name}"
    if clean:
        text = path.read_text(encoding='utf-8', errors='replace')
        text = re.sub(r'^---\s*\n.*?\n---\s*\n+', '', text, flags=re.DOTALL)
        return Response(text, mimetype='text/plain; charset=utf-8', headers={'Content-Disposition': cd})
    return send_from_directory(str(RAW_DIR), path.name, as_attachment=True, download_name=path.name)


@bp.route('/api/download/epub')
def download_epub() -> ResponseReturnValue:
    from urllib.parse import quote as _quote
    from core.epub_export import txt_to_epub
    name = request.args.get('name', '').strip()
    if name and not name.endswith('.txt'):
        name += '.txt'                       # the UI sends a book id; its raw file is <id>.txt
    path, problem = _raw_file(name)
    if problem:
        return problem
    try:
        epub_bytes = txt_to_epub(path)
    except Exception as e:
        return jsonify({'error': f'EPUB conversion failed: {e}'}), 500
    epub_name = path.stem + '.epub'
    encoded = _quote(epub_name, safe='')
    return Response(
        epub_bytes, mimetype='application/epub+zip',
        headers={'Content-Disposition': f"attachment; filename*=UTF-8''{encoded}"},
    )


@bp.route('/api/sync/upload', methods=['POST'])
def sync_upload() -> ResponseReturnValue:
    if not _check_upload_token(request):
        return jsonify({'error': 'Authentication failed'}), 403
    files = request.files.getlist('files')
    if not files:
        return jsonify({'error': 'File not found'}), 400
    saved: list[str] = []
    skipped: list[str] = []
    for f in files:
        name = Path(f.filename or '').name
        if not name.endswith('.txt') or '/' in name or '\\' in name:
            skipped.append(name)
            continue
        dest = RAW_DIR / name
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        f.save(dest)
        saved.append(name)
    warnings: list[str] = []
    try:
        from db import refresh_output_db
        refresh_output_db(force=True)
    except Exception as exc:
        warnings.append(f'output DB refresh failed: {exc}')
    try:
        from core.done_index import rebuild_done_index
        rebuild_done_index()
    except Exception as exc:
        warnings.append(f'done-index rebuild failed: {exc}')
    return jsonify({'saved': saved, 'skipped': skipped, 'warnings': warnings})


@bp.route('/api/sync/list', methods=['GET'])
def sync_list() -> ResponseReturnValue:
    if not _check_upload_token(request):
        return jsonify({'error': 'Authentication failed'}), 403
    files: dict[str, dict[str, int]] = {}
    if RAW_DIR.exists():
        for p in RAW_DIR.glob('*.txt'):
            stat = p.stat()
            files[p.name] = {
                'mtime': int(stat.st_mtime),
                'mtimeNs': int(stat.st_mtime_ns),
                'size': int(stat.st_size),
            }
    return jsonify(files)


@bp.route('/api/settings', methods=['GET'])
def get_settings() -> ResponseReturnValue:
    return jsonify(load_settings())


@bp.route('/api/settings', methods=['POST'])
def post_settings() -> ResponseReturnValue:
    guard = _require_admin_for_remote_mutation()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    settings = load_settings()
    known_keys = set(settings.keys())
    for k, v in data.items():
        if k not in known_keys:
            continue
        if k in INT_SETTING_RANGES:
            try:
                settings[k] = int(v)
            except (TypeError, ValueError):
                settings[k] = v
        else:
            settings[k] = v
    save_settings(settings)
    return jsonify({'ok': True})
