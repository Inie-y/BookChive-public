"""
이미지 / 영상 로컬 저장 모듈.

본문의 [image: URL], [gif: poster|video_url] 마커를 찾아
- 이미지(JPEG/PNG/BMP) → WebP 변환 저장 (Pillow 사용)
- 이미지(이미 WebP/AVIF/GIF) → 그대로 저장
- 움짤(MP4/WebM) → 원본 그대로 저장 + 포스터 WebP 변환
다운로드 완료 후 마커를 로컬 상대 경로로 교체한다.

의존: Pillow (선택), requests (선택)
"""

import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

try:
    from PIL import Image as _PILImage
    _PILLOW = True
    _LANCZOS = getattr(_PILImage, "Resampling", _PILImage).LANCZOS  # Pillow 10+ compat
except ImportError:
    _PILLOW = False
    _LANCZOS = None

try:
    import requests as _requests
except ImportError:
    _requests = None

# Optional: real gif->mp4 transcoding for the [gif:] path below. Checked once
# at import time, same optional-dependency shape as Pillow/requests above --
# if ffmpeg isn't on PATH, animated gifs fall back to being saved as a plain
# static [image:] image (still correct, just not viewport-playable) instead of
# the old bug of renaming raw gif bytes to ".mp4" and shipping an unplayable
# file. See devlogs/TODO.md gif backend subitem 2/3.
_FFMPEG = shutil.which('ffmpeg')

from core import thread_quote
from core import gif_pyav as _gif_pyav  # noqa: E402 -- PyAV transcode, preferred over the binary


# ── 패턴 ─────────────────────────────────────────────────────────────────────
# thread 파일은 영문(image/gif), 일반 파일은 한글(삽화/움짤) — 둘 다 처리

ILLUST_PAT  = re.compile(r'\[(?:image|삽화): (https?://[^\]\s]+)\]')
GIF_PAT     = re.compile(r'\[(?:gif|움짤): ([^\]]+)\]')
GALLERY_PAT = re.compile(r'\[(?:gallery|갤러리): ([^\]]+)\]')

_IMAGE_EXTS  = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.avif', '.bmp'}
_VIDEO_EXTS  = {'.mp4', '.webm', '.mov', '.m4v'}
_CONVERT_TO_WEBP = {'.jpg', '.jpeg', '.png', '.bmp'}  # Pillow로 WebP 변환 대상
_MAX_DIMENSION = 1200  # 저장 최대 해상도 (px); 초과 시 비율 유지 축소

_DOWNLOAD_HEADERS_BASE = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Accept': 'image/avif,image/webp,image/apng,image/*,video/*,*/*;q=0.8',
}

# Referer is host-specific, not a single global value: CDNs with hotlink
# protection check it against an allowlist. d2ufj6gm1gtdrc.cloudfront.net
# (Postype's main body-image CDN, ~83% of all image markers in raw/) 403s
# on both no-referer and the old hardcoded 'https://twitter.com/' default,
# and only accepts a postype.com referer -- confirmed live: same URL, only
# the header changed, 403 -> 200. That old global default was never correct
# for Postype and silently broke most Postype body-image downloads since
# the feature was introduced (see devlogs/TODO.md gif backend subitem 3/3
# investigation). core/postype_http.py's own crawler requests already use
# 'https://www.postype.com/' for this reason; this brings image_store's
# post-hoc body-image downloader in line with it.
_REFERER_BY_HOST: dict[str, str] = {}
_DEFAULT_REFERER = ''


def _headers_for_url(url: str) -> dict:
    """Download headers with a Referer chosen per target host (see
    _REFERER_BY_HOST above) instead of one hardcoded value for every CDN."""
    host = urlparse(url).hostname or ''
    headers = dict(_DOWNLOAD_HEADERS_BASE)
    headers['Referer'] = _REFERER_BY_HOST.get(host, _DEFAULT_REFERER)
    return headers

_SKIP_DOMAINS = {
    'doubleclick.net', 'googlesyndication.com', 'googletagmanager.com',
}


# ── 경로 헬퍼 ────────────────────────────────────────────────────────────────

