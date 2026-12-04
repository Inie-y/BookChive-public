"""Series registry — platform series_id를 raw file_id 목록에 매핑한다.

구조:
  series/                          ← 디렉토리
    postype_1000016.json           ← series_id의 ':' → '_' 로 치환한 파일명
    joara_100018.json
    naver_blog_exampleuser.json

각 파일 포맷:
  {
    "id":       "postype:1000016",
    "title":    "수열의 합 시리즈",
    "author":   "가명여덟",
    "platform": "postype",
    "sources": [
      {"file_id": "postype_10000011_c4b2a1d3", "published_at": "2024-03-15"},
      {"file_id": "postype_10000012_e5f6g7h8", "published_at": "2024-03-22"}
    ]
  }

설계 원칙:
- series/ 는 raw 파일의 파생 인덱스. scripts/rebuild_series_index.py 로 언제든 재생성 가능.
- sources 순서: published_at 오름차순 → 없으면 삽입 순서 유지.
- 같은 시리즈에 대한 동시 쓰기는 per-series lock으로 보호.
- 구 포맷(entries 키)은 _get_sources()로 읽기 호환.
"""

from __future__ import annotations

import copy
import json
import os
import re
import threading
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.settings import SERIES_DIR

# Minimum registered (browsable) sources for a group to count as a real
# "series" on ANY surface. Fewer than this and it's a stub / in-progress /
# leftover entry, not something to list, badge, or surface as a finished
# series. Read by api/series.py::series_list(), series_summary_for_file()
# below, and mobile_reader._series_membership_payload() so all three agree
# on one threshold instead of three hand-copied `< 2` literals
# (Anti-Spaghetti Rule 3 — shared policy, single source).
MIN_SERIES_SOURCES = 2

_locks: dict[str, threading.Lock] = {}
_locks_mutex = threading.Lock()
_series_file_index_cache: dict = {"signature": None, "file_to_series": None}


def _get_lock(series_id: str) -> threading.Lock:
    with _locks_mutex:
        if series_id not in _locks:
            _locks[series_id] = threading.Lock()
        return _locks[series_id]


def _series_path(series_id: str) -> Path:
    # Strip all path-unsafe characters (including Windows backslash) to prevent traversal.
    safe_id = re.sub(r'[/\\:*?"<>|]', '_', series_id).strip('.')
    if not safe_id:
        raise ValueError(f"Invalid series_id: {series_id!r}")
    # The regex above removed every separator, so the name cannot leave SERIES_DIR. No resolve():
    # two resolve() calls per lookup cost ~17 ms each on this disk, x1,353 lookups per list build.
    if safe_id in ('.', '..') or os.sep in safe_id or (os.altsep and os.altsep in safe_id):
        raise ValueError(f"series_id resolves outside SERIES_DIR: {series_id!r}")
    return SERIES_DIR / (safe_id + ".json")


# path -> ((mtime_ns, size), parsed). Keyed on the file's own stat so a write from ANY process
# (sync-watch, app.py, a script) is seen on the next read; no invalidation hook can be forgotten.
_series_json_cache: dict[Path, tuple[tuple[int, int], dict]] = {}


def _load_series_shared(series_id: str) -> dict:
    """The memoized parsed dict itself -- READ-ONLY, callers must not mutate it."""
    return _parsed_series_file(_series_path(series_id))


