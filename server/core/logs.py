"""
로그 기록 유틸리티.

text_extractor.py가 추출, 저장, GUI, 로그를 모두 들고 커지기 시작해서
실패/누락/경고 로그처럼 독립적인 파일 기록 책임을 여기로 분리한다.
"""

import re
import time
from pathlib import Path

from core.settings import LOG_DIR
from core.utils import read_text_safely

_MAX_LOG_BYTES = 512 * 1024   # 512 KB
_KEEP_LINES    = 2000          # 초과 시 마지막 N 줄만 유지


def _rotate_if_needed(path: Path) -> None:
    """로그가 _MAX_LOG_BYTES를 넘으면 마지막 _KEEP_LINES 줄만 남긴다."""
    try:
        if path.exists() and path.stat().st_size > _MAX_LOG_BYTES:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            path.write_text("\n".join(lines[-_KEEP_LINES:]) + "\n", encoding="utf-8")
    except Exception:
        pass


def log_sync_failure(entity_id: str, what: str, exc: Exception) -> None:
    """Log a follow-up index/registry/cache sync failure that must not fail
    the primary operation it follows (the primary write already succeeded
    on disk). Swallowing this silently leaves stale index/search/registry
    state with zero trace of why -- see DEVLOG workflow audit finding #6.
    Single source so api/trash.py, core/chapter_delete.py, and api/books.py
    don't each grow their own copy of this same three-line pattern."""
    try:
        write_log([f"{entity_id}: {what} failed: {exc}"], log_name="purge_failures.log")
    except Exception:
        pass


def write_log(lines, log_name="failed.log"):
    if not lines:
        return
    path = LOG_DIR / log_name
    _rotate_if_needed(path)
    with path.open("a", encoding="utf-8") as f:
        f.write("\n".join(str(line) for line in lines))
        f.write("\n")


def failed_urls_from_log(log_name="failed.log"):
    path = LOG_DIR / log_name
    if not path.exists():
        return []

    text = read_text_safely(path) or ""
    urls = []
    seen = set()
    for url in re.findall(r"https?://[^\s]+", text):
        url = re.sub(r"[\s)\],.;]+$", "", url)
        if url in seen:
            continue
        seen.add(url)
        urls.append(url)
    return urls


def write_missing_log(outpath, warnings):
    if not warnings:
        return

    log_path = LOG_DIR / "missing.log"
    _rotate_if_needed(log_path)
    with log_path.open("a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {outpath}\n")
        for warning in warnings:
            f.write(f"- {warning}\n")
        f.write("\n")


def warning_keyword_for_lookup(warning, noise_keywords=None):
    warning = str(warning or "").strip()
    if not warning:
        return ""
    m = re.search(r"\[([^\]]+)\]", warning)
    if m:
        return m.group(1).strip()
    if "메타/안내 문구 잔류:" in warning:
        return warning.split(":", 1)[1].strip()
    if noise_keywords and warning in noise_keywords:
        return warning
    return warning


def line_info_for_warning(text, warning, noise_keywords=None):
    keyword = warning_keyword_for_lookup(warning, noise_keywords=noise_keywords)
    lines = str(text or "").splitlines()
    if keyword:
        for idx, line in enumerate(lines, 1):
            if keyword in line:
                return idx, line.strip()

    warning_text = str(warning or "").strip()
    if warning_text:
        for idx, line in enumerate(lines, 1):
            if warning_text in line:
                return idx, line.strip()
    return 1, ""


def write_warning_coordinate_log(outpath, text, warnings, noise_keywords=None):
    warnings = [str(w).strip() for w in warnings or [] if str(w).strip()]
    if not warnings:
        return

    path = Path(outpath).resolve()
    log_path = LOG_DIR / "warnings.log"
    _rotate_if_needed(log_path)
    with log_path.open("a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {path}\n")
        for warning in warnings:
            line_no, preview = line_info_for_warning(
                text,
                warning,
                noise_keywords=noise_keywords,
            )
            label = warning if warning.startswith("[") else f"[{warning}]"
            f.write(f"- 경고: {label} {path}:{line_no}\n")
            if preview:
                f.write(f"  미리보기: {preview[:180]}\n")
        f.write("\n")
