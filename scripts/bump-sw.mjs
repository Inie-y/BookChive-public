/**
 * Bumps service-worker.js CACHE_NAME after a full build.
 * Hashes app.js, styles.css, all asset chunk filenames, and the service
 * worker's own fetch-handler logic (below), so both a build output change
 * AND a hand-edit to service-worker.js itself force a SW cache bust --
 * without the latter, a fetch-handler fix (e.g. adding a path to the
 * network-first allowlist) would ship without invalidating the old cache
 * bucket, leaving already-cached bad responses in place under the same
 * CACHE_NAME. See devlogs/DEVLOG-2026-08.md, 2026-08-20 session.
 * Run after: build-css.mjs + vite build.
 */
import { readFile, writeFile, readdir } from "node:fs/promises";
import { createHash } from "node:crypto";
import path from "node:path";

const root = process.cwd();

const js = await readFile(path.join(root, "web", "assets", "app.js"), "utf8");
const css = await readFile(path.join(root, "web", "styles.css"), "utf8");

// Include all asset filenames so chunk renames (content-hash changes) also bust the SW.
const assetFiles = (await readdir(path.join(root, "web", "assets"))).sort().join(",");

const swPath = path.join(root, "web", "service-worker.js");
const sw = await readFile(swPath, "utf8");
// Exclude the CACHE_NAME line itself -- otherwise the hash would depend on
// its own prior output, so an unrelated build-asset change couldn't ever
// produce the same swLogic string twice in a row. \r?\n: this file is
// CRLF on disk (Windows) -- an \n-only pattern here silently never matches
// and defeats the whole point (verified non-idempotent before this fix).
const swLogic = sw
  .replace(/const CACHE_NAME = "bookchive-v[^"]*";\r?\n/, "")
  .replace(/const APP_ASSETS = \[[^\]]*\];/, "");

// What the service worker saves at install, so the app opens offline. Fonts are listed in APP_SHELL.
const appAssets = assetFiles.split(",").filter(f => /\.(js|css)$/.test(f)).map(f => `/assets/${f}`);

const hash = createHash("sha256")
  .update(js)
  .update(css)
  .update(assetFiles)
  .update(swLogic)
  .digest("hex")
  .slice(0, 8);

const updated = sw
  .replace(/const CACHE_NAME = "bookchive-v[^"]*"/, `const CACHE_NAME = "bookchive-v${hash}"`)
  .replace(/const APP_ASSETS = \[[^\]]*\];/, `const APP_ASSETS = ${JSON.stringify(appAssets)};`);

if (updated !== sw) {
  await writeFile(swPath, updated, "utf8");
  console.log(`Updated service-worker.js → CACHE_NAME bookchive-v${hash}`);
} else {
  console.log(`service-worker.js CACHE_NAME already up to date (bookchive-v${hash})`);
}
