"""Start / stop / find the long-running BookChive processes (app.py, sync-watch, watch).

Backs server/launcher.py (the XAMPP-style control panel). A service is recognised by
its command line, not by a handle this module kept, so a process started by the
launcher, by the "BookChive sync-watch" Scheduled Task or by hand in a terminal is
all the same service: the panel shows it as running and Stop kills it.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

import psutil

from core.settings import BASE_DIR, LOG_DIR

_SERVER_DIR = BASE_DIR / 'server'

# Flags that make a `manage.py` command a one-shot/diagnostic run, not the daemon.
_ONE_SHOT_FLAGS = frozenset({'--once', '--status', '--help', '-h'})


@dataclass(frozen=True)
class Service:
    key: str
    label: str
    args: tuple[str, ...]                      # argv after the python executable
    matches: Callable[[Sequence[str]], bool]   # does this process argv belong to the service?
    log_name: str
    cwd: Path = BASE_DIR

    @property
    def log_path(self) -> Path:
        return LOG_DIR / self.log_name


def _basename(arg: str) -> str:
    return arg.replace('\\', '/').rsplit('/', 1)[-1].lower()


def _is_python(argv: Sequence[str]) -> bool:
    return bool(argv) and _basename(argv[0]).startswith('python')


def matches_script(script: str) -> Callable[[Sequence[str]], bool]:
    """`python <...>/script` run as a daemon (basename compared, so tests/test_app.py never matches app.py)."""
    def check(argv: Sequence[str]) -> bool:
        return _is_python(argv) and any(_basename(a) == script for a in argv[1:])
    return check


def matches_manage(command: str) -> Callable[[Sequence[str]], bool]:
    """`python <...>/manage.py <command>` without a one-shot flag (so `sync-watch --status` is not the daemon)."""
    def check(argv: Sequence[str]) -> bool:
        if not _is_python(argv):
            return False
        for i, arg in enumerate(argv[1:], start=1):
            if _basename(arg) == 'manage.py':
                rest = argv[i + 1:]
                return bool(rest) and rest[0] == command and not (_ONE_SHOT_FLAGS & set(rest))
        return False
    return check


SERVICES: tuple[Service, ...] = (
    Service('app', 'Web server', (str(_SERVER_DIR / 'app.py'),), matches_script('app.py'), 'launcher_app.log'),
    Service('sync-watch', 'Phone sync', (str(_SERVER_DIR / 'manage.py'), 'sync-watch'),
            matches_manage('sync-watch'), 'sync_watch.log'),
)


def _iter_procs() -> Iterable[tuple[int, list[str]]]:
    for p in psutil.process_iter(['pid', 'cmdline']):
        try:
            cmdline = p.info['cmdline']
        except psutil.Error:
            continue
        if cmdline:
            yield p.info['pid'], cmdline


def find_pids(service: Service, procs: Iterable[tuple[int, list[str]]] | None = None) -> list[int]:
    """PIDs of running processes that belong to `service` (never this process)."""
    me = os.getpid()
    return [pid for pid, argv in (procs if procs is not None else _iter_procs())
            if pid != me and service.matches(argv)]


def is_running(service: Service) -> bool:
    return bool(find_pids(service))


def _python_exe() -> str:
    """python.exe even when the panel itself runs under pythonw (children need a stdout to redirect)."""
    exe = Path(sys.executable)
    if exe.name.lower() == 'pythonw.exe' and exe.with_name('python.exe').exists():
        return str(exe.with_name('python.exe'))
    return str(exe)


def start(service: Service) -> int | None:
    """Launch the service detached (it outlives the panel, like XAMPP). Returns the PID, or None if one already runs."""
    if is_running(service):
        return None
    service.log_path.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}   # Korean prints must not crash on a cp949 redirect
    flags = 0
    if os.name == 'nt':
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    with open(service.log_path, 'ab') as log:
        proc = subprocess.Popen([_python_exe(), *service.args], cwd=service.cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
    return proc.pid


def stop(service: Service, timeout: float = 5.0) -> list[int]:
    """Kill every process of the service together with its children (app.py's tunnel, ...). Returns the PIDs stopped."""
    stopped: list[int] = []
    victims: list[psutil.Process] = []
    for pid in find_pids(service):
        try:
            root = psutil.Process(pid)
            victims += root.children(recursive=True) + [root]
            stopped.append(pid)
        except psutil.NoSuchProcess:
            continue
    for p in victims:
        try:
            p.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(victims, timeout=timeout)
    for p in alive:
        try:
            p.kill()
        except psutil.NoSuchProcess:
            pass
    return stopped


def restart(service: Service) -> int | None:
    stop(service)
    return start(service)


DEPLOY_LOG_NAME = 'launcher_deploy.log'


def start_deploy(worker_only: bool = False) -> subprocess.Popen[bytes]:
    """`npm run deploy` (build + wrangler deploy) from the repo root, output appended to the deploy log.
    worker_only=True runs `npm run deploy:worker` instead: no site build first (wrangler still uploads web/ as it is).
    A one-shot, so the caller keeps the handle and polls it instead of matching a command line."""
    npm = shutil.which('npm.cmd') or shutil.which('npm')
    if not npm:
        raise FileNotFoundError('npm was not found on PATH')
    log_path = LOG_DIR / DEPLOY_LOG_NAME
    log_path.parent.mkdir(parents=True, exist_ok=True)
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    with open(log_path, 'ab') as log:
        stamp = time.strftime('%Y-%m-%d %H:%M:%S')
        script = 'deploy:worker' if worker_only else 'deploy'
        log.write(f'\n===== {script} {stamp} =====\n'.encode())
        log.flush()
        return subprocess.Popen([npm, 'run', script], cwd=BASE_DIR, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
