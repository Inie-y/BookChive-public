"""Filesystem layout helpers for the BookChive library store."""

from __future__ import annotations

import hashlib
import itertools
import threading
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from core.library_constants import STABLE_PREFIXES, is_stable_file_id  # noqa: F401 -- re-exported, callers unaffected
from core import book_body_store, book_meta_store, book_text, first_added
from core.settings import LIBRARY_DIR


RAW_NAME = "raw.txt"
OUTPUT_NAME = "output.txt"
IMAGES_DIR_NAME = "images"
_TMP_COUNTER = itertools.count()
IMAGE_MARK_RE = re.compile(r'\[(?:image|img|삽화):\s*([^\]]+)\]', re.IGNORECASE)


@dataclass(frozen=True)
class LibraryEntity:
    id: str
    root: Path
    raw_path: Path
    output_path: Path

    @property
    def source_path(self) -> Path:
        return self.raw_path if self.raw_path.exists() else self.output_path

    @property
    def images_dir(self) -> Path:
        return self.root / IMAGES_DIR_NAME


def stable_file_id(path: Path) -> str:
    stem = re.sub(r"[^A-Za-z0-9가-힣_-]+", "_", path.stem).strip("_").lower()
    stem = stem[:48] or "work"
    digest = hashlib.sha1(str(path.name).encode("utf-8", errors="ignore")).hexdigest()[:10]
    return f"{stem}_{digest}"


def _platform_prefix(url: str) -> str:
    """URL에서 플랫폼 접두사를 추출한다."""
    try:
        host = urlparse(url).netloc.lower()
    except Exception:
        return "web"
    if "postype.com" in host:
        return "postype"
    if "joara.com" in host:
        return "joara"
    if "twitter.com" in host or "x.com" in host:
        return "twitter"
    if "lezhin.com" in host:
        return "lezhin"
    if "dcinside.com" in host:
        return "dc"
    if "kakuyomu.jp" in host:
        return "kakuyomu"
    if "asianfanfics.com" in host:
        return "asianfanfics"
    if "blog.naver.com" in host:
        return "naver"
    if host.endswith(".tistory.com"):
        return "tistory"
    if host.endswith(".egloos.com"):
        return "egloos"
    if "brunch.co.kr" in host:
        return "brunch"
    return "web"


def _dc_gallery_type(path: str) -> str:
    """DC URL 경로에서 갤러리 종류 접두사를 반환한다."""
    if "/mgallery/" in path:
        return "mgall"
    if "/mini/" in path:
        return "mini"
    return "gall"


def _source_id_from_url(url: str) -> str:
    """URL에서 소스 ID(포스트/책 ID)를 추출한다. 없으면 빈 문자열."""
    try:
        parsed = urlparse(url)
        # postype: /post/1000007 → 1000007
        m = re.search(r'/post/(\d+)', parsed.path)
        if m:
            return m.group(1)
        # joara: bookCode=100018
        m = re.search(r'bookCode=(\d+)', parsed.query)
        if m:
            return m.group(1)
        # joara book: /book/12345
        m = re.search(r'/(?:book|series)/(\d+)', parsed.path)
        if m:
            return m.group(1)
        # twitter: /status/123456789
        m = re.search(r'/(?:status|article)/(\d+)', parsed.path)
        if m:
            return m.group(1)
        # dcinside: ?id=samplegall&no=1000021  →  mgall_samplegall_1000021
        if "dcinside.com" in parsed.netloc:
            qs = dict(pair.split("=", 1) for pair in parsed.query.split("&") if "=" in pair)
            gall_id = qs.get("id", "")
            no = qs.get("no", "")
            if gall_id and no and no.isdigit():
                gtype = _dc_gallery_type(parsed.path)
                return f"{gtype}_{gall_id}_{no}"
        # kakuyomu: /works/{work_id}/episodes/{episode_id}
        if "kakuyomu.jp" in parsed.netloc:
            m = re.search(r'/works/(\d+)/episodes/(\d+)', parsed.path)
            if m:
                return f"{m.group(1)}_{m.group(2)}"
        # asianfanfics: /story/view/{story_id}/{chapter_id}/{slug}
        if "asianfanfics.com" in parsed.netloc:
            m = re.search(r'/story/view/(\d+)/(\d+)', parsed.path)
            if m:
                return f"{m.group(1)}_{m.group(2)}"
        # naver blog: blog.naver.com/{userId}/{logNo}
        if "blog.naver.com" in parsed.netloc:
            parts = [p for p in parsed.path.strip("/").split("/") if p]
            if len(parts) >= 2 and parts[-1].isdigit():
                return f"{parts[-2]}_{parts[-1]}"
        # tistory: {subdomain}.tistory.com/{postNo}
        if parsed.netloc.endswith(".tistory.com"):
            subdomain = parsed.netloc.split(".tistory.com")[0]
            m = re.search(r'/(\d+)', parsed.path)
            if m and subdomain:
                return f"{subdomain}_{m.group(1)}"
        # egloos: {userId}.egloos.com/v/{postNo}  or /{postNo}
        if parsed.netloc.endswith(".egloos.com"):
            user_id = parsed.netloc.split(".egloos.com")[0]
            m = re.search(r'/(?:v/)?(\d+)', parsed.path)
            if m and user_id:
                return f"{user_id}_{m.group(1)}"
        # brunch: brunch.co.kr/@{handle}/{postId}
        if "brunch.co.kr" in parsed.netloc:
            m = re.match(r'/@([\w-]+)/(.+)', parsed.path)
            if m:
                return f"{m.group(1)}_{m.group(2).strip('/')}"
        # 마지막 경로 세그먼트가 숫자면 ID로 사용
        last = parsed.path.rstrip("/").rsplit("/", 1)[-1]
        if last.isdigit():
            return last
    except Exception:
        pass
    return ""