def _parsed_series_file(path: Path) -> dict:
    """Parsed JSON of one series file, re-read only when its (mtime, size) changed. {} when missing/unreadable."""
    try:
        stat = path.stat()
    except OSError:
        return {}
    stamp = (stat.st_mtime_ns, stat.st_size)
    hit = _series_json_cache.get(path)
    if hit and hit[0] == stamp:
        return hit[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    _series_json_cache[path] = (stamp, data)
    return data


def _load_series(series_id: str) -> dict:
    return copy.deepcopy(_load_series_shared(series_id))


def _save_series(series_id: str, data: dict) -> None:
    SERIES_DIR.mkdir(parents=True, exist_ok=True)
    path = _series_path(series_id)
    # Stamped on every write (register_entry, remove_entry, and any future
    # writer alike) rather than at each call site, so there is exactly one
    # place that can get it wrong (Anti-Spaghetti Rule 3). Surfaced by
    # api/series.py::series_list() -> design/screens/series/index.tsx's
    # `.series-card__updated` (devlogs/TODO.md, "Follow-up to the 2026-09-06
    # Merge-tab redesign" sub-item 1).
    data["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    # Atomic tmp-write + replace (as core/overrides.py does) -- a plain write_text() to an EXISTING file was
    # confirmed (2026-08-25, while wiring api/library_cache.py's list-page
    # seriesCount badge) to not bump the parent directory's mtime on this
    # filesystem, which api/library_cache.py's cache-invalidation signature
    # would otherwise need to work around per-file instead of relying on the
    # cheap dir-mtime fast path every other *_signature() helper uses. This
    # also buys the usual atomic-write crash-safety (no half-written JSON on
    # a mid-write interruption) that write_text() alone doesn't have.
    from core.library_store import write_text_atomic
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=2))
    _invalidate_series_file_index()
    invalidate_series_cache()


def _read_series_dir_signature() -> tuple | None:
    try:
        stat = SERIES_DIR.stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


_UNPINNED = object()
_pinned = threading.local()


def _series_dir_signature() -> tuple | None:
    pinned: Any = getattr(_pinned, "signature", _UNPINNED)
    return _read_series_dir_signature() if pinned is _UNPINNED else pinned


@contextmanager
def pinned_series_snapshot() -> Iterator[None]:
    """Read the series dir signature ONCE for the calling thread while the block runs.

    A list build asks for the series of every row (3,700 calls); each call stat'ed the directory
    (~2 ms each on this disk = ~8 s). Other threads are unaffected (thread-local), and a write made
    inside the block still shows up on the next call after the block."""
    previous = getattr(_pinned, "signature", _UNPINNED)
    _pinned.signature = _read_series_dir_signature()
    try:
        yield
    finally:
        _pinned.signature = previous


def _invalidate_series_file_index() -> None:
    _series_file_index_cache["signature"] = None
    _series_file_index_cache["file_to_series"] = None


# A cold read (server start, files written by another process) waits on the disk for every file, one open after the
# other: 577 files took 12-17 s. Opening them from a few threads overlaps those waits (measured 2.8 s -> 0.7 s).
_PREFETCH_MIN_FILES = 24
_PREFETCH_WORKERS = 8


def _prefetch_series_files(paths: list[Path]) -> None:
    """Fill _series_json_cache for `paths` using a small thread pool. Pure warm-up: _parsed_series_file() still
    decides what is current (it re-reads a changed file), so a miss here only means the later loop reads it itself."""
    if len(paths) < _PREFETCH_MIN_FILES:
        return
    try:
        with ThreadPoolExecutor(max_workers=_PREFETCH_WORKERS) as pool:
            list(pool.map(_parsed_series_file, paths))
    except RuntimeError:
        return      # interpreter shutting down (a daemon thread got here late): the caller's loop reads the files itself


def _series_file_index(copy_result: bool = True) -> dict[str, str]:
    """{file_id: series_id}. copy_result=False hands back the cached dict itself: read-only callers
    in a per-row loop (find_series_for_file) must not copy thousands of entries per call."""
    signature = _series_dir_signature()
    cached = _series_file_index_cache.get("file_to_series")
    if cached is not None and _series_file_index_cache.get("signature") == signature:
        return dict(cached) if copy_result else cached
    mapping: dict[str, str] = {}
    if SERIES_DIR.exists():
        # Rebuilt after EVERY series write (invalidation), so unchanged files must not be re-read:
        # ~350 files at ~40 ms per open made one Merge take 15 s (2026-10-14).
        paths = list(SERIES_DIR.glob("*.json"))
        _prefetch_series_files(paths)
        for path in paths:
            data = _parsed_series_file(path)
            sid = str(data.get("id") or "")
            if not sid:
                continue
            for source in _get_sources(data):
                file_id = str(source.get("file_id") or "")
                if file_id:
                    mapping[file_id] = sid
    _series_file_index_cache["signature"] = signature
    _series_file_index_cache["file_to_series"] = dict(mapping)
    return mapping