def image_dir_for(txt_path: Path) -> Path:
    """txt 파일에 대응하는 이미지 폴더 경로 반환 (생성하지 않음)."""
    return txt_path.parent / 'images' / txt_path.stem


def _ext_from_url(url: str, content_type: str = '') -> str:
    """URL 또는 Content-Type으로 파일 확장자 결정."""
    ct = content_type.lower()
    if 'video/mp4' in ct or 'video/mpeg' in ct:
        return '.mp4'
    if 'video/webm' in ct:
        return '.webm'
    if 'image/webp' in ct:
        return '.webp'
    if 'image/gif' in ct:
        return '.gif'
    if 'image/avif' in ct:
        return '.avif'
    if 'image/png' in ct:
        return '.png'
    path = urlparse(url).path.lower()
    suffix = Path(path).suffix
    if suffix in _IMAGE_EXTS or suffix in _VIDEO_EXTS:
        return suffix
    return '.jpg'


def _should_skip(url: str) -> bool:
    host = urlparse(url).hostname or ''
    return any(host.endswith(d) for d in _SKIP_DOMAINS)


# ── WebP 변환 ────────────────────────────────────────────────────────────────

def _convert_to_webp(path: Path) -> Path:
    """
    JPEG/PNG/BMP → WebP 인플레이스 변환. 변환된 경로 반환.
    Pillow 없거나 이미 WebP/GIF/AVIF/동영상이면 그대로 반환.
    """
    if not _PILLOW:
        return path
    if path.suffix.lower() not in _CONVERT_TO_WEBP:
        return path
    webp = path.with_suffix('.webp')
    if webp.exists():
        try:
            path.unlink()
        except OSError:
            pass
        return webp
    try:
        with _PILImage.open(path) as img:
            if max(img.size) > _MAX_DIMENSION:
                img.thumbnail((_MAX_DIMENSION, _MAX_DIMENSION), _LANCZOS)
            if img.mode == 'RGBA':
                img.save(webp, 'WEBP', lossless=True)
            else:
                rgb = img.convert('RGB')
                rgb.save(webp, 'WEBP', quality=85, method=4)
        path.unlink()
        return webp
    except Exception:
        return path


# ── 다운로드 ────────────────────────────────────────────────────────────────

def _download_one(url: str, dest: Path, session: Any = None, timeout: int = 25) -> bool:
    """
    단일 URL → dest 저장. 이미 존재하면 건너뜀.
    이미지(JPEG/PNG/BMP)는 WebP로 변환 후 dest 경로를 갱신하지 않음 —
    호출자가 _convert_to_webp(dest) 를 호출해서 최종 경로를 쓸 것.
    반환: 성공 여부
    """
    if dest.exists():
        return True
    if _requests is None or _should_skip(url):
        return False
    try:
        sess = session or _requests
        r = sess.get(url, headers=_headers_for_url(url), timeout=timeout, stream=True)
        r.raise_for_status()
        ct = r.headers.get('Content-Type', '')
        if 'text/html' in ct:
            return False
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(dest, 'wb') as f:
            for chunk in r.iter_content(65536):
                f.write(chunk)
        return True
    except Exception:
        return False


def _free_number(image_dir: Path, prefix: str, counter: int) -> int:
    """The first number from `counter` on that no saved file uses: a new download must not stand for an older one."""
    while any(image_dir.glob(f'{prefix}_{counter:03d}.*')) or any(image_dir.glob(f'{prefix}_{counter:03d}_poster.*')):
        counter += 1
    return counter


def _same_file(path: Path) -> Path:
    """An older file in the folder with the same bytes (the picture was saved before): the new copy goes, that one
    stands. Else `path` itself."""
    try:
        size, data = path.stat().st_size, None
        for other in path.parent.glob(f'{path.name.split("_")[0]}_*{path.suffix}'):
            if other == path or other.stat().st_size != size:
                continue
            data = path.read_bytes() if data is None else data
            if other.read_bytes() == data:
                path.unlink()
                return other
    except OSError:
        pass
    return path


