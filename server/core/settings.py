"""
경로 상수와 설정 관리.

왜 여기에: text_extractor.py 가 Path('./raw') 처럼 CWD 기준 상대경로를 써서
더블클릭이나 다른 디렉토리에서 실행하면 폴더가 엉뚱한 곳에 생기는 버그가 있었다.
모든 경로는 이 파일의 위치(= 프로젝트 루트)를 기준으로 계산한다.
"""

import json
import logging
import threading
from pathlib import Path
from typing import Dict, Any

_settings_cache: dict | None = None
_settings_cache_mtime: float = -1.0
_settings_lock = threading.Lock()

# Single source of truth for "which settings are ints, and what range is
# valid" -- api/files.py:post_settings() derives its POST-body int-coercion
# key set from this same table instead of keeping its own separate list.
# The two used to drift (see DEVLOG [Settings Validation P2]): a setting
# present in only one of the two lists either never got range-checked or
# never got coerced from a JSON string to an int.
INT_SETTING_RANGES: dict[str, tuple[int, int]] = {
    'max_output_chars': (100000, 10000000),
    'chapter_gap_blank_lines': (0, 10),
    'divider_blank_lines': (0, 10),
    'tag_limit': (1, 20),
    'candidate_tag_limit': (1, 20),
    'wait_seconds': (1, 60),
    'link_batch_size': (1, 100),
    'backup_retention_days': (1, 365),
    'chrome_debugging_port': (1024, 65535),
    'postype_request_workers': (1, 16),
    'mobile_reader_port': (1024, 65535),
}


def validate_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    """설정 값들의 유효성을 검증하고 정정한다."""
    validated: Dict[str, Any] = {}

    # 숫자형 설정 검증 -- invalid values are replaced with the
    # DEFAULT_SETTINGS value, matching what the warning log claims happens.
    for key, (min_val, max_val) in INT_SETTING_RANGES.items():
        value = settings.get(key)
        if isinstance(value, (int, float)) and min_val <= value <= max_val:
            validated[key] = int(value)
        else:
            logging.warning(f"설정 {key}={value}가 유효하지 않아 기본값 사용")
            validated[key] = DEFAULT_SETTINGS[key]

    # 실수형 설정 검증
    float_settings = {
        'candidate_tag_score_ratio': (0.1, 5.0),
    }

    for flt_key, (flt_min, flt_max) in float_settings.items():
        value = settings.get(flt_key)
        if isinstance(value, (int, float)) and flt_min <= value <= flt_max:
            validated[flt_key] = float(value)
        else:
            logging.warning(f"설정 {flt_key}={value}가 유효하지 않아 기본값 사용")
            validated[flt_key] = DEFAULT_SETTINGS[flt_key]

    # 불리언 설정 검증
    bool_settings = [
        'use_dedicated_chrome_profile', 'headless',
        'merge_by_postype_series',
        'auto_launch_debug_chrome', 'reject_unknown_metadata',
        'strict_quality_check', 'allow_temporary_profile_fallback',
        'general_webpage_enabled', 'simple_yaml_header', 'backup_enabled'
    ]

    for key in bool_settings:
        value = settings.get(key)
        if isinstance(value, bool):
            validated[key] = value
        else:
            logging.warning(f"설정 {key}={value}가 유효하지 않아 기본값 사용")
            validated[key] = DEFAULT_SETTINGS[key]

    # 문자열 설정 검증 (기본적으로 허용)
    str_settings = ['chrome_user_data_dir', 'chrome_profile_directory']
    for key in str_settings:
        value = settings.get(key)
        if isinstance(value, str):
            validated[key] = value.strip()
        else:
            logging.warning(f"설정 {key}={value}가 유효하지 않아 기본값 사용")
            validated[key] = DEFAULT_SETTINGS[key]

    return validated

# core/settings.py 기준으로 세 단계 위가 프로젝트 루트 (core/ -> server/ -> repo root;
# repo-restructure sub-item 2, core/ moved under server/ 2026-08-16).
BASE_DIR: Path = Path(__file__).resolve().parent.parent.parent

# All runtime state (raw/library/var/etc + loose state files) lives under
# data/ so the repo root stays server-source-only. See devlogs/TODO.md
# "저장소 루트 server/client 재구조화" sub-item 1.
DATA_DIR: Path = BASE_DIR / "data"