_KNOWN_PLATFORMS = {"joara", "postype", "kakao", "naver", "dcinside", "arca", "twitter", "web"}


def platform_from_file_id(file_id: str) -> str:
    """file_id 접두사로 플랫폼을 추론한다. 알 수 없으면 빈 문자열."""
    prefix = str(file_id or "").split("_")[0]
    return prefix if prefix in _KNOWN_PLATFORMS else ""


def _get_sources(entry: dict) -> list:
    """구 포맷(entries: [str]) + 신 포맷(sources: [{file_id, published_at, platform}]) 모두 읽는다."""
    series_platform = str(entry.get("platform") or "")
    raw = entry.get("sources") or entry.get("entries") or []
    result = []
    for item in raw:
        if isinstance(item, str):
            result.append({
                "file_id":      item,
                "published_at": "",
                "platform":     platform_from_file_id(item) or series_platform,
            })
        elif isinstance(item, dict) and item.get("file_id"):
            src = dict(item)
            if not src.get("platform"):
                src["platform"] = platform_from_file_id(src["file_id"]) or series_platform
            result.append(src)
    return result


def _sort_sources(sources: list) -> list:
    """published_at 오름차순. 없는 항목은 뒤로."""
    def _key(s: dict) -> tuple[int, str]:
        d = str(s.get("published_at") or "")
        return (0 if d else 1, d)
    return sorted(sources, key=_key)


def find_or_create_synthetic_series_id(file_ids: list[str]) -> str:
    """Return a series_id for a group of file_ids that has no real platform
    series_id (title-fallback/manual-match merge candidates -- see
    devlogs/TODO.md's "Retire physical series merging" TODO). If any member
    is already registered under some series_id (real or synthetic), reuse
    that one so a group already tracked doesn't drift to a new key when a
    new chapter joins it later. Otherwise mint a fresh "manual:<uuid4>" key
    -- register_entry()/get_series() are already fully generic over the
    series_id string shape, so nothing else needs to change to support it.
    """
    file_to_series = _series_file_index()
    for file_id in file_ids:
        existing = file_to_series.get(file_id)
        if existing:
            return existing
    return f"manual:{uuid.uuid4()}"


def register_entries(
    *,
    series_id: str,
    title: str,
    author: str,
    platform: str,
    file_ids: list[str],
    published_at: dict[str, str] | None = None,
    source_platform: str = "",
) -> None:
    """Register several raw file_ids in ONE series with ONE read and ONE write of the series file.

    Per-id semantics are exactly register_entry's: a new id is appended, an existing one only gets
    published_at / platform refreshed. An empty `title` / `author` leaves the series' own values alone.
    Adding a file to a 60-member series used to rewrite the whole series file 61 times (1.5 s on this disk).

    published_at: optional {file_id: date}. source_platform: platform of every id (else inferred per id from
    its prefix, then the series platform)."""
    ids = [fid for fid in file_ids if fid]
    if not series_id or not ids:
        return
    dates = published_at or {}
    with _get_lock(series_id):
        data = _load_series(series_id)
        if not data:
            data = {
                "id":       series_id,
                "title":    title or "",
                "author":   author or "",
                "platform": platform or "",
                "aliases":  [],
                "variants": [],
                "sources":  [],
            }
        if title:
            data["title"] = title
        if author:
            data["author"] = author
        # 기존 파일에 aliases/variants 없으면 빈 리스트로 초기화
        data.setdefault("aliases", [])
        data.setdefault("variants", [])

        sources = _get_sources(data)
        by_id = {s["file_id"]: s for s in sources}
        for file_id in ids:
            resolved_platform = source_platform or platform_from_file_id(file_id) or platform or ""
            published = dates.get(file_id, "")
            existing = by_id.get(file_id)
            if existing:
                if published:
                    existing["published_at"] = published
                if resolved_platform:
                    existing["platform"] = resolved_platform
            else:
                entry = {"file_id": file_id, "published_at": published or "", "platform": resolved_platform}
                sources.append(entry)
                by_id[file_id] = entry

        data["sources"] = _sort_sources(sources)
        _save_series(series_id, data)