def _download_picture(url: str, image_dir: Path, counter: int, session: Any) -> Path | None:
    """Save `url` as a picture of its own in the folder (WebP when it can be); None when it could not be fetched."""
    dest = image_dir / f'illust_{_free_number(image_dir, "illust", counter):03d}{_ext_from_url(url)}'
    if not _download_one(url, dest, session=session):
        return None
    return _same_file(_convert_to_webp(dest))


# ── gif → mp4 트랜스코딩 (선택적, ffmpeg 필요) ──────────────────────────────

def _transcode_gif_to_mp4(gif_path: Path, mp4_dest: Path) -> bool:
    """Real gif bytes -> mp4. PyAV first (ships with `pip install`, same output on every machine),
    then an ffmpeg binary on PATH; False when neither works."""
    if _gif_pyav.transcode_gif_to_mp4(gif_path, mp4_dest):
        return True
    if not _FFMPEG:
        return False
    try:
        result = subprocess.run(
            [
                _FFMPEG, '-y', '-i', str(gif_path),
                '-movflags', 'faststart',
                '-pix_fmt', 'yuv420p',
                # width/height must both be even for yuv420p -- scale keeps
                # the gif's own width, only nudges an odd height down by 1px.
                '-vf', 'scale=trunc(iw/2)*2:trunc(ih/2)*2',
                str(mp4_dest),
            ],
            capture_output=True, timeout=60,
        )
        return result.returncode == 0 and mp4_dest.exists()
    except Exception:
        return False


def _extract_gif_poster(gif_path: Path, poster_dest: Path) -> bool:
    """gif 첫 프레임을 WebP로 저장 (Pillow만 있으면 되고 ffmpeg는 불필요)."""
    if not _PILLOW:
        return False
    try:
        with _PILImage.open(gif_path) as img:
            img.seek(0)
            frame = img.convert('RGB')
            if max(frame.size) > _MAX_DIMENSION:
                frame.thumbnail((_MAX_DIMENSION, _MAX_DIMENSION), _LANCZOS)
            frame.save(poster_dest, 'WEBP', quality=85, method=4)
        return poster_dest.exists()
    except Exception:
        return False


def _download_and_transcode_gif(
    url: str, image_dir: Path, counter: int, session: Any = None,
) -> tuple[str, str] | None:
    """원본 애니메이션 gif를 다운로드해 mp4+포스터 WebP로 변환.

    성공: (poster_rel, video_rel) 반환 (poster_rel은 Pillow 없으면 '').
    실패(다운로드 실패, ffmpeg 없음/실패): None -- 호출자가 정적 [image:]로 폴백.
    """
    counter = _free_number(image_dir, 'gif', counter)
    tmp_gif = image_dir / f'_tmp_gif_{counter:03d}.gif'
    if not _download_one(url, tmp_gif, session=session):
        return None
    try:
        mp4_dest = image_dir / f'gif_{counter:03d}.mp4'
        if not _transcode_gif_to_mp4(tmp_gif, mp4_dest):
            return None
        poster_dest = image_dir / f'gif_{counter:03d}_poster.webp'
        poster_rel = _rel(image_dir, poster_dest) if _extract_gif_poster(tmp_gif, poster_dest) else ''
        return poster_rel, _rel(image_dir, mp4_dest)
    finally:
        try:
            tmp_gif.unlink()
        except OSError:
            pass


# ── 본문 처리 ─────────────────────────────────────────────────────────────────

def _rel(image_dir: Path, file_path: Path) -> str:
    """image_dir 내 file_path를 본문에 저장할 상대 경로로 변환."""
    # 결과: "images/{stem}/{filename}"
    return 'images/' + image_dir.name + '/' + file_path.name


def _process_illust_marker(url: str, image_dir: Path, img_counter: int, session: Any) -> tuple[str, bool]:
    """Download one [image: URL] marker's image. Returns (replacement value
    for the marker, success)."""
    saved = _download_picture(url, image_dir, img_counter, session)
    return (_rel(image_dir, saved), True) if saved else (url, False)


