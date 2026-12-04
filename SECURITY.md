# Security

BookChive is a personal, single-user archive. It is meant to run on your own machine (and, optionally, behind your own
Cloudflare Access). Treat it that way.

## Reporting

Open a private security advisory on the repository, or email the maintainer. Please do not file a public issue for a
vulnerability.

## What the app assumes

- **Local server (`server/app.py`)** listens on `127.0.0.1` by default. Anything on the loopback address is trusted as the
  owner. It refuses requests whose `Host` is not `localhost` / `127.0.0.1` (DNS rebinding), refuses cross-site writes
  (`Origin` check), and only sends CORS headers to `localhost` and `127.0.0.1`.
- **Network use** (`--lan`, `--tunnel`, or a `PORT` environment variable) refuses to start without
  `BOOKCHIVE_ADMIN_TOKEN`. Requests that arrive through a proxy or tunnel (`CF-Connecting-IP`, `X-Forwarded-For`, ...) are
  never treated as loopback and need `Authorization: Bearer <token>`.
- **Cloudflare Worker (`server/cloudflare`)** relies on Cloudflare Access in front of the custom domain (`workers_dev` is
  off, or the `*.workers.dev` URL would bypass Access). Machine writes need `SYNC_TOKEN`; browser requests are checked by the
  Access JWT. Do not remove the Access policy: Worker `GET` routes do not authenticate on their own.
- **SQL** is parameterised everywhere; the few dynamic fragments (column lists, `IN (?, ?, ...)` placeholders) are built from
  fixed whitelists or counts, never from request data.
- **Imported text is untrusted.** The UI escapes it before rendering; search previews are escaped on the server.

## Secrets

All secrets live in `.env` (git-ignored) or in `wrangler secret`. See `.env.example` for the names. `data/` (your library,
cookies, browser profile, databases) is git-ignored too. Never commit a browser profile: it holds logged-in cookies.

## Before you publish a fork

Run `python server/scripts/scan_secrets.py` and check `git log --all --name-only` for `.env`, `*.db`, `chrome_profile`.