def register_entry(
    *,
    series_id: str,
    title: str,
    author: str,
    platform: str,
    file_id: str,
    published_at: str = "",
    source_platform: str = "",
) -> None:
    """raw file_id를 series에 등록한다. 이미 있으면 published_at / platform만 갱신.

    source_platform: 이 file_id가 실제로 속한 플랫폼.
        생략하면 file_id 접두사 → series platform 순으로 자동 추론한다.
        크로스플랫폼 등록(포스타입 파일을 조아라 시리즈에 추가 등)에 명시적으로 사용.
    """
    register_entries(
        series_id=series_id, title=title, author=author, platform=platform, file_ids=[file_id],
        published_at={file_id: published_at} if published_at else None, source_platform=source_platform,
    )


def remove_entry(*, series_id: str, file_id: str) -> None:
    """raw 파일 삭제 시 series에서 해당 file_id를 제거한다."""
    if not series_id or not file_id:
        return
    with _get_lock(series_id):
        data = _load_series(series_id)
        if not data:
            return
        sources = _get_sources(data)
        data["sources"] = [s for s in sources if s["file_id"] != file_id]
        _save_series(series_id, data)


def remove_entry_from_all(file_id: str) -> list[str]:
    """series_id를 모르더라도 file_id를 모든 series에서 제거한다. 제거된 series_id 목록 반환."""
    if not file_id:
        return []
    removed_from: list[str] = []
    if not SERIES_DIR.exists():
        return []
    indexed_series = _series_file_index().get(file_id)
    paths = [_series_path(indexed_series)] if indexed_series else list(SERIES_DIR.glob("*.json"))
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        sid = data.get("id", "")
        sources = _get_sources(data)
        if any(s["file_id"] == file_id for s in sources):
            with _get_lock(sid):
                data["sources"] = [s for s in sources if s["file_id"] != file_id]
                path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            removed_from.append(sid)
    if removed_from:
        _invalidate_series_file_index()
        invalidate_series_cache()
    return removed_from


# Series a person created by hand keep their title/aliases/order even when empty; every other
# series is derived (platform series, merge suggestions) and is rebuilt when its books come back.
USER_SERIES_PREFIXES = ("custom:", "user_")


def is_auto_series(series_id: str) -> bool:
    return not str(series_id or "").startswith(USER_SERIES_PREFIXES)


def prune_if_empty(series_id: str) -> bool:
    """Delete `series_id` when it is a derived series with no sources left. True if deleted.
    The one rule for every path that removes a book from a series (trash, "remove from series")."""
    if not series_id or not is_auto_series(series_id):
        return False
    data = _load_series_shared(series_id)
    if not data or _get_sources(data):
        return False
    return delete_series(series_id)


def release_file(file_id: str) -> list[str]:
    """remove_entry_from_all + prune the derived series that this left empty. Returns ALL series it left."""
    left = remove_entry_from_all(file_id)
    for sid in left:
        prune_if_empty(sid)
    return left


def delete_series(series_id: str) -> bool:
    """Delete one series' registry file. Returns True if a file was removed.
    Bumps the in-memory generation so all_series() / series_generation()
    reflect the deletion immediately (the raw _series_path(...).unlink() the
    HTTP delete route used before did not, leaving all_series() serving the
    deleted entry from cache for the rest of the process)."""
    if not series_id:
        return False
    path = _series_path(series_id)
    if not path.exists():
        return False
    path.unlink()
    _invalidate_series_file_index()
    invalidate_series_cache()
    return True