def _process_gif_transcode_marker(
    raw_val: str, video_url: str, image_dir: Path, gif_counter: int, img_counter: int, session: Any,
) -> tuple[str, bool, int]:
    """Bare (no-poster) [gif: video] marker whose URL is a real animated
    .gif -- attempt a real ffmpeg transcode to mp4+poster; on any failure
    (no ffmpeg, download failure, transcode failure) fall back to saving it
    as a plain static [image:] image instead of losing it entirely, which
    consumes one img_counter slot (only in that fallback branch -- a
    successful transcode never touches img_counter). Returns (replacement
    marker text, success, the img_counter value to continue from)."""
    transcoded = _download_and_transcode_gif(video_url, image_dir, gif_counter, session=session)
    if transcoded is not None:
        poster_rel, video_rel = transcoded
        val = f'{poster_rel}|{video_rel}' if poster_rel else video_rel
        return f'[gif: {val}]', True, img_counter

    dest = image_dir / f'illust_{_free_number(image_dir, "illust", img_counter):03d}{_ext_from_url(video_url)}'
    if _download_one(video_url, dest, session=session):
        return f'[image: {_rel(image_dir, _same_file(dest))}]', True, img_counter + 1
    return f'[gif: {raw_val}]', False, img_counter + 1


def _process_gif_video_marker(
    raw_val: str, poster_url: str, video_url: str, image_dir: Path, gif_counter: int, session: Any,
) -> tuple[str, bool]:
    """Normal (non-bare-gif) [gif: poster|video] marker: download the
    video and, if present, the poster. Returns (replacement marker text,
    success) where success matches the original's ok/fail accounting
    exactly -- a poster-only fallback still counts as a failure, even
    though it produces a usable [image: ...] replacement."""
    v_ext  = _ext_from_url(video_url) if video_url else '.mp4'
    if v_ext not in _VIDEO_EXTS:
        v_ext = '.mp4'
    number = _free_number(image_dir, 'gif', gif_counter)
    v_dest = image_dir / f'gif_{number:03d}{v_ext}'
    v_ok   = _download_one(video_url, v_dest, session=session) if video_url else False
    if v_ok:
        v_dest = _same_file(v_dest)

    p_local = ''
    if poster_url:
        p_ext  = _ext_from_url(poster_url)
        # named after the clip it belongs to, which may be an older copy
        p_dest = image_dir / f'{v_dest.stem}_poster{p_ext}'
        saved_poster = p_dest.with_suffix('.webp')
        if saved_poster.exists() and v_dest.stem != f'gif_{number:03d}':
            p_local = _rel(image_dir, saved_poster)
        elif _download_one(poster_url, p_dest, session=session):
            p_local = _rel(image_dir, _convert_to_webp(p_dest))

    if v_ok:
        v_local = _rel(image_dir, v_dest)
        val     = f'{p_local}|{v_local}' if p_local else v_local
        return f'[gif: {val}]', True
    if p_local:
        # 동영상 다운로드 실패 → 포스터만이라도 [삽화]로 저장
        return f'[image: {p_local}]', False
    # 둘 다 실패 → 원본 유지
    return f'[gif: {raw_val}]', False


def _process_gallery_marker(raw_val: str, image_dir: Path, img_counter: int, session: Any) -> tuple[str, int, int, int]:
    """One [gallery: url1||url2||…] marker. Returns (replacement
    joined-by-'||' value, ok delta, fail delta, next img_counter)."""
    raw_urls = [u.strip() for u in raw_val.split('||') if u.strip()]
    local_urls: list[str] = []
    ok_delta = 0
    fail_delta = 0
    for url in raw_urls:
        if not url.startswith('http'):
            local_urls.append(url)
            continue
        saved = _download_picture(url, image_dir, img_counter, session)
        if saved:
            local_urls.append(_rel(image_dir, saved))
            ok_delta += 1
        else:
            local_urls.append(url)
            fail_delta += 1
        img_counter += 1
        time.sleep(0.05)
    return '||'.join(local_urls), ok_delta, fail_delta, img_counter


