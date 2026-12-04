# BookChive: reference

Details moved out of the README. Start with the [README](../README.md).

---

## Repository Layout

| Path | Role |
|---|---|
| `server/` | Python backend: `app.py` (Flask API + UI, port 8764), `manage.py` (operational CLI), `db.py`, `core/`, `api/`, `scripts/`, `cloudflare/` (Worker) |
| `design/` | Frontend source (React + TypeScript + CSS layers) |
| `web/` | Build output served by Flask and the Worker. Never edit by hand |
| `data/` | Runtime state: `raw/`, `library/`, `overrides/`, `var/`, ... (git-ignored; your archive) |
| `tests/` | pytest suite |

Entry points: `server/app.py` (web server), `server/manage.py` (rebuild, index, sync, admin ops), `server/db.py` (SQLAlchemy metadata DB `bookchive.db`).

**Legacy (still usable, not recommended as primary):** `server/organize.py` (batch file ops — use `manage.py` commands instead).

---

## Quick Start

```powershell
# Install dependencies
pip install -r requirements.txt
npm install

# Configuration: copy the template and fill it in (.env is git-ignored)
copy .env.example .env

# Optional: a small sample library (public-domain and CC-licensed texts, a thread, highlights and notes) to look at
python server/scripts/install_samples.py        # see samples/README.md; sources and licenses in samples/SOURCES.md

# Run server
python server/app.py
# http://127.0.0.1:8764  (local; this is all you need)

# Frontend dev server (hot-reload, port 5173)
npm run dev

# Optional, only if you run your own Worker (see the README, "Read on your phone").
# Deploy to Cloudflare (always in this order)
npm.cmd run typecheck          # catch type errors first
npm.cmd run deploy             # build web/ + wrangler deploy
python server/manage.py push-r2          # sync changed books to R2
python server/manage.py push-r2 --force  # force full re-upload

# Rebuild index / search DB after manual file changes
python server/manage.py sync-index
```

### Configuration (`.env`)

See `.env.example`. The ones that matter:

| Variable | Needed for |
|---|---|
| `BOOKCHIVE_ADMIN_TOKEN` | **Required** whenever the server listens on the network (`--lan`, `--tunnel`, or `PORT` set); it refuses to start without it |
| `CF_WORKER_URL`, `CF_SYNC_TOKEN`, `CF_ACCESS_CLIENT_ID`, `CF_ACCESS_CLIENT_SECRET` | Syncing the PC with the Cloudflare Worker (optional) |

### Tests

```powershell
python -m pytest tests -q      # backend
npm run test:unit              # frontend (vitest; no unit tests are tracked right now)
npm run typecheck && npm run lint:size
```

---

## Frontend Development

`design/` is the source; `web/` is what gets served. Flask serves `web/assets/app.js`, so after changing anything under
`design/` you must run:

```bash
npm run build
```

`npm run build` bundles the CSS layers, runs Vite, and bumps the service worker cache name. Commit the `web/` output
separately from the `design/` source change.

### Directory layout

| Path | Role |
|---|---|
| `design/` | TSX/TS source and CSS layer files (edit these) |
| `design/screens/<screen>/` | One folder per screen, with its own CSS (`library/library.css`, `notes/notes.css`, ...) |
| `web/` | Served files (index.html, manifest, service-worker, styles.css). Build output: do not edit |
| `web/assets/` | Vite output (app.js, JS chunks). Build output: do not edit |

### CSS layers

Screen styles go in the screen's own CSS file. Global layers, merged in this order by `npm run build` into `web/styles.css`:

| File | Content |
|---|---|
| `design/css/0-reset.css`, `0-tokens.css` | Reset, fonts, design tokens (CSS variables) |
| `design/css/1-primitives.css` | Shared atoms (btn, pill, tag, icon-btn …) |
| `design/css/1-layout.css` | App shell, navigation, sidebar |
| `design/screens/*/*.css` | Screen-specific styles (library, reader, notes, series, admin, panels, author) |
| `design/css/4-overlays.css` | Sheets, toasts, audio bar |
| `design/css/5-screens.css` | Shared screen styles (detail, add, ...) |
| `design/css/6-platforms.css` | Mobile / desktop / installed-app final overrides |

---

## Cloudflare

