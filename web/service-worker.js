const CACHE_NAME = "bookchive-v55e17ad6";

// App data the device has already fetched, for reading without a connection. Kept when a new build replaces the app's
// own cache (2026-11-30: every deploy emptied the offline copy).
const DATA_CACHE = "bookchive-data-v1";

// The built script and every screen's chunk, written by scripts/bump-sw.mjs: without them an offline start was a blank
// page after one visit or a deploy, and a screen never opened online failed to load.
const APP_ASSETS = ["/assets/AuthorAvatar-C_QE_0Hs.js","/assets/BookEditPage-8Z6_bP4l.js","/assets/CommentList-070PHgzd.js","/assets/ContinueRows-C-XDXkVk.js","/assets/GroupSeriesModal-Ck9xqQ_I.js","/assets/LibraryCommon-C_DYan2_.js","/assets/Modal-CC-0Fq8Z.js","/assets/SettingRow-BwULs1Ez.js","/assets/admin-5pZKohQk.js","/assets/app.js","/assets/highlightQuoteMatch-qyv4m1qK.js","/assets/library-Dqz6zTxH.js","/assets/notes-BJfm8aeP.js","/assets/panels-BRFTR3vJ.js","/assets/reader-D_oSoSCm.js","/assets/reader-media-CGQxFQlP.js","/assets/src-ByT4jk9q.js","/assets/useLongPress-Buf8rPZr.js"];

// App shell files cached on install, with APP_ASSETS.
const APP_SHELL = [
  "/",
  "/manifest.webmanifest",
  "/styles.css",
  // Our own typefaces: cached at install so the first paint after any later launch never waits for them.
  "/assets/fonts/Geist-latin-wght.woff2",
  "/assets/fonts/Inter-latin-wght.woff2",
  "/assets/fonts/Pretendard-Regular.woff2",
  "/assets/fonts/Pretendard-SemiBold.woff2",
  "/assets/fonts/Pretendard-Bold.woff2",
];

const CDN_SCRIPTS = [
  "https://unpkg.com/react@18.3.1/umd/react.production.min.js",
  "https://unpkg.com/react-dom@18.3.1/umd/react-dom.production.min.js",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    Promise.all([
      // no-cache: app.js keeps its name across builds, so the browser's HTTP cache may hold the previous one.
      caches.open(CACHE_NAME).then(cache => cache.addAll(APP_SHELL.concat(APP_ASSETS).map(url => new Request(url, { cache: "no-cache" })))),
      caches.open(CACHE_NAME).then(cache =>
        Promise.allSettled(CDN_SCRIPTS.map(url =>
          cache.add(new Request(url, { mode: "cors", credentials: "omit" }))
        ))
      ),
    ])
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then(keys =>
      Promise.all(keys.filter(k => k !== CACHE_NAME && k !== DATA_CACHE).map(k => caches.delete(k)))
    )
  );
  self.clients.claim();
});

function cacheResponse(req, res, name = CACHE_NAME) {
  if (!res.ok) return;
  const cloned = res.clone();
  caches.open(name).then(c => c.put(req, cloned));
}

// Cloudflare Access answers a request without a valid login with a redirect to its login page. Handing out the saved
// copy instead froze the app on old data with no way to log in again (2026-11-29), so every open window is reloaded: the
// reload is a navigation, which goes to the network and lands on the login page. Offline still uses the saved copy.
const RELOGIN_GAP_MS = 60 * 1000;
let lastRelogin = 0;

function reopenForLogin() {
  if (Date.now() - lastRelogin < RELOGIN_GAP_MS) return Promise.resolve();
  lastRelogin = Date.now();
  return self.clients.matchAll({ type: "window" })
    .then(windows => Promise.all(windows.map(w => w.navigate(w.url).catch(() => null))));
}

// The app shows an offline line and dims what it cannot open (design/data/offline.ts): tell it when data requests stop
// being answered, and when they are again. Only changes are posted.
let netDown = null;
function reportNet(down) {
  if (netDown === down) return Promise.resolve();
  netDown = down;
  return self.clients.matchAll({ type: "window" })
    .then(windows => windows.forEach(w => w.postMessage?.({ type: "bc-net", offline: down })));
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method !== "GET") return;

  // Cloudflare's own pages (login, logout) are never touched.
  if (url.origin === location.origin && url.pathname.startsWith("/cdn-cgi/")) return;

  // Opening a page: always the network, so an expired login reaches the login page (the request as it is: the browser
  // follows the redirect). The saved app is used only when the network does not answer.
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req)
        .then(res => { if (url.pathname === "/") cacheResponse(req, res); return res; })
        .catch(() => caches.match("/"))
    );
    return;
  }

  // API calls: network first, cache as fallback. Every /api/* and
  // /reader/api/* GET is dynamic app data (book content, library listings,
  // and -- critically -- polling endpoints like /api/jobs/<id>/result and
  // /api/status) -- none of it belongs behind the cache-first catch-all
  // below. A narrower prefix allowlist here used to miss /api/jobs/ and
  // /api/status: once either response was cached, every later poll to that
  // same URL replayed the first cached body forever (e.g. a job stuck
  // showing "pending" even after it finished server-side, since the cached
  // response never gets invalidated by a job completing) -- see
  // devlogs/DEVLOG-2026-08.md, 2026-08-20 session.
  const isDataApi = (
    url.pathname.startsWith("/api/") ||
    url.pathname.startsWith("/reader/api/")
  );
  if (isDataApi) {
    event.respondWith(
      fetch(new Request(req, { cache: "no-store", redirect: "manual" }))
        .then(res => {
          event.waitUntil(reportNet(false));
          if (res.type === "opaqueredirect") {          // the login expired: not a reason to show old data
            event.waitUntil(reopenForLogin());
            return new Response('{"error":"login_expired"}', { status: 401, headers: { "Content-Type": "application/json" } });
          }
          // Job and queue polling is only true at the moment it is asked.
          if (!/^\/api\/(jobs|status|ops)/.test(url.pathname)) cacheResponse(req, res, DATA_CACHE);
          return res;
        })
        .catch(() => { event.waitUntil(reportNet(true)); return caches.match(req); })
    );
    return;
  }

  // CDN resources: cache first (versioned, won't change)
  const isCdn = url.origin !== location.origin;
  if (isCdn) {
    event.respondWith(
      caches.match(req).then(cached => {
        if (cached) return cached;
        return fetch(req).then(res => { cacheResponse(req, res); return res; });
      })
    );
    return;
  }

  // Fonts: cache first (the files never change under the same name)
  if (url.origin === location.origin && url.pathname.startsWith("/assets/fonts/")) {
    event.respondWith(
      caches.match(req).then(cached => cached || fetch(req).then(res => { cacheResponse(req, res); return res; }))
    );
    return;
  }

  // App shell/assets: network first, bypass HTTP cache
  const isAppShell = (
    url.origin === location.origin &&
    (url.pathname === "/" ||
      url.pathname === "/reader" ||
      url.pathname === "/reader/" ||
      url.pathname.startsWith("/assets/") ||
      url.pathname === "/styles.css" ||
      url.pathname === "/manifest.webmanifest")
  );
  if (isAppShell) {
    event.respondWith(
      fetch(new Request(req.url, { cache: "no-cache" }))
        .then(res => { cacheResponse(req, res); return res; })
        .catch(() => caches.match(req))
    );
    return;
  }

  // Everything else: cache first, network fallback
  event.respondWith(
    caches.match(req).then(cached => cached || fetch(req).then(res => {
      cacheResponse(req, res); return res;
    }))
  );
});