def _promote_gif_illusts(body: str) -> str:
    """[image: https://x/a.gif] -> [gif: https://x/a.gif] so the gif goes through the mp4 transcode.

    core/html_render.py already classifies every .gif URL as [gif:] at crawl time, but bodies written
    earlier (and Postype's own illustration markers) carry the .gif under [image:], which only downloads
    the raw file: a 10-30 MB gif the phone cannot load. Local `images/...` markers are left alone."""
    def _promote(match: re.Match) -> str:
        url = match.group(1)
        return f'[gif: {url}]' if _ext_from_url(url) == '.gif' else match.group(0)

    return ILLUST_PAT.sub(_promote, body)


def _is_remote(value: str) -> bool:
    return value.strip().lower().startswith(('http://', 'https://'))


def has_remote_media_markers(text: str) -> bool:
    """True when the body still holds a media marker pointing at a remote URL, i.e. when
    download_images_for_file() has something to do. Covers [image:], [gif:] (either half of
    poster|video) and [gallery:]; markers already rewritten to images/... do not count.

    core/writer.py used to gate on ILLUST_PAT alone, so a body whose only remote media were
    [gif: ...gif] markers was never downloaded and every rebuild put the CDN URL back.
    """
    if ILLUST_PAT.search(text):
        return True
    for value in GIF_PAT.findall(text):
        if any(_is_remote(part) for part in value.split('|')):
            return True
    for value in GALLERY_PAT.findall(text):
        if any(_is_remote(part) for part in value.split('||')):
            return True
    return False


def download_images_from_body(
    body: str,
    image_dir: Path,
    session: Any = None,
) -> tuple[str, int, int]:
    """
    본문의 [image: URL], [gif: poster|video], [gallery: url1||url2] 마커를 로컬 다운로드 후 경로로 교체.

    반환: (new_body, 성공 수, 실패 수)
    """
    if not any(pattern.search(body) for pattern in (ILLUST_PAT, GIF_PAT, GALLERY_PAT, thread_quote.LINE_RE)):
        return body, 0, 0
    body = _promote_gif_illusts(body)

    url_to_local: dict[str, str] = {}
    img_counter = 1
    gif_counter = 1
    ok = 0
    fail = 0

    # ── [image: URL] ───────────────────────────────────────────────────────────
    for url in dict.fromkeys(ILLUST_PAT.findall(body)):
        if url in url_to_local:
            continue
        replacement, success = _process_illust_marker(url, image_dir, img_counter, session)
        url_to_local[url] = replacement
        ok, fail = (ok + 1, fail) if success else (ok, fail + 1)
        img_counter += 1
        time.sleep(0.05)

    # ── [gif: poster|video] ──────────────────────────────────────────────────
    gif_url_to_local: dict[str, str] = {}  # raw marker value → replacement marker
    for raw_val in dict.fromkeys(GIF_PAT.findall(body)):
        if raw_val in gif_url_to_local or not any(_is_remote(part) for part in raw_val.split('|')):
            continue                      # already saved: its names must not be handed out again
        pipe = raw_val.find('|')
        if pipe >= 0:
            poster_url = raw_val[:pipe].strip()
            video_url  = raw_val[pipe + 1:].strip()
        else:
            poster_url = ''
            video_url  = raw_val.strip()

        # A bare (no poster) marker whose URL is a *real* .gif -- the crawl-time
        # marker core/html_render.py now emits for animated <img>s -- needs an
        # actual transcode, not a bytes-unchanged rename to .mp4 (the old bug:
        # a browser can't play GIF bytes just because the file is named .mp4).
        # Twitter's own [gif: poster|mp4_url] markers (poster_url set, or a
        # video_url that's already .mp4/.webm) skip this and fall through to
        # the existing download-as-is path below unchanged.
        if not poster_url and video_url and _ext_from_url(video_url) == '.gif':
            replacement, success, img_counter = _process_gif_transcode_marker(
                raw_val, video_url, image_dir, gif_counter, img_counter, session,
            )
            gif_url_to_local[raw_val] = replacement
            ok, fail = (ok + 1, fail) if success else (ok, fail + 1)
            gif_counter += 1
            time.sleep(0.05)
            continue

        replacement, success = _process_gif_video_marker(
            raw_val, poster_url, video_url, image_dir, gif_counter, session,
        )
        gif_url_to_local[raw_val] = replacement
        ok, fail = (ok + 1, fail) if success else (ok, fail + 1)
        gif_counter += 1
        time.sleep(0.05)

    # ── [gallery: url1||url2||…] ───────────────────────────────────────────────
    gallery_url_to_local: dict[str, str] = {}
    for raw_val in dict.fromkeys(GALLERY_PAT.findall(body)):
        if raw_val in gallery_url_to_local:
            continue
        replacement, ok_delta, fail_delta, img_counter = _process_gallery_marker(
            raw_val, image_dir, img_counter, session,
        )
        gallery_url_to_local[raw_val] = replacement
        ok += ok_delta
        fail += fail_delta

    # ── [quote-tweet: {…}] -- the pictures of a quoted post ─────────────────────
    def _rep_quote(m: re.Match) -> str:
        nonlocal ok, fail, img_counter
        quote = thread_quote.parse(m.group(0))
        if not quote or not any(_is_remote(url) for url in quote.get('images') or []):
            return m.group(0)
        pictures = []
        for url in quote['images']:
            saved = _download_picture(url, image_dir, img_counter, session) if _is_remote(url) else None
            if saved:
                pictures.append(_rel(image_dir, saved))
                ok, img_counter = ok + 1, img_counter + 1
            else:
                pictures.append(url)
                fail += _is_remote(url)
        return thread_quote.marker({**quote, 'images': pictures})

    body = thread_quote.LINE_RE.sub(_rep_quote, body)

    # ── 본문 치환 ─────────────────────────────────────────────────────────────
    def _rep_illust(m: re.Match) -> str:
        return '[image: ' + url_to_local.get(m.group(1), m.group(1)) + ']'

    def _rep_gif(m: re.Match) -> str:
        return gif_url_to_local.get(m.group(1), m.group(0))

    def _rep_gallery(m: re.Match) -> str:
        new_val = gallery_url_to_local.get(m.group(1), m.group(1))
        return '[gallery: ' + new_val + ']'

    new_body = ILLUST_PAT.sub(_rep_illust, body)
    new_body = GIF_PAT.sub(_rep_gif, new_body)
    new_body = GALLERY_PAT.sub(_rep_gallery, new_body)
    return new_body, ok, fail


