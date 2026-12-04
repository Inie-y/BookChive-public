"""BookChive control panel (XAMPP style): start / stop / restart the PC-side processes, live logs, and deploy.

Run:  pythonw server/launcher.py   (no console window; make a desktop shortcut to this)
Closing the panel does NOT stop the services -- they run detached, like XAMPP's.
The window and every column have a fixed size, so a state change never resizes anything.
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

SERVER_ROOT = os.path.dirname(os.path.abspath(__file__))
if SERVER_ROOT not in sys.path:
    sys.path.insert(0, SERVER_ROOT)

from core import panel_theme as theme  # noqa: E402
from core import service_control as sc  # noqa: E402
from core.log_tail import LogTail  # noqa: E402
from core.panel_fonts import load_panel_fonts  # noqa: E402
from core.settings import LOG_DIR, SYNC_WATCH_STATUS_FILE  # noqa: E402

POLL_SECONDS = 2
LOG_REFRESH_MS = 600
MAX_LOG_LINES = 1500
APP_PORT = os.environ.get('PORT', '8764')
APP_URL = f'http://127.0.0.1:{APP_PORT}'

LOG_LINES = 7
COL_NAME, COL_PID, COL_PORT, BTN = 11, 7, 5, 6        # character widths: fixed, so nothing resizes
UI_FONTS = ('Geist', 'Pretendard', 'Malgun Gothic', 'Segoe UI')        # first one available wins
MONO_FONTS = ('Geist Mono', 'Consolas', 'Cascadia Mono', 'Courier New')
SOURCES = {'app': sc.SERVICES[0].log_path, 'sync-watch': sc.SERVICES[1].log_path, 'deploy': LOG_DIR / sc.DEPLOY_LOG_NAME}
PORTS = {'app': APP_PORT}


def pick_font(candidates: tuple[str, ...], size: int) -> tuple[str, int]:
    from tkinter import font as tkfont
    installed = set(tkfont.families())
    return next(((name, size) for name in candidates if name in installed), (candidates[-1], size))


def health_state(service: sc.Service) -> str:
    """'running' | 'failing' (sync-watch alive but its last sync failed) -- only meaningful while the process is up."""
    if service.key != 'sync-watch':
        return 'running'
    from core.sync_watch import watcher_health
    return 'failing' if watcher_health(SYNC_WATCH_STATUS_FILE)['state'] == 'failing' else 'running'


class ServiceRow:
    def __init__(self, parent: tk.Widget, row: int, service: sc.Service, panel: 'Panel') -> None:
        self.service, self.panel = service, panel
        self.running = False
        name = ttk.Frame(parent)
        name.grid(row=row, column=0, padx=(8, 4), sticky='w')
        self.dot = tk.Label(name, text='●', font=(panel.ui[0], panel.ui[1] - 1), bg=theme.SURFACE, fg=theme.DOT_STOPPED)
        self.dot.pack(side='left', padx=(0, 4))
        ttk.Label(name, text=service.label, width=COL_NAME, style='Name.TLabel').pack(side='left')
        self.pids = ttk.Label(parent, text='', width=COL_PID, anchor='center', style='Value.TLabel')
        self.pids.grid(row=row, column=1)
        ttk.Label(parent, text=PORTS.get(service.key, ''), width=COL_PORT, anchor='center', style='Value.TLabel').grid(row=row, column=2)
        buttons = ttk.Frame(parent)
        buttons.grid(row=row, column=3, padx=(4, 6), pady=3)
        self.toggle_btn = ttk.Button(buttons, text='Start', width=BTN, command=lambda: panel.run_async(self.toggle, f'{service.key}'))
        self.restart_btn = ttk.Button(buttons, text='Restart', width=BTN, command=lambda: panel.run_async(self.restart, service.key))
        self.open_btn = ttk.Button(buttons, text='Open', width=BTN, command=lambda: webbrowser.open(APP_URL))
        self.logs_btn = ttk.Button(buttons, text='Logs', width=BTN, command=lambda: panel.open_log(service.log_path))
        for col, btn in enumerate((self.toggle_btn, self.restart_btn, self.open_btn, self.logs_btn)):
            btn.grid(row=0, column=col, padx=2)
        if service.key != 'app':
            self.open_btn.state(['disabled'])

    def toggle(self) -> None:
        if self.running:
            self.panel.post(self.service.key, 'Attempting to stop...')
            stopped = sc.stop(self.service)
            self.panel.post(self.service.key, f'Stopped (PID {", ".join(map(str, stopped))})' if stopped else 'Nothing was running')
        else:
            self.panel.post(self.service.key, 'Attempting to start...')
            pid = sc.start(self.service)
            self.panel.post(self.service.key, f'Started (PID {pid})' if pid else 'Already running')

    def restart(self) -> None:
        self.panel.post(self.service.key, 'Attempting to restart...')
        pid = sc.restart(self.service)
        self.panel.post(self.service.key, f'Restarted (PID {pid})' if pid else 'Restart: another instance is still running')

    def render(self, running: bool, pids: list[int], state: str) -> None:
        self.running = running
        up = theme.DOT_FAILING if state == 'failing' else theme.DOT_RUNNING
        self.dot.config(fg=up if running else theme.DOT_STOPPED)
        self.pids.config(text=', '.join(map(str, pids[:2])) + ('…' if len(pids) > 2 else ''))
        self.toggle_btn.config(text='Stop' if running else 'Start')
        self.restart_btn.state(['!disabled'] if running else ['disabled'])


class Panel:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title('BookChive Control Panel')
        root.resizable(False, False)
        self.ui = pick_font(UI_FONTS, 9)
        self.mono = pick_font(MONO_FONTS, 8)
        theme.apply_theme(root, self.ui)

        card = ttk.Frame(root, style='Card.TFrame', padding=2)
        card.pack(fill='x', padx=8, pady=(8, 6))
        modules = ttk.Frame(card)
        modules.pack(fill='x', padx=2, pady=1)
        for col, (text, width) in enumerate((('Module', COL_NAME), ('PID(s)', COL_PID), ('Port(s)', COL_PORT), ('Actions', 0))):
            ttk.Label(modules, text=text, style='Muted.TLabel', width=width, anchor='center' if col else 'w').grid(
                row=0, column=col, padx={0: (8, 0), 3: (6, 0)}.get(col, 0), pady=1, sticky='w' if col in (0, 3) else '')
        self.rows = []
        for i, service in enumerate(sc.SERVICES):      # a hairline above each row
            ttk.Frame(modules, style='Line.TFrame', height=1).grid(row=2 * i + 1, column=0, columnspan=4, sticky='ew')
            self.rows.append(ServiceRow(modules, 2 * i + 2, service, self))

        strip = ttk.Frame(root, style='Window.TFrame')
        strip.pack(fill='x', padx=8)

        def bar_button(text: str, width: int, command, style: str = 'Bar.TButton') -> ttk.Button:
            return ttk.Button(strip, text=text, width=width, command=command, style=style)

        bar_button('Start all', BTN + 1, lambda: self.run_async(self.start_all, 'panel'), 'Primary.TButton').pack(side='left', padx=(0, 4))
        bar_button('Stop all', BTN + 1, lambda: self.run_async(self.stop_all, 'panel')).pack(side='left', padx=(0, 4))
        self.deploy_btn = bar_button('Deploy site', BTN + 3, self.deploy)
        self.deploy_worker_btn = bar_button('Deploy worker', BTN + 5, lambda: self.deploy(worker_only=True))
        self.deploy_btn.pack(side='left', padx=(0, 4))
        self.deploy_worker_btn.pack(side='left')
        bar_button('Quit', BTN, root.destroy).pack(side='right')

        log_card = ttk.Frame(root, style='Card.TFrame', padding=4)
        log_card.pack(fill='x', padx=8, pady=(6, 8))
        self.log = tk.Text(log_card, height=LOG_LINES, width=10, font=self.mono, state='disabled', wrap='char', borderwidth=0,
                           highlightthickness=0, padx=4, pady=2, bg=theme.SURFACE, fg=theme.TEXT)
        scroll = ttk.Scrollbar(log_card, orient='vertical', command=self.log.yview, style='Log.Vertical.TScrollbar')
        self.log.config(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.log.pack(side='left', fill='x', expand=True)
        self.log.tag_configure('time', foreground=theme.TEXT_3)
        for tag, color in theme.TAG_COLORS.items():
            self.log.tag_configure(tag, foreground=color, font=(self.mono[0], self.mono[1], 'bold'))

        # Fixed size from the content itself: every column has a fixed width, so the requested width never changes again.
        root.update_idletasks()
        root.geometry(f'{root.winfo_reqwidth()}x{root.winfo_reqheight()}')

        self.events: queue.Queue[tuple[str, str]] = queue.Queue()
        # tail_bytes=0: only lines written from now on (old lines would carry today's clock time and look current)
        self.tails = {source: LogTail(path, tail_bytes=0) for source, path in SOURCES.items()}
        self.deploy_proc: subprocess.Popen[bytes] | None = None
        self.snapshot: dict[str, tuple[bool, list[int], str]] = {}
        self.last_running: dict[str, bool] = {}
        self.lock = threading.Lock()
        self.post('panel', 'Control Panel Ready')
        threading.Thread(target=self.poll_loop, daemon=True).start()
        self.refresh()
        self.refresh_logs()

    # -- log pane ----------------------------------------------------------
    def post(self, source: str, message: str) -> None:
        """Thread-safe: queue a panel event; the Tk loop writes it into the log pane."""
        self.events.put((source, message))

    def write(self, source: str, message: str) -> None:
        at_end = self.log.yview()[1] >= 0.999
        self.log.config(state='normal')
        self.log.insert('end', time.strftime('%H:%M:%S') + '  ', 'time')
        self.log.insert('end', f'[{source}]', source if source in theme.TAG_COLORS else 'panel')
        self.log.insert('end', f'  {message}\n')
        extra = int(self.log.index('end-1c').split('.')[0]) - MAX_LOG_LINES
        if extra > 0:
            self.log.delete('1.0', f'{extra + 1}.0')
        self.log.config(state='disabled')
        if at_end:
            self.log.see('end')

    def refresh_logs(self) -> None:
        while True:
            try:
                self.write(*self.events.get_nowait())
            except queue.Empty:
                break
        for source, tail in self.tails.items():
            for line in tail.read_new():
                self.write(source, line)
        self.root.after(LOG_REFRESH_MS, self.refresh_logs)

    # -- background work ---------------------------------------------------
    def run_async(self, fn, source: str) -> None:
        def job() -> None:
            try:
                fn()
            except Exception as exc:        # shown to the user, never swallowed
                self.post('error', f'{source}: {exc}')
        threading.Thread(target=job, daemon=True).start()

    def start_all(self) -> None:
        for row in self.rows:
            if not row.running:
                row.toggle()

    def stop_all(self) -> None:
        for row in self.rows:
            if row.running:
                row.toggle()

    def poll_loop(self) -> None:
        while True:
            snap: dict[str, tuple[bool, list[int], str]] = {}
            for s in sc.SERVICES:
                pids = sc.find_pids(s)
                snap[s.key] = (bool(pids), pids, health_state(s) if pids else 'stopped')
            with self.lock:
                self.snapshot = snap
            time.sleep(POLL_SECONDS)

    # -- UI ----------------------------------------------------------------
    def refresh(self) -> None:
        with self.lock:
            snap = dict(self.snapshot)
        for row in self.rows:
            running, pids, state = snap.get(row.service.key, (False, [], 'stopped'))
            row.render(running, pids, state)
            known = self.last_running.get(row.service.key)
            if known is not None and known != running:
                self.post(row.service.key, f'Status change detected: {"running" if running else "stopped"}')
            if row.service.key in snap:
                self.last_running[row.service.key] = running
        self.refresh_deploy()
        self.root.after(500, self.refresh)

    def refresh_deploy(self) -> None:
        if self.deploy_proc is None:
            return
        code = self.deploy_proc.poll()
        if code is None:
            return
        self.deploy_proc = None
        for button in (self.deploy_btn, self.deploy_worker_btn):
            button.state(['!disabled'])
        self.post('deploy' if code == 0 else 'error', 'Deploy finished OK' if code == 0 else f'Deploy FAILED (exit {code}); see the lines above')

    def deploy(self, worker_only: bool = False) -> None:
        if worker_only:
            question = ('Deploy the Worker to production (your-domain.example)?\n\nThis runs: npm run deploy:worker\n'
                        'The site is NOT rebuilt first, but wrangler uploads web/ exactly as it is now.')
        else:
            question = 'Deploy to production (your-domain.example)?\n\nThis runs: npm run deploy'
        if not messagebox.askyesno('Deploy', question):
            return
        try:
            self.deploy_proc = sc.start_deploy(worker_only=worker_only)
        except OSError as exc:
            messagebox.showerror('Deploy', str(exc))
            return
        for button in (self.deploy_btn, self.deploy_worker_btn):
            button.state(['disabled'])
        self.post('deploy', f'Deploy started: npm run {"deploy:worker" if worker_only else "deploy"}')

    def open_log(self, path) -> None:
        if not path.exists():
            messagebox.showinfo('Log', f'No log yet: {path}')
            return
        os.startfile(path)  # type: ignore[attr-defined]  # Windows only


def main() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    load_panel_fonts()
    root = tk.Tk()
    Panel(root)
    root.mainloop()


if __name__ == '__main__':
    main()