def _normalize_url_for_hashing(url: str) -> str:
    """해싱 전 URL을 플랫폼별로 정규화한다. 같은 콘텐츠는 항상 같은 hash를 갖도록."""
    # x.com → twitter.com
    return re.sub(r'https?://(?:www\.)?x\.com/', 'https://twitter.com/', url, count=1)


def generate_file_id(seed: str) -> str:
    """URL 또는 시드 문자열에서 재현 가능한 file_id를 생성한다.

    URL이면 platform_sourceid_hash8 형식.
    URL이 아니면 slug_hash10 형식.
    """
    import time as _time
    raw = str(seed or "").strip()
    # 해싱 전 URL 정규화 (x.com ↔ twitter.com 등 동일 콘텐츠 수렴)
    text = _normalize_url_for_hashing(raw) if "://" in raw else raw
    text = text or _time.strftime("%Y%m%d")  # hash seed: 날짜 사용해 재현성 유지
    digest = hashlib.sha1(text.encode("utf-8", errors="ignore")).hexdigest()

    if "://" in raw:
        platform = _platform_prefix(raw)
        source_id = _source_id_from_url(raw)
        if source_id:
            return f"{platform}_{source_id}_{digest[:8]}"
        # ID 추출 실패 시 URL 경로 마지막 세그먼트 slug 사용
        try:
            last = urlparse(raw).path.rstrip("/").rsplit("/", 1)[-1]
            slug = re.sub(r"[^A-Za-z0-9가-힣_-]+", "_", last).strip("_").lower()[:32]
        except Exception:
            slug = ""
        slug = slug or "page"
        return f"{platform}_{slug}_{digest[:8]}"

    # URL이 아닌 경우 — local_ 접두사로 통일 (정렬 시 구분 용이)
    stem = re.sub(r"[^A-Za-z0-9가-힣_-]+", "_", raw).strip("_").lower()[:40]
    if not stem:
        return f"local_{_time.strftime('%Y%m%d')}_{digest[:8]}"
    return f"local_{stem}_{digest[:8]}"


# Platforms whose _source_id_from_url() value identifies exactly ONE post.
# Deliberately excludes "joara" (bookCode is the BOOK -- every chapter shares
# it, and data/library holds many joara_<bookCode>_* ids) and "web" (a trailing
# number is only a guess). Reusing an id by source id on those would overwrite
# or hide distinct content.
_ONE_POST_PER_SOURCE_ID = frozenset({
    "postype", "twitter", "dc", "kakuyomu", "asianfanfics", "naver", "tistory", "egloos", "brunch",
})


def _source_key_prefix(url: str) -> str:
    """`<platform>_<source_id>_` for URLs whose source id is one-post-unique,
    else "". The trailing underscore makes the match exact, not a prefix of a
    longer id (post 2200116 vs 22001163)."""
    platform = _platform_prefix(url)
    source_id = _source_id_from_url(url)
    if platform not in _ONE_POST_PER_SOURCE_ID or not source_id:
        return ""
    return f"{platform}_{source_id}_"