Optional. `server/cloudflare/` is a Cloudflare Worker you deploy to your own account and your own domain. It serves `web/` plus
an API on D1 (progress, bookmarks, notes, series snapshots) and R2 (book bodies). Put a Cloudflare Access policy of your
own in front of it (for example, only your e-mail); the `*.workers.dev` URL is disabled
(`workers_dev = false`) because Access would not guard it. Do not remove the Access policy: the Worker's `GET` routes rely
on it. Setup details: [server/cloudflare/README.md](../server/cloudflare/README.md).

Optional legacy: `python server/app.py --tunnel` exposes the local server through a `cloudflared` tunnel. Tunnel traffic is
treated as remote, so it needs `BOOKCHIVE_ADMIN_TOKEN` and a bearer token on every request.

---

## TTS

The reader speaks with the browser's Web Speech API (the device's own TTS engine):

| Engine | Quality | Cost | Offline |
|---|---|---|---|
| Web Speech API | Device TTS | Free | Yes (depends on device) |

Select the voice in the reader settings panel. There is no server-side TTS API
(the Naver/Google `/api/tts` proxy was removed 2026-10-12: no client used it).
The reader's "Screen-off reading mode" was removed 2026-11-20; for screen-off listening use
the phone's own read-aloud feature on the normal reader page.

---

## Save Format (text-archive-v1)

```
---
title: <title>
author: <author>
adult: true | false
fandom: ""
pairing: []
tags: [confirmed, tags]
candidate_tags: [auto, detected]
source: <url>
source_type: manual | general
date: YYYY-MM-DD
---

[Chapter Title]

Body text...

---

[Next Chapter]
...
```

Every post or chapter is its own file; files are never grouped.

---

## PC-only workflow (no app.py)

Run the watcher instead of the web app:

```
python server/manage.py sync-watch            # foreground; Ctrl+C stops
python server/manage.py sync-watch --status   # is it alive? (exit 0 = running)
powershell -ExecutionPolicy Bypass -File server\scripts\install_sync_watch_task.ps1   # start at logon, hidden
```

Every ~20 seconds it (1) runs admin writes queued from your Worker site while the PC was off
(series merge/edit, delete, chapter edit, trash restore -- see `core/ops_whitelist.py`),
through the same Flask handlers, and (2) when `library/index.json` changes, pushes the library
to R2/D1 like `sync-mobile`. A web write that was queued answers HTTP 202 and the UI toasts "Queued".
`python server/manage.py prune-r2 [--apply]` removes R2 bodies of books that no longer exist.
The hidden task logs to `data/logs/sync_watch.log`.

## Sync Architecture

PC is the source of truth. Phone is the reader.

```
PC (raw/ + library/) ──app.py──→ your Cloudflare Worker
                                         │
                              R2 (book body cache) + D1 (progress/bookmarks/series snapshot)
                                         │
                                    Phone (PWA)
                                         │
                              Reading progress / bookmarks written to D1
                                         │
PC ──app.py startup_pull()──→ D1 sync pulled to local SQLite on boot
```

Phone never edits raw `.txt` files directly. With the PC off, the phone still lists series and opens cached books; edits
it makes are queued in D1 and applied when the PC is back.

> Use `python server/manage.py push-r2` to populate R2 for offline reading.

---

## Security

The local server trusts loopback callers as the owner, so it guards against attacks from the browser: exact-host CORS,
`Host` check (DNS rebinding), `Origin` check on writes (CSRF), and proxy / tunnel traffic is never treated as local. SQL is
parameterised; imported text is escaped before display. Full notes and the publishing checklist: [SECURITY.md](../SECURITY.md).

---

## Core Rules

- Requests/API first — browser fallback only when needed
- Never silently fail — save logs for missing/error cases
- Do not fake metadata or tags
- Never physically merge files, and never merge uncertain works
- Keep output human-readable and machine-readable
- Confirmed tags and candidate tags must never be mixed

---

## Series (no merging)

Files are never merged. Works of the same author and the same series are only **suggested** in the Admin Merge tab;
a confirmed suggestion records the group in the series registry while every file stays separate, and the reader walks a
series with previous / next. Side stories (외전, 번외, 후일담, ...) are members ordered after the main chapters.
Different authors or clearly different series titles are never suggested together.

---

## iOS PWA Install

1. Open your Worker's address in **Safari**
2. Tap Share button (↑)
3. Tap "Add to Home Screen"

Chrome on iOS does not support PWA install.