def reset_registry() -> tuple[int, list[str]]:
    """Delete all series registry JSON files so consolidation candidates are
    re-detected fresh. Returns (deleted_count, errors). Bumps this module's
    own in-memory generation (all_series() / series_generation()); callers
    still own the OTHER caches — see api/series.py's
    _reset_registry_and_invalidate, the single shared caller for both the
    HTTP route and api/run.py's split-all-rebuild job."""
    if not SERIES_DIR.exists():
        return 0, []
    deleted = 0
    errors: list[str] = []
    for p in SERIES_DIR.glob("*.json"):
        try:
            p.unlink()
            deleted += 1
        except Exception as e:
            errors.append(str(e))
    if deleted:
        _invalidate_series_file_index()
        invalidate_series_cache()
    return deleted, errors


def get_series(series_id: str) -> dict | None:
    data = _load_series(series_id)
    return data if data else None


def file_series_index() -> dict[str, str]:
    """Public read-only view of the cached {file_id: series_id} map.

    Thin wrapper around the private _series_file_index() so callers outside
    this module (core.merge_suggestions, to skip already-registered merge
    groups) don't reach into a private name. Bulk + cached -- prefer this
    over calling find_series_for_file() per file_id in a loop.
    """
    return _series_file_index()


def find_series_for_file(file_id: str) -> dict | None:
    """Return the full series entry (id/title/author/sources) that `file_id`
    belongs to, or None if it isn't registered in any series. Public wrapper
    around the private file_id -> series_id index (_series_file_index())
    used internally by find_or_create_synthetic_series_id() -- this is the
    lookup devlogs/TODO.md's "retire physical series merging" sub-item ②
    needs to expose series membership to the frontend (no caller existed
    before this)."""
    series_id = _series_file_index(copy_result=False).get(file_id)
    if not series_id:
        return None
    return get_series(series_id)


def series_summary_for_file(file_id: str, views_by_id: dict[str, int] | None = None) -> dict | None:
    """Cheap version of find_series_for_file() for list/card contexts:
    {"id": ..., "count": N} only, no per-member chapter counts. Returns None
    for a series of only 1 registered member (not worth surfacing), matching
    mobile_reader._series_membership_payload()'s same threshold.

    devlogs/TODO.md "retire physical series merging" sub-item ③ (Library UI
    "외 N편" badge) needs this for potentially hundreds of rows per list
    page -- unlike the single-book detail page, per-row per-member file I/O
    (find_series_for_file() + a chapter count per member) would multiply
    across every row, so this intentionally stays a index lookup + one
    already-cached series JSON read, nothing per-member.

    views_by_id: optional {file_id: views} map the caller already has in
    memory (e.g. built once from the full library index per response, not
    per row) -- when given, also returns "totalViews", the sum of every
    member's own view count (2026-08-27 ask: a series card should show the
    series' aggregate readership, not just the representative member's own
    number, which understates a popular multi-part work). Omitted (key not
    present at all, not just falsy) when views_by_id isn't passed, so
    existing callers checking exact dict equality are unaffected -- this
    never triggers per-member file I/O either way, only in-memory lookups
    against the map the caller supplies.

    Every source is also filtered through core.file_state.filter_browsable_
    sources() before counting -- a source can go stale when it's later
    physically absorbed into another member's own merge (found 2026-08-27:
    consolidated.flag moved it to dirty/, but never removed it from this
    registry entry's own sources list). Without this, the "외 N편" badge
    over-counted -- a real 12-source entry where 11 of 12 were already
    merged into the 12th's own canonical showed "외 11편" implying 11
    separate browsable files that don't actually exist as such. When
    views_by_id is also given, its keys additionally gate liveness (a
    registered file_id no longer present in the current library index is
    excluded even if file_state has no record for it yet -- e.g. an older
    merge that predates file_state and was never backfilled).
    """
    from core.file_state import filter_browsable_sources

    series_id = _series_file_index(copy_result=False).get(file_id)
    series = _load_series_shared(series_id) if series_id else None   # read-only: no deepcopy per row
    if not series:
        return None
    sources = series.get("sources") or []
    is_live = (lambda fid: fid in views_by_id) if views_by_id is not None else None
    sources = filter_browsable_sources(sources, is_live=is_live)
    count = len(sources)
    if count < MIN_SERIES_SOURCES:
        return None
    result = {"id": series.get("id"), "count": count}
    if views_by_id is not None:
        result["totalViews"] = sum(
            int(views_by_id.get(s.get("file_id"), 0) or 0) for s in sources
        )
    return result