def find_library_id_by_source(url: str, library_dir: Path) -> str:
    """Find an existing library folder for the same post, ignoring URL variants.

    generate_file_id() hashes the whole URL string, so the same post opened
    with a different query/handle gets a different hash suffix. The stable
    part is `<platform>_<source_id>_`; look that up instead. Returns "" when
    nothing matches or the platform's source id is not one-post-unique.
    """
    prefix = _source_key_prefix(url)
    if not prefix:
        return ""
    try:
        # os.listdir + str.startswith: building ~4k pathlib objects just to read `.name` cost ~0.4s per
        # call on the real library, and this runs on every popup open AND every capture.
        has_meta = book_meta_store.ids()
        candidates = sorted(name for name in os.listdir(library_dir) if name.startswith(prefix) and name in has_meta)
    except OSError:
        return ""
    return candidates[0] if candidates else ""


def find_raw_id_by_source(url: str, raw_dir: Path) -> str:
    """Same lookup as find_library_id_by_source() against raw/<id>.txt -- covers
    a post that was saved but whose library/ entry was never built."""
    prefix = _source_key_prefix(url)
    if not prefix:
        return ""
    try:
        candidates = sorted(
            name[:-len(".txt")] for name in os.listdir(raw_dir)
            if name.startswith(prefix) and name.endswith(".txt")
        )
    except OSError:
        return ""
    return candidates[0] if candidates else ""


def find_existing_id_by_source(url: str, library_dir: Path, raw_dir: Path) -> str:
    """The file_id already used for this post, if any (library wins over raw)."""
    return find_library_id_by_source(url, library_dir) or find_raw_id_by_source(url, raw_dir)


def entity_for_id(file_id: str) -> LibraryEntity:
    root = LIBRARY_DIR / file_id
    return LibraryEntity(
        id=file_id,
        root=root,
        raw_path=root / RAW_NAME,
        output_path=root / OUTPUT_NAME,
    )


def scan_library_entities() -> list[LibraryEntity]:
    if not LIBRARY_DIR.exists():
        return []
    from core.library_constants import load_excluded_ids
    excluded = load_excluded_ids()
    has_text = book_body_store.ids()
    result = []
    for root in sorted((p for p in LIBRARY_DIR.iterdir() if p.is_dir()), key=lambda p: p.name.casefold()):
        if root.name in excluded:
            continue
        entity = entity_for_id(root.name)
        if entity.raw_path.exists() or entity.id in has_text:
            result.append(entity)
    return result


def ensure_entity_dir(file_id: str) -> LibraryEntity:
    """Create the entity's folder and, the first time the id is seen, record its "first added" time
    (core.first_added keeps it; a rebuild or a recrawl never changes it)."""
    entity = entity_for_id(file_id)
    is_new = not entity.root.exists()
    entity.root.mkdir(parents=True, exist_ok=True)
    if is_new and first_added.get(file_id) is None:
        first_added.set_if_absent(file_id, int(time.time() * 1000))
    return entity


def discard_unbuilt_entity_dir(file_id: str) -> bool:
    """Remove library/<file_id>/ when a build failed and it is empty. ensure_entity_dir() creates the
    folder BEFORE the raw is parsed, so every failed parse used to leave a folder with no output.txt
    that hides the failure (145 of them by 2026-10-14). A folder with anything in it (output.txt,
    metadata.json, images) is never touched. Returns True when a folder was removed."""
    root = entity_for_id(file_id).root
    if not root.is_dir() or any(root.iterdir()) or book_body_store.exists(file_id):
        return False
    try:
        root.rmdir()
    except OSError as exc:
        print(f'[library_store] could not remove unbuilt folder {file_id}: {exc}')
        return False
    return True


def write_text_atomic(path: Path, text: str, attempts: int = 10) -> None:
    """Write text to `path` atomically. Every call uses its OWN temp file (pid + thread + counter):
    a shared `<name>.tmp` let two writers (app.py, sync-watch, native host, or two threads) write into
    each other's temp file and leave a valid document followed by a stale tail (2026-10-14: index.json
    became unreadable). The temp file is removed if the replace never succeeds."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.{next(_TMP_COUNTER)}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(attempts):
            try:
                tmp.replace(path)
                return
            except PermissionError:
                # Windows: the target can be held open for a moment by a reader (another process, the
                # sync, antivirus) and replace fails with [WinError 5]; it clears within milliseconds.
                # Without the retry the index helpers swallowed it and index.json silently stayed stale.
                if attempt == attempts - 1:
                    raise
                time.sleep(0.1 * (attempt + 1))        # 10 attempts = ~4.5 s: app.py, sync-watch and the native host all read index.json
    finally:
        tmp.unlink(missing_ok=True)       # gone after a successful replace; cleans up after a failure
