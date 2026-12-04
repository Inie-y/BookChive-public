"""Keeps three things from piling up on disk: a dead index build file, the image proxy cache, the crawler's Chrome caches.

All of them are recreated on demand; nothing here touches anything a user made (books, cookies, local storage)."""
from __future__ import annotations

import os
import shutil
import sys
import time
from collections.abc import Callable
from pathlib import Path

STALE_BUILD_AGE_S = 30 * 60               # a build that has not written for this long is dead
PROXY_CACHE_MAX_BYTES = 150 * 1024 * 1024
_TMP_GRACE_S = 5 * 60                      # a .tmp this young is a download in progress
HOUSEKEEPING_EVERY_S = 60 * 60

# Chrome folders that only hold caches / telemetry. Cookies (Default/Network), Local Storage, IndexedDB, Preferences are not here.
_CHROME_CACHE_DIRS = (
    "BrowserMetrics", "optimization_guide_model_store", "component_crx_cache", "GrShaderCache", "ShaderCache", "GraphiteDawnCache",
    "Default/Service Worker", "Default/Code Cache", "Default/Cache", "Default/GPUCache", "Default/DawnGraphiteCache", "Default/DawnWebGPUCache",
)


def _tree_bytes(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def purge_stale_build_files(folder: Path, *, min_age_s: float = STALE_BUILD_AGE_S) -> int:
    """Delete `*.building.*` files in `folder` older than `min_age_s` (an interrupted index rebuild). Returns bytes freed."""
    freed = 0
    for path in Path(folder).glob("*.building.*"):
        try:
            if time.time() - path.stat().st_mtime > min_age_s:
                size = path.stat().st_size
                path.unlink()
                freed += size
        except OSError:
            pass
    return freed


def trim_proxy_image_cache(cache_dir: Path, max_bytes: int = PROXY_CACHE_MAX_BYTES) -> int:
    """Keep the image proxy cache under `max_bytes` by deleting the oldest files first. Returns bytes freed."""
    folder = Path(cache_dir)
    if not folder.is_dir():
        return 0
    files: list[tuple[float, int, Path]] = []
    total = 0
    for path in folder.iterdir():
        try:
            stat = path.stat()
        except OSError:
            continue
        if not path.is_file() or (path.suffix == ".tmp" and time.time() - stat.st_mtime < _TMP_GRACE_S):
            continue
        files.append((stat.st_mtime, stat.st_size, path))
        total += stat.st_size
    freed = 0
    for _mtime, size, path in sorted(files):
        if total - freed <= max_bytes:
            break
        try:
            path.unlink()
            freed += size
        except OSError:
            pass
    return freed


def chrome_profile_in_use(profile: Path) -> bool:
    """True when a Chrome holds the profile: its lock file cannot be renamed on Windows, or the Singleton lock exists elsewhere."""
    lock = Path(profile) / "lockfile"
    if sys.platform == "win32":
        if not lock.exists():
            return False
        try:
            os.rename(lock, lock)
            return False
        except OSError:
            return True
    return (Path(profile) / "SingletonLock").is_symlink() or (Path(profile) / "SingletonLock").exists()


def trim_chrome_profile(profile: Path, *, in_use: Callable[[], bool] | None = None) -> int:
    """Delete the cache folders of the crawler's Chrome profile unless Chrome has it open. Returns bytes freed."""
    root = Path(profile)
    if not root.is_dir() or (in_use() if in_use else chrome_profile_in_use(root)):
        return 0
    freed = 0
    for rel in _CHROME_CACHE_DIRS:
        path = root / rel
        if path.is_dir():
            size = _tree_bytes(path)
            shutil.rmtree(path, ignore_errors=True)
            freed += size if not path.exists() else 0
    return freed


def run_housekeeping(log: Callable[[str], None] = print) -> dict[str, int]:
    """One pass over the three, with the real paths. Never raises: a failed pass is logged and tried again next hour."""
    from core.settings import CHROME_PROFILE_DIR, PROXY_IMAGE_CACHE_DIR, VAR_DIR

    result: dict[str, int] = {}
    for name, job in (("build files", lambda: purge_stale_build_files(VAR_DIR)),
                      ("image proxy cache", lambda: trim_proxy_image_cache(PROXY_IMAGE_CACHE_DIR)),
                      ("chrome caches", lambda: trim_chrome_profile(CHROME_PROFILE_DIR))):
        try:
            result[name] = job()
        except Exception as exc:
            log(f"[housekeeping] {name} failed: {exc}")
    freed = sum(result.values())
    if freed:
        log(f"[housekeeping] freed {freed / 1048576:.0f} MB ({', '.join(f'{k} {v / 1048576:.0f}' for k, v in result.items() if v)})")
    return result