def download_images_for_file(txt_path: Path, session: Any = None) -> tuple[int, int]:
    """
    txt 파일의 [image:] / [gif:] URL 마커를 로컬 파일로 교체한다.
    이미 로컬 경로인 마커는 건너뜀.

    반환: (성공 수, 실패 수)
    """
    try:
        text = txt_path.read_text(encoding='utf-8')
    except Exception:
        return 0, 0

    has_illust  = ILLUST_PAT.search(text)
    has_gif     = GIF_PAT.search(text)
    has_gallery = GALLERY_PAT.search(text)
    if not has_illust and not has_gif and not has_gallery and not thread_quote.LINE_RE.search(text):
        return 0, 0

    img_dir = image_dir_for(txt_path)
    new_text, ok, fail = download_images_from_body(text, img_dir, session=session)
    if new_text != text:
        txt_path.write_text(new_text, encoding='utf-8')
    return ok, fail


# ── 배치 처리 ────────────────────────────────────────────────────────────────

def batch_download_all(output_dir: Path, progress_callback: Any = None) -> tuple[int, int, int]:
    """
    output_dir의 모든 .txt / .thread.txt 파일 이미지를 다운로드한다.
    반환: (처리 파일 수, 총 성공 수, 총 실패 수)
    """
    files = sorted(output_dir.glob('*.txt'))
    total_ok = 0
    total_fail = 0
    processed = 0
    sess = _requests.Session() if _requests else None

    for i, path in enumerate(files, 1):
        if progress_callback:
            progress_callback(i, len(files), path.name)
        ok, fail = download_images_for_file(path, session=sess)
        if ok or fail:
            total_ok += ok
            total_fail += fail
            processed += 1

    return processed, total_ok, total_fail