def series_positions(
    series_id: str,
    views_by_id: dict[str, int] | None = None,
    titles_by_id: dict[str, str] | None = None,
    dates_by_id: dict[str, str] | None = None,
    subtitles_by_id: dict[str, str] | None = None,
) -> dict[str, int]:
    """{file_id: 0-based position} for every LIVE member of one series -- one filter and ONE sort for the whole
    series. {} when the series is
    unknown or has fewer than MIN_SERIES_SOURCES live members."""
    from core.file_state import filter_browsable_sources

    series = _load_series_shared(series_id)               # read-only: no deepcopy
    if not series:
        return {}
    is_live = (lambda fid: fid in views_by_id) if views_by_id is not None else None
    sources = filter_browsable_sources(series.get("sources") or [], is_live=is_live)
    if len(sources) < MIN_SERIES_SOURCES:
        return {}
    # A manually reordered series keeps the order a human chose.
    if titles_by_id is not None and not series.get("manual_order"):
        from core.series_order import order_series_members

        sources = order_series_members([
            {
                "file_id": s.get("file_id"),
                "title": titles_by_id.get(s.get("file_id"), ""),
                "subtitle": (subtitles_by_id or {}).get(str(s.get("file_id")), ""),   # same inputs as the detail view, so both agree
                # the day the ORIGINAL post was uploaded: the registry's own, else the library row's (the order's last rule)
                "published_at": s.get("published_at") or (dates_by_id or {}).get(s.get("file_id"), ""),
            }
            for s in sources
        ], series.get("order_mode"))
    positions: dict[str, int] = {}
    for position, src in enumerate(sources):
        positions.setdefault(str(src.get("file_id")), position)   # a duplicated id keeps its first position
    return positions


_all_series_cache: dict | None = None
_all_series_generation: int = 0  # bumped by _save_series; cache is valid when generations match
_all_series_cached_generation: int = -1
_all_series_cached_signature: tuple | None = None   # SERIES_DIR's stat: another process's write changes it


def all_series() -> dict:
    """Return {series_id: entry} for all series. Cached in memory until a write here (generation) or by any other
    process (series directory stat: every save replaces a file in it, so sync-watch sees app.py's edits)."""
    global _all_series_cache, _all_series_cached_generation, _all_series_cached_signature
    signature = _series_dir_signature()
    if (_all_series_cache is not None and _all_series_cached_generation == _all_series_generation
            and _all_series_cached_signature == signature):
        return _all_series_cache

    result: dict[str, dict] = {}
    if SERIES_DIR.exists():
        for path in sorted(SERIES_DIR.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            sid = data.get("id")
            if sid:
                result[sid] = data

    _all_series_cache = result
    _all_series_cached_generation = _all_series_generation
    _all_series_cached_signature = signature
    return result


def invalidate_series_cache() -> None:
    global _all_series_generation
    _all_series_generation += 1


def series_generation() -> int:
    """Monotonic write counter for the whole registry — bumped by every
    mutation path (_save_series, delete_series, reset_registry,
    remove_entry_from_all). Lets code outside this module cache against
    'has the registry changed since I last looked?' without stat-walking
    SERIES_DIR (used by api/series.py's merge-suggestions cache)."""
    return _all_series_generation