RAW_DIR         = DATA_DIR / "raw"
LIBRARY_DIR     = DATA_DIR / "library"
TRASH_DIR       = DATA_DIR / "trash"
DIRTY_DIR       = DATA_DIR / "dirty"
OVERRIDES_DIR   = DATA_DIR / "overrides"
BACKUP_DIR      = DATA_DIR / "backup"
LOG_DIR         = DATA_DIR / "logs"
CHROME_PROFILE_DIR = DATA_DIR / "chrome_profile"
# Korean translations of chapters (core/translation_store.py): derived from raw/, kept so a chapter is paid for once.
TRANSLATIONS_DIR = DATA_DIR / "translations"

# Previously recomputed independently in core/series_registry.py,
# scripts/rebuild_series_index.py, and scripts/verify_library.py — single
# source of truth now, those three import this instead.
SERIES_DIR = DATA_DIR / "series"
# Previously an inline BASE_DIR / "staging" in api/import_files.py.
STAGING_DIR = DATA_DIR / "staging"
# Previously ROOT / 'cache' / 'proxy_images' computed in api/files.py.
PROXY_IMAGE_CACHE_DIR = DATA_DIR / "cache" / "proxy_images"

# Pictures the user sets by hand (series cover, author profile picture) and the owner -> file map.
# Kept apart from series/*.json: a registry reset or merge rewrites those and would drop the link.
CUSTOM_IMAGES_DIR = DATA_DIR / "custom_images"
CUSTOM_IMAGES_FILE = DATA_DIR / "custom_images.json"

# Runtime state files live under var/ to keep the repo root code-only.
VAR_DIR = DATA_DIR / "var"

LINKS_MERGE  = DATA_DIR / "links_merge.txt"
LINKS_SPLIT  = DATA_DIR / "links_split.txt"
LINKS_ALL    = DATA_DIR / "links_all.txt"
LINKS_PLAIN  = VAR_DIR / "links.txt"
RETRY_FILE   = VAR_DIR / "retry.txt"

DONE_INDEX   = RAW_DIR / ".done"
BLOCKED_URLS = RAW_DIR / ".blocked"

SETTINGS_FILE   = VAR_DIR / "settings.json"
TAG_MEMORY_FILE = VAR_DIR / "tag_memory.json"

# Fingerprint manifest of images already uploaded to R2 (key -> "mtime_ns:size"),
# so the startup R2 sync doesn't re-read/re-encode/re-upload every raw and
# library image on every launch -- see cloudflare_sync.py's _push_images_to_r2
# / _push_raw_images_to_r2.
R2_PUSHED_IMAGES_FILE = VAR_DIR / "r2_pushed_images.json"
# {book_id: fingerprint of the library file at its last successful R2 upload}.
# "In R2" alone cannot say whether the stored copy is still current.
R2_PUSHED_BOOKS_FILE = VAR_DIR / "r2_pushed_books.json"
# {"rows": {book_id: hash of the row last accepted by D1}, "ids_hash", "full_at"} -- see cloudflare_sync.push_books
D1_PUSHED_ROWS_FILE = VAR_DIR / "d1_pushed_rows.json"
# sync-watch: single-instance lock + last-run status (readable by humans/UI).
# What the PC has already taken from D1: {annotations_since, state_hash} -- cloudflare_sync.pull_phone_changes
D1_PULL_STATE_FILE = VAR_DIR / "d1_pull_state.json"
SYNC_WATCH_LOCK_FILE = VAR_DIR / "sync_watch.lock"
SYNC_WATCH_STATUS_FILE = VAR_DIR / "sync_watch_status.json"

# Last push_all_books_to_r2() attempt's summary (timestamp, pushed/skipped/
# error counts, reason) -- push_all_books_to_r2() runs from a background
# thread at startup with its result otherwise only ever printed to stdout,
# so a silent failure (expired token, R2 quota, a breaking Worker deploy)
# had no visible symptom until a reader hit a missing/stale book. See
# devlogs/TODO.md's R2/D1 sync-health-visibility TODO.
R2_SYNC_STATUS_FILE = VAR_DIR / "r2_sync_status.json"

