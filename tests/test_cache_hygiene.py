"""Things that must not pile up on disk again: a stale index build file, the image proxy cache, the crawler's Chrome caches."""
import os
import time


from core import cache_hygiene as hy


def _file(path, size=1, age_s=0.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    when = time.time() - age_s
    os.utime(path, (when, when))
    return path


def test_stale_index_build_files_go_and_a_running_build_stays(tmp_path):
    old = _file(tmp_path / "library.db.building.111", 10, age_s=3 * 3600)
    fresh = _file(tmp_path / "library.db.building.222", 10, age_s=60)        # a build in progress
    other = _file(tmp_path / "library.db", 10, age_s=9 * 3600)               # the real index is never a "building" file
    assert hy.purge_stale_build_files(tmp_path) == 10
    assert not old.exists() and fresh.exists() and other.exists()


def test_proxy_cache_over_the_cap_drops_the_oldest_files_first(tmp_path):
    a = _file(tmp_path / "a.jpg", 40, age_s=300)
    b = _file(tmp_path / "b.jpg", 40, age_s=200)
    c = _file(tmp_path / "c.jpg", 40, age_s=100)
    writing = _file(tmp_path / "d.tmp", 40, age_s=5)                          # being downloaded right now
    freed = hy.trim_proxy_image_cache(tmp_path, max_bytes=60)
    assert freed == 80 and not a.exists() and not b.exists() and c.exists() and writing.exists()
    assert hy.trim_proxy_image_cache(tmp_path, max_bytes=60) == 0             # already under the cap: nothing moves


def test_chrome_profile_trim_removes_caches_and_keeps_logins(tmp_path):
    caches = [tmp_path / "BrowserMetrics", tmp_path / "Default" / "Cache", tmp_path / "Default" / "Service Worker", tmp_path / "Default" / "Code Cache"]
    keep = [tmp_path / "Default" / "Network" / "Cookies", tmp_path / "Default" / "Local Storage" / "leveldb" / "1.log",
            tmp_path / "Default" / "IndexedDB" / "x" / "1", tmp_path / "Default" / "Preferences"]
    for c in caches:
        _file(c / "blob", 100)
    for k in keep:
        _file(k, 5)
    assert hy.trim_chrome_profile(tmp_path, in_use=lambda: False) == 400
    assert not any(c.exists() for c in caches) and all(k.exists() for k in keep)
    assert hy.trim_chrome_profile(tmp_path, in_use=lambda: False) == 0       # again: nothing left, no error


def test_chrome_profile_in_use_is_left_alone(tmp_path):
    cache = _file(tmp_path / "Default" / "Cache" / "blob", 100)
    assert hy.trim_chrome_profile(tmp_path, in_use=lambda: True) == 0 and cache.exists()