# Last `manage.py recrawl-view-counts --apply` completion summary (timestamp,
# checked/candidates/updated/failed counts). Postype view counts drift as
# posts keep getting reads, and view count is a primary library sort key, so
# the Admin Ops tab surfaces "last refreshed N days ago" from this file next
# to the recrawl button. Written only on an --apply run, never on --scan /
# dry-run -- a read-only scan does not reset the freshness clock. See
# devlogs/TODO.md "Postype view counts" follow-up.
VIEW_COUNT_CRAWL_STATUS_FILE = VAR_DIR / "view_count_crawl_status.json"

# Unified per-file lifecycle state (canonical/merged/needs_reconciliation/
# deleted) -- replaces the old library/<id>/consolidated.flag boolean +
# core.identity's absorbed_books SQL table split. See core/file_state.py
# and devlogs/TODO.md "Unified file-state model" (2026-08-28).
FILE_STATE_PATH = VAR_DIR / "file_state.json"

# Append-only log of postype_api_metadata() fetch failures ({id, url, error,
# ts} per line) -- lets a batch of failures (e.g. the view-count recrawl's
# dead-post triage) be told apart as repeat-offender vs one-off network blip
# after the fact, instead of only ever appearing in console output during
# the run. See core/postype_http.py::postype_api_metadata() and
# devlogs/TODO.md [Follow-up, P3, observability].
POSTYPE_META_FAILURES_FILE = VAR_DIR / "postype_meta_failures.jsonl"

# Loose state files that used to be scattered across cloudflare_sync.py,
# api/library_cache.py, api/collections.py, mobile_reader.py,
# core/fandom_registry.py, and organize_helpers/structure.py as
# independently-computed duplicates of the same path (see devlogs/TODO.md
# repo-restructure sub-item 1 -- flagged as a known duplicate mess in
# devlogs/DEVLOG-2026-06.md too). Centralized here; those modules now import
# these instead of recomputing their own.
WEB_READER_STATE_FILE = DATA_DIR / "web_reader_state.json"
MERGE_GROUPS_FILE     = DATA_DIR / "merge_groups.json"

# NOT under DATA_DIR, unlike the three above -- fandom_registry.json is
# committed, curated reference data (git history goes back to the first
# commit, with real content edits like "Session 46: ...update pairings"),
# not personal runtime state. Moving it under data/ (gitignored as a whole)
# would have silently dropped it from version control. Stays at repo root.
FANDOM_REGISTRY_FILE  = BASE_DIR / "fandom_registry.json"


def _migrate_var_files() -> None:
    """Move legacy root-level runtime files into var/ on first import after upgrade."""
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    small_files = [
        "links.txt", "retry.txt", "settings.json", "tag_memory.json",
    ]
    for name in small_files:
        old, new = BASE_DIR / name, VAR_DIR / name
        if old.exists() and not new.exists():
            old.rename(new)
    # DB files may be held open by a running server; fail silently and migrate on next restart.
    for name in ["bookchive.db", "library.db", "library.db.write.lock"]:
        old, new = BASE_DIR / name, VAR_DIR / name
        if old.exists() and not new.exists():
            try:
                old.rename(new)
            except OSError:
                pass


def _migrate_to_data_dir() -> None:
    """Move root-level runtime directories/files into data/ on first import
    after upgrade -- same pattern as _migrate_var_files(), one level up.
    Must run before _migrate_var_files() so an existing BASE_DIR/var (with
    whatever _migrate_var_files() already moved into it previously) relocates
    as a whole into DATA_DIR/var in one step.
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    dir_names = [
        "raw", "library", "dirty", "trash", "series", "overrides", "var",
        "staging", "cache", "chrome_profile",
        "logs", "backup", "sync",
    ]
    for name in dir_names:
        old, new = BASE_DIR / name, DATA_DIR / name
        if old.exists() and not new.exists():
            old.rename(new)
    # fandom_registry.json intentionally excluded -- see FANDOM_REGISTRY_FILE
    # above, it stays at BASE_DIR (committed reference data, not runtime state).
    file_names = [
        "merge_groups.json",
        "series_registry.json", "reader_state.json", "web_reader_state.json",
        "links_merge.txt", "links_split.txt", "links_all.txt",
    ]
    for name in file_names:
        old, new = BASE_DIR / name, DATA_DIR / name
        if old.exists() and not new.exists():
            old.rename(new)


_migrate_to_data_dir()
_migrate_var_files()

DEFAULT_SETTINGS: dict = {
    "chrome_user_data_dir": "",
    "chrome_profile_directory": "Default",
    "chrome_debugger_address": "",
    "use_dedicated_chrome_profile": True,
    "dedicated_chrome_profile_dir": str(CHROME_PROFILE_DIR),
    "headless": False,
    "wait_seconds": 4,
    "merge_by_postype_series": True,
    "max_output_chars": 1200000,
    "chapter_gap_blank_lines": 2,
    "divider_blank_lines": 1,
    "tag_limit": 8,
    "candidate_tag_limit": 5,
    "candidate_tag_score_ratio": 1.5,
    "simple_yaml_header": False,  # YAML 헤더 간소화 옵션
    "link_batch_size": 20,
    "save_each_link_batch": True,
    "skip_existing_links": True,
    "link_recovery_domains": ["postype.com", "joara.com", "dcinside.com"],
    "link_recovery_min_score": 0.72,
    "link_recovery_strong_score": 0.86,
    "link_recovery_max_candidates": 20,
    "auto_launch_debug_chrome": True,
    "chrome_debugging_port": 9222,
    "postype_request_workers": 8,
    "reject_unknown_metadata": True,
    "strict_quality_check": True,
    "backup_enabled": True,  # keep a copy in data/backup/ before a re-crawl or a rewrite overwrites a file
    "backup_retention_days": 30,
    "translation_language": "ko",   # the reader's language: X's own translation into it is saved with a thread; "" = off
    "allow_temporary_profile_fallback": False,
    "general_webpage_enabled": True,
    "browser_fallback_mode": "auto",
    "mobile_reader_port": 8765,
    "lang": "en",
}


def backups_enabled() -> bool:
    """The "keep a backup before overwriting" choice (Management > Crawl > Options). True unless the user turned it off."""
    return bool(load_settings().get("backup_enabled", True))


TRANSLATION_LANGUAGES = ("ko", "en", "ja", "zh")


def reader_language() -> str:
    """The language the user reads translations in (Management > Crawl > Options); "" when switched off."""
    value = load_settings().get("translation_language", "ko")
    return value if value in ("", *TRANSLATION_LANGUAGES) else "ko"


def load_settings() -> dict:
    global _settings_cache, _settings_cache_mtime
    mtime = SETTINGS_FILE.stat().st_mtime if SETTINGS_FILE.exists() else 0.0
    with _settings_lock:
        if _settings_cache is not None and mtime == _settings_cache_mtime:
            return dict(_settings_cache)
    if not SETTINGS_FILE.exists():
        SETTINGS_FILE.write_text(
            json.dumps(DEFAULT_SETTINGS, ensure_ascii=False, indent=4), encoding="utf-8"
        )
        result = DEFAULT_SETTINGS.copy()
        with _settings_lock:
            _settings_cache = result
            _settings_cache_mtime = mtime
        return dict(result)
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except Exception:
        logging.warning("settings.json 읽기 실패 — 기본값 사용")
        data = {}
    merged = DEFAULT_SETTINGS.copy()
    merged.update(data)
    validated = validate_settings(merged)
    merged.update(validated)
    with _settings_lock:
        _settings_cache = merged
        _settings_cache_mtime = mtime
    return dict(merged)


def save_settings(settings: dict) -> dict:
    """원자적 쓰기: .tmp → rename 방식으로 저장 도중 손상을 막는다."""
    global _settings_cache, _settings_cache_mtime
    merged = DEFAULT_SETTINGS.copy()
    merged.update(settings)
    tmp = SETTINGS_FILE.with_suffix(SETTINGS_FILE.suffix + ".tmp")
    tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=4), encoding="utf-8")
    tmp.replace(SETTINGS_FILE)
    with _settings_lock:
        _settings_cache = None
        _settings_cache_mtime = -1.0
    return merged


def ensure_dirs() -> None:
    """앱 시작 시 한 번만 호출한다. import 시점 부작용을 막기 위해 함수로 분리."""
    for d in (RAW_DIR, LIBRARY_DIR, TRASH_DIR, DIRTY_DIR, OVERRIDES_DIR, BACKUP_DIR, LOG_DIR):
        d.mkdir(exist_ok=True)
