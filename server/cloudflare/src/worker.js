/**
 * BookChive Cloudflare Worker
 *
 * app.py OFF 상태에서도 your-domain.example이 동작하도록:
 *   - 정적 프론트엔드: web/ (ASSETS 바인딩)
 *   - 경량 API: D1 기반 (reading state, crawl queue, fandom edits, book list)
 *
 * app.py가 켜질 때 /api/d1/sync 로 D1 ↔ 로컬 동기화
 *
 * 환경변수 (wrangler secret put):
 *   SYNC_TOKEN — machine credential for write APIs (app.py sync, extension). Browsers do not use it.
 *   ACCESS_TEAM_DOMAIN, ACCESS_AUD — Cloudflare Access team domain and application audience; browsers sign in
 *                  through Access and the Worker verifies the Cf-Access-Jwt-Assertion header (access_auth.js).
 *   LOCAL_ORIGIN — (선택) 로컬 app.py Cloudflare Tunnel URL
 *                  예: https://bookchive.trycloudflare.com
 *                  설정 시 /api/, /reader/api/ 요청을 모두 여기로 프록시.
 *                  설정법: wrangler secret put LOCAL_ORIGIN
 *                  Tunnel 실행: cloudflared tunnel --url http://localhost:8764
 *
 * 인증 방식:
 *   Authorization: Bearer <SYNC_TOKEN>   (machines)
 *   or a valid Cloudflare Access JWT      (browsers)
 *   GET 요청은 토큰 불필요.
 */

import { handleTts } from './tts.js';
import { verifyAccessJwt } from './access_auth.js';

const JSON_HEADERS = { 'Content-Type': 'application/json; charset=utf-8' };

// Requests whose Cf-Access-Jwt-Assertion verified. authOk() is synchronous and has ~20 call sites,
// so the async verification runs once in fetch() and is recorded here.
const accessVerified = new WeakSet();

// Domains allowed for the /api/proxy/image CDN proxy.
// Without this list the endpoint acts as an open proxy for any HTTPS URL.
// Keep these two in step with server/api/files.py::_IMAGE_PROXY_REFERERS (the local proxy):
// tests/test_image_proxy_allowlist_sync.py reads this file and fails when they differ.
const ALLOWED_PROXY_DOMAINS = [
  'cloudfront.net',
  'postype.com',
  'joara.com',
  'meconomynews.com',
  'pstatic.net',
  'naver.net',
  'dcinside.com',
  'kakaocdn.net',
  'twimg.com',
  'tumblr.com',
  'blogspot.com',
  'imgur.com',
];

const IMAGE_PROXY_REFERERS = {
  'cloudfront.net': 'https://www.postype.com/',
  'postype.com': 'https://www.postype.com/',
  'joara.com': 'https://www.joara.com/',
  'meconomynews.com': 'https://www.google.com/',
  'pstatic.net': 'https://blog.naver.com/',
  'naver.net': 'https://blog.naver.com/',
  'dcinside.com': 'https://gall.dcinside.com/',
  'kakaocdn.net': 'https://brunch.co.kr/',
  'twimg.com': 'https://twitter.com/',
  'tumblr.com': 'https://www.tumblr.com/',
  'blogspot.com': 'https://www.blogger.com/',
  'imgur.com': 'https://imgur.com/',
};

function isAllowedProxyDomain(urlStr) {
  try {
    const host = new URL(urlStr).hostname.toLowerCase();
    return ALLOWED_PROXY_DOMAINS.some(d => host === d || host.endsWith('.' + d));
  } catch { return false; }
}

function imageProxyReferer(urlStr) {
  try {
    const host = new URL(urlStr).hostname.toLowerCase();
    for (const [domain, referer] of Object.entries(IMAGE_PROXY_REFERERS)) {
      if (host === domain || host.endsWith('.' + domain)) return referer;
    }
  } catch (_) {
    // Fall through to the neutral default below.
  }
  return 'https://your-domain.example/';
}

function cleanR2PathPart(value) {
  return String(value || '')
    .replace(/\\/g, '/')
    .split('/')
    .filter(part => part && part !== '.' && part !== '..')
    .join('/');
}

// Serve an R2 media object WITH HTTP Range support. <video> asks for byte ranges to start, seek and loop a clip (Chrome and
// Samsung Internet) and Safari refuses a video without 206 answers; this route used to answer a Range request with 200 and the
// whole file and no Accept-Ranges, so thread GIFs (mp4) did not play. Returns null when the key does not exist.
async function getR2Media(env, request, key) {
  const wantsRange = request.headers.has('Range');
  let obj;
  try {
    obj = await env.R2.get(key, wantsRange ? { range: request.headers } : undefined);
  } catch (e) {
    if (!wantsRange) throw e;
    // R2 refuses a range it cannot satisfy (e.g. an offset past the end of the object).
    return new Response(null, { status: 416, headers: { 'Content-Range': 'bytes */0', ...CORS_HEADERS } });
  }
  if (!obj) return null;
  const headers = {
    'Content-Type': obj.httpMetadata?.contentType || 'image/jpeg',
    'Cache-Control': 'public, max-age=86400',
    'Accept-Ranges': 'bytes',
    ...CORS_HEADERS,
  };
  const range = obj.range;
  if (wantsRange && range) {
    const offset = range.offset !== undefined ? range.offset : (range.suffix !== undefined ? Math.max(0, obj.size - range.suffix) : 0);
    const length = range.length !== undefined ? range.length : obj.size - offset;
    headers['Content-Range'] = `bytes ${offset}-${offset + length - 1}/${obj.size}`;
    headers['Content-Length'] = String(length);
    return new Response(obj.body, { status: 206, headers });
  }
  headers['Content-Length'] = String(obj.size);
  return new Response(obj.body, { headers });
}

const CORS_HEADERS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET,POST,DELETE,OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type, Authorization',
};

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { ...JSON_HEADERS, ...CORS_HEADERS },
  });
}

function err(msg, status = 400) {
  return json({ error: msg }, status);
}

function now() {
  return Math.floor(Date.now() / 1000);
}

// Writes only when data differs: unchanged rows cost no D1 rows written and keep their updated_at.
const UPSERT_BOOK_SQL =
  'INSERT INTO books (id, data, updated_at) VALUES (?, ?, ?) ' +
  'ON CONFLICT(id) DO UPDATE SET data = excluded.data, updated_at = excluded.updated_at ' +
  'WHERE books.data IS NOT excluded.data';

// How many rows `books` has, kept in one row by triggers: COUNT(*) reads every row, and counting on each list /
// version check used up D1's free daily row reads (2026-12-04). MAX(updated_at) is one row off idx_books_updated, but
// only while no COUNT(*) shares its SELECT. UPSERT_BOOK_SQL updating a row fires neither trigger.
const BOOK_STATS_SQL =
  "SELECT (SELECT v FROM sync_meta WHERE k = 'book_count') AS n, (SELECT MAX(updated_at) FROM books) AS m";
const BOOK_COUNT_SETUP = [
  'CREATE TABLE IF NOT EXISTS sync_meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)',
  'CREATE TRIGGER IF NOT EXISTS books_count_insert AFTER INSERT ON books BEGIN ' +
    "UPDATE sync_meta SET v = CAST(v AS INTEGER) + 1 WHERE k = 'book_count'; END",
  'CREATE TRIGGER IF NOT EXISTS books_count_delete AFTER DELETE ON books BEGIN ' +
    "UPDATE sync_meta SET v = CAST(v AS INTEGER) - 1 WHERE k = 'book_count'; END",
  "INSERT OR IGNORE INTO sync_meta (k, v) SELECT 'book_count', COUNT(*) FROM books",
];

// Reads the count, the newest updated_at and `statements` in ONE batch, so they cannot disagree. A database without
// the counter yet gets it here (one last full count; triggers and count land in the same transaction).
async function readWithBookStats(env, statements = []) {
  const read = () => env.DB.batch([env.DB.prepare(BOOK_STATS_SQL), ...statements]);
  let answers = null;
  try {
    answers = await read();
  } catch (e) {
    if (!String(e?.message).includes('no such table: sync_meta')) throw e;
  }
  if (answers?.[0]?.results?.[0]?.n == null) {
    await env.DB.batch(BOOK_COUNT_SETUP.map(sql => env.DB.prepare(sql)));
    answers = await read();
  }
  const [stats, ...results] = answers;
  const count = Number(stats.results[0].n);
  return { count, version: `${count}:${Number(stats.results[0].m || 0)}`, results };
}

// A series' comments (한줄평) are a list of {id, text, createdAt}. The PC is authoritative (server/core/comments.py
// re-normalizes whatever the phone queued); this only keeps junk out of D1 until it does -- same rules: a blank text is
// dropped, a missing / invalid / repeated id is replaced (the text stays), count and length capped. null = "not a list".
const COMMENT_ID_RE = /^[A-Za-z0-9_.:-]{1,40}$/;
const MAX_COMMENTS = 100;
const MAX_COMMENT_TEXT = 2000;

function cleanComments(list) {
  if (!Array.isArray(list)) return null;
  const out = [];
  const used = new Set();
  for (const raw of list) {
    const item = typeof raw === 'string' ? { text: raw } : raw;
    if (!item || typeof item !== 'object') continue;
    const text = String(item.text ?? '').trim().slice(0, MAX_COMMENT_TEXT).trim();
    if (!text) continue;
    let id = typeof item.id === 'string' && COMMENT_ID_RE.test(item.id) && !used.has(item.id) ? item.id : '';
    while (!id || used.has(id)) id = 'w' + crypto.randomUUID().replace(/-/g, '').slice(0, 10);
    used.add(id);
    out.push({ id, text, createdAt: typeof item.createdAt === 'string' && item.createdAt ? item.createdAt : new Date().toISOString() });
    if (out.length >= MAX_COMMENTS) break;
  }
  return out;
}

// Every other D1 row of the series shows the same list at once (the phone reads rows, and the PC may be off). A row whose
// JSON cannot be read is skipped, never overwritten with just the comments.
async function copyCommentsToSeries(env, seriesId, exceptId, comments) {
  const members = await env.DB.prepare(
    "SELECT id, data FROM books WHERE json_extract(data, '$.seriesId') = ? AND id != ?"
  ).bind(seriesId, exceptId).all();
  const stmts = [];
  for (const member of members.results || []) {
    let data;
    try { data = JSON.parse(member.data); } catch { continue; }
    data.comments = comments;
    stmts.push(
      env.DB.prepare(UPSERT_BOOK_SQL)
        .bind(member.id, JSON.stringify(data), now())
    );
  }
  for (let i = 0; i < stmts.length; i += 50) await env.DB.batch(stmts.slice(i, i + 50));
}

function authOk(request, env) {
  if (accessVerified.has(request)) return true;
  if (!env.SYNC_TOKEN) return false;
  // Authorization: Bearer <token>
  const header = request.headers.get('Authorization') || '';
  const bearer = header.replace(/^Bearer\s+/i, '').trim();
  return timingSafeEqual(bearer, env.SYNC_TOKEN);
}

// Walks the longer of the two values every time, so the first differing byte does not show in the response time.
function timingSafeEqual(a, b) {
  const enc = new TextEncoder();
  const x = enc.encode(String(a));
  const y = enc.encode(String(b));
  let diff = x.length ^ y.length;
  for (let i = 0; i < Math.max(x.length, y.length); i++) diff |= (x[i] ?? 0) ^ (y[i] ?? 0);
  return diff === 0;
}

// GET은 인증 불필요, 쓰기는 토큰 필요
function requireWriteAuth(request, env) {
  if (request.method === 'GET' || request.method === 'OPTIONS') return null;
  if (!authOk(request, env)) return err('unauthorized', 401);
  return null;
}

async function getState(env) {
  const row = await env.DB.prepare(
    'SELECT value FROM reader_state WHERE key = ?'
  ).bind('global').first();
  if (!row) return { readChapters: {}, current: null, fontScale: 1.0, theme: 'paper' };
  try { return JSON.parse(row.value); } catch { return {}; }
}

// Union of two recent-read lists: one entry per book (the newest last_read_at wins),
// newest first, 20 at most. Same policy as design/utils.ts::mergeRecentReadLists.
export function mergeRecentReads(a, b) {
  const stamp = (e) => Date.parse(e && e.last_read_at) || 0;
  const newest = new Map();
  for (const e of [...(Array.isArray(a) ? a : []), ...(Array.isArray(b) ? b : [])]) {
    if (!e || !e.book_id) continue;
    const cur = newest.get(e.book_id);
    if (!cur || stamp(e) > stamp(cur)) newest.set(e.book_id, e);
  }
  return [...newest.values()].sort((x, y) => stamp(y) - stamp(x)).slice(0, 20);
}

// Merge-inbox snapshot: the PC computes the suggestions (12 s over the whole library) and its
// sync pass pushes them as ONE row; the site serves it when the PC is unreachable.
const SUGGESTIONS_KEY = 'series_suggestions';
const SUGGESTIONS_MAX_BYTES = 1_500_000;

export async function saveSeriesSuggestions(env, snapshot) {
  if (!snapshot || typeof snapshot !== 'object' || !Array.isArray(snapshot.suggestions)) return false;
  const value = JSON.stringify({
    suggestions: snapshot.suggestions,
    generated_at: String(snapshot.generated_at || ''),
  });
  if (value.length > SUGGESTIONS_MAX_BYTES) return false;
  await env.DB.prepare(
    'INSERT OR REPLACE INTO reader_state (key, value, updated_at) VALUES (?, ?, ?)'
  ).bind(SUGGESTIONS_KEY, value, now()).run();
  return true;
}

export async function loadSeriesSuggestions(env) {
  const row = await env.DB.prepare('SELECT value FROM reader_state WHERE key = ?').bind(SUGGESTIONS_KEY).first();
  if (!row) return null;
  try {
    const data = JSON.parse(row.value);
    return { suggestions: data.suggestions, total: data.suggestions.length, snapshot: true, generated_at: data.generated_at };
  } catch { return null; }
}

// Series snapshot: the PC pushes the series list (one row) and every series' detail (one row each) so the phone's Series
// screen works while the PC is off (core/series_snapshot.py). Writes the phone makes meanwhile go through the op queue.
const SERIES_LIST_KEY = 'series_list';
const SERIES_DETAIL_PREFIX = 'series_detail:';
export const SERIES_LIST_MAX_BYTES = 1_500_000;
export const SERIES_DETAIL_MAX_BYTES = 1_000_000;
const D1_BATCH = 100;

export async function saveSeriesSnapshot(env, snapshot) {
  if (!snapshot || typeof snapshot !== 'object' || Array.isArray(snapshot)) return false;
  const { list, details, remove } = snapshot;
  const generatedAt = String(snapshot.generated_at || '');
  const rows = [];
  if (list !== undefined) {
    if (!Array.isArray(list)) return false;
    const value = JSON.stringify({ items: list, generated_at: generatedAt });
    if (value.length > SERIES_LIST_MAX_BYTES) return false;
    rows.push([SERIES_LIST_KEY, value]);
  }
  if (details !== undefined) {
    if (!details || typeof details !== 'object' || Array.isArray(details)) return false;
    for (const [id, detail] of Object.entries(details)) {
      if (!id || !detail || typeof detail !== 'object' || !Array.isArray(detail.books)) return false;
      const value = JSON.stringify({ detail, generated_at: generatedAt });
      if (value.length > SERIES_DETAIL_MAX_BYTES) return false;
      rows.push([SERIES_DETAIL_PREFIX + id, value]);
    }
  }
  const gone = [];
  if (remove !== undefined) {
    if (!Array.isArray(remove) || remove.some(id => typeof id !== 'string' || !id)) return false;
    for (const id of remove) gone.push(SERIES_DETAIL_PREFIX + id);
  }
  const stamp = now();
  const statements = [
    ...rows.map(([key, value]) => env.DB.prepare(
      'INSERT OR REPLACE INTO reader_state (key, value, updated_at) VALUES (?, ?, ?)'
    ).bind(key, value, stamp)),
    ...gone.map(key => env.DB.prepare('DELETE FROM reader_state WHERE key = ?').bind(key)),
  ];
  for (let i = 0; i < statements.length; i += D1_BATCH) await env.DB.batch(statements.slice(i, i + D1_BATCH));
  return true;
}

export async function loadSeriesList(env) {
  const row = await env.DB.prepare('SELECT value FROM reader_state WHERE key = ?').bind(SERIES_LIST_KEY).first();
  if (!row) return null;
  try {
    const data = JSON.parse(row.value);
    return Array.isArray(data.items) ? { items: data.items, generated_at: data.generated_at || '' } : null;
  } catch { return null; }
}

export async function loadSeriesDetail(env, id) {
  const row = await env.DB.prepare('SELECT value FROM reader_state WHERE key = ?').bind(SERIES_DETAIL_PREFIX + id).first();
  if (!row) return null;
  try {
    const data = JSON.parse(row.value);
    return data.detail ? { detail: data.detail, generated_at: data.generated_at || '' } : null;
  } catch { return null; }
}

const TWEAKS_MAX_BYTES = 20_000;

// A plain object that is small enough to keep: tweaks come from a browser, so they are bounded.
function isStorableTweaks(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  try { return JSON.stringify(value).length <= TWEAKS_MAX_BYTES; } catch { return false; }
}

// Per book, the union of two chapter lists (ascending); books only one side has are kept.
export function unionReadChapters(a, b) {
  const out = { ...(a && typeof a === 'object' ? a : {}) };
  for (const [bookId, chapters] of Object.entries(b && typeof b === 'object' ? b : {})) {
    if (!Array.isArray(chapters)) continue;
    const prev = Array.isArray(out[bookId]) ? out[bookId] : [];
    out[bookId] = [...new Set([...prev, ...chapters])].sort((x, y) => x - y);
  }
  return out;
}

// What the PC pushes (/api/d1/sync) joins what the site already holds instead of replacing it: the PC has not necessarily
// pulled everything the phone saved since its last pull, and a blind replace erased it. Read chapters and recent reads are
// unioned, the newest tweaks win (tweaksAt), `current` follows whichever side read most recently; every other field is the
// PC's, as before.
export function mergePcState(stored, incoming) {
  const base = stored && typeof stored === 'object' ? stored : {};
  const pc = incoming && typeof incoming === 'object' ? incoming : {};
  const out = { ...base, ...pc };
  out.readChapters = unionReadChapters(base.readChapters, pc.readChapters);
  out.recentReads = mergeRecentReads(base.recentReads, pc.recentReads);
  const stamp = (list) => (Array.isArray(list) && list.length ? Date.parse(list[0] && list[0].last_read_at) || 0 : 0);
  const pcNewest = stamp(mergeRecentReads([], pc.recentReads));
  const storedNewest = stamp(mergeRecentReads([], base.recentReads));
  if (base.current && (pcNewest < storedNewest || !pc.current)) out.current = base.current;
  const pcAt = Number(pc.tweaksAt) || 0;
  const storedAt = Number(base.tweaksAt) || 0;
  const baseTweaks = base.tweaks && typeof base.tweaks === 'object' ? base.tweaks : {};
  const pcTweaks = pc.tweaks && typeof pc.tweaks === 'object' ? pc.tweaks : {};
  if (Object.keys(pcTweaks).length && (pcAt > storedAt || !Object.keys(baseTweaks).length)) {
    out.tweaks = { ...baseTweaks, ...pcTweaks };
    out.tweaksAt = Math.max(pcAt, storedAt);
  } else if (Object.keys(baseTweaks).length) {
    out.tweaks = baseTweaks;
    if (storedAt) out.tweaksAt = storedAt; else delete out.tweaksAt;
  }
  delete out.annotations;
  return out;
}

export async function saveState(env, incoming) {
  const current = await getState(env);
  // readChapters: per book, UNIONED. A device that read less of a book (or an old tab) must not shrink the list another
  // device saved (it used to replace the book's whole list).
  if (incoming.readChapters && typeof incoming.readChapters === 'object') {
    current.readChapters = unionReadChapters(current.readChapters, incoming.readChapters);
  }
  // The phone's reader / library settings: merged key by key, stamped so the PC can tell which side is newer.
  if (isStorableTweaks(incoming.tweaks)) {
    current.tweaks = { ...(current.tweaks || {}), ...incoming.tweaks };
    current.tweaksAt = now();
  }
  // A browser POSTs its own recentReads here. This branch was missing, so they were dropped
  // and the stored copy only moved when the local Flask app pushed its whole state; every
  // page load then replaced the browser's fresh list with that stale one. Merge, so a device
  // with an old list cannot overwrite a newer stored entry.
  if (Array.isArray(incoming.recentReads)) {
    current.recentReads = mergeRecentReads(current.recentReads, incoming.recentReads);
  }
  delete current.annotations;
  if ('current' in incoming) current.current = incoming.current;
  if ('fontScale' in incoming) current.fontScale = incoming.fontScale;
  if ('theme' in incoming) current.theme = incoming.theme;

  await env.DB.prepare(
    'INSERT OR REPLACE INTO reader_state (key, value, updated_at) VALUES (?, ?, ?)'
  ).bind('global', JSON.stringify(current), now()).run();
  return current;
}

async function getAnnotationsForBook(env, bookId) {
  const rows = await env.DB.prepare(
    'SELECT kind, entry FROM annotations WHERE book_id = ? AND deleted = 0'
  ).bind(bookId).all();
  const result = { bookmarks: [], highlights: [], notes: [] };
  for (const row of (rows.results || [])) {
    if (!(row.kind in result)) continue;
    try { result[row.kind].push(JSON.parse(row.entry)); } catch { /* skip corrupt row */ }
  }
  return result;
}

// Every book's annotations grouped by book_id, in the same shape the local
// Flask /reader/api/state returns (api/state_helpers.py::_normalise_reader_
// state -> state['annotations'][file_id]). The Notes page reads this via
// flattenReaderState() (design/utils.ts) on the bulk library refresh -- it
// never fetches per-book -- so without it the Notes page is empty on
// your-domain.example even though the annotations table is full. Empty books are
// omitted, matching Flask.
async function getAllAnnotationsGrouped(env) {
  const rows = await env.DB.prepare(
    'SELECT book_id, kind, entry FROM annotations WHERE deleted = 0'
  ).all();
  const byBook = {};
  for (const row of (rows.results || [])) {
    if (!['bookmarks', 'highlights', 'notes'].includes(row.kind)) continue;
    const bucket = byBook[row.book_id] || (byBook[row.book_id] = { bookmarks: [], highlights: [], notes: [] });
    try { bucket[row.kind].push(JSON.parse(row.entry)); } catch { /* skip corrupt row */ }
  }
  return byBook;
}

// The fields a free-text search looks in, per search scope -- the same scopes as the PC's
// core/library_index.py (title / title_only / author / tag / all). Tags and pairings were never
// searched here, so a tag search on the phone or web only found books whose TITLE had the word.
function searchHaystack(b, mode) {
  const lower = v => String(v || '').toLowerCase();
  const list = v => (Array.isArray(v) ? v : []).map(lower);
  const tags = list(b.tags);
  if (b.adult && !tags.includes('19')) tags.push('19');
  const pairing = list(b.pairing);
  if (mode === 'title') return [lower(b.title), lower(b.author)];
  if (mode === 'title_only') return [lower(b.title)];
  if (mode === 'tag') return [...tags, ...pairing];
  if (mode === 'author') return [lower(b.author)];
  return [lower(b.id), lower(b.fileName), lower(b.title), lower(b.author), lower(b.fandom), ...tags, ...pairing];
}

async function getBooks(env, q = '', tag = '', fandom = '', mode = 'all') {
  const rows = await env.DB.prepare('SELECT data FROM books ORDER BY updated_at DESC').all();
  let books = (rows.results || []).map(r => { try { return JSON.parse(r.data); } catch { return null; } }).filter(Boolean);
  const ql = q.toLowerCase();
  const tl = tag.toLowerCase();
  const fl = fandom.toLowerCase();
  if (ql) books = books.filter(b => searchHaystack(b, mode).some(h => h.includes(ql)));
  if (tl && tl !== 'all') books = books.filter(b => (b.tags || []).some(t => t.toLowerCase() === tl));
  if (fl) books = books.filter(b => (b.fandom || '').toLowerCase().includes(fl));
  return books;
}

// ── Command queue: web/phone-initiated writes that only the PC can perform ───
// Merge, file edit, delete, re-extract ... exist only in the local Flask app. With
// the PC-only workflow (app.py not running) they used to answer "offline"
// (user report 2026-10-13). A whitelisted write is now stored in D1; the PC's
// sync-watch claims it, replays it through the SAME Flask handler, and reports
// the outcome. The whitelist is mirrored in server/core/ops_whitelist.py and both
// sides are tested against tests/fixtures/queueable_ops.json.
const QUEUEABLE_OPS = [
  ['POST', /^\/api\/books\/[^/]+\/trash$/],
  ['POST', /^\/api\/books\/[^/]+\/chapters\/\d+\/(?:trash|delete)$/],
  ['POST', /^\/api\/books\/[^/]+\/tweets\/\d+\/delete$/],
  ['PATCH', /^\/api\/book\/chapter$/],
  ['POST', /^\/api\/series\/(?:create|update|delete|merge|group)$/],
  ['POST', /^\/api\/series\/books\/(?:add|remove|reorder)$/],
  ['POST', /^\/api\/series\/(?:consolidate-group|suggestions\/(?:ignore|unignore))$/],
  // The reader's text fix (add / take back) and the Dupes tab's "keep this one": plain JSON writes, safe to replay.
  ['POST', /^\/api\/overrides\/[^/]+\/text-patch$/],
  ['DELETE', /^\/api\/overrides\/[^/]+\/text-patch$/],
  ['POST', /^\/api\/dupes\/adopt-metadata$/],
  ['POST', /^\/api\/trash\/[^/]+\/restore$/],
];
const OPS_MAX_BODY = 1_000_000;
// Pending ops allowed at once. 200 was reached by one Dupes-tab bulk delete (2026-10-14: "the queue is
// full") and every further web write was refused; 1000 still bounds D1 growth.
export const OPS_MAX_PENDING = 1000;
// Seconds, like now() and the created_at/updated_at columns. These were written as
// milliseconds and subtracted from a seconds timestamp, so a claim whose PC died was
// reclaimed after ~7 days (not 10 minutes) and finished rows were never purged.
const OPS_STALE_S = 10 * 60;              // a claim never completed (PC died) is handed out again
const OPS_KEEP_S = 7 * 24 * 3600;
const opsTableReady = new WeakSet();

export function isQueueableOp(method, path) {
  if (typeof path !== 'string' || path.includes('..') || path.includes('//')) return false;
  const m = String(method || '').toUpperCase();
  return QUEUEABLE_OPS.some(([allowed, re]) => allowed === m && re.test(path));
}

async function ensureOpsTable(env) {
  if (opsTableReady.has(env.DB)) return;
  await env.DB.batch([
    env.DB.prepare(`CREATE TABLE IF NOT EXISTS pending_ops (
      id TEXT PRIMARY KEY, method TEXT NOT NULL, path TEXT NOT NULL, search TEXT NOT NULL DEFAULT '',
      body TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending', result TEXT NOT NULL DEFAULT '',
      created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0)`),
    env.DB.prepare('CREATE INDEX IF NOT EXISTS idx_pending_ops_status ON pending_ops(status, created_at)'),
  ]);
  opsTableReady.add(env.DB);
}

export async function enqueueOp(env, { method, path, search = '', body = '' }) {
  if (!isQueueableOp(method, path)) throw new Error('not queueable');
  if (String(body).length > OPS_MAX_BODY) throw new Error('body too large');
  await ensureOpsTable(env);
  const row = await env.DB.prepare("SELECT COUNT(*) AS n FROM pending_ops WHERE status = 'pending'").first();
  if (Number(row?.n || 0) >= OPS_MAX_PENDING) throw new Error('queue is full');
  const id = (globalThis.crypto && globalThis.crypto.randomUUID)
    ? globalThis.crypto.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
  const t = now();
  await env.DB.prepare(
    "INSERT INTO pending_ops (id, method, path, search, body, status, created_at, updated_at, attempts) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, 0)"
  ).bind(id, String(method).toUpperCase(), path, search, body, t, t).run();
  return id;
}

export async function claimOps(env, limit = 10) {
  await ensureOpsTable(env);
  const t = now();
  const cap = Math.max(1, Math.min(Number(limit) || 10, 20));
  const res = await env.DB.prepare(
    "SELECT id, method, path, search, body, attempts FROM pending_ops WHERE status = 'pending' OR (status = 'running' AND updated_at < ?) ORDER BY created_at LIMIT ?"
  ).bind(t - OPS_STALE_S, cap).all();
  const ops = res.results || [];
  if (ops.length) {
    await env.DB.batch(ops.map(o =>
      env.DB.prepare("UPDATE pending_ops SET status = 'running', updated_at = ?, attempts = attempts + 1 WHERE id = ?").bind(t, o.id)
    ));
  }
  await env.DB.prepare("DELETE FROM pending_ops WHERE status IN ('done', 'failed') AND updated_at < ?").bind(t - OPS_KEEP_S).run();
  return ops.map(o => ({ ...o, attempts: Number(o.attempts || 0) + 1 }));
}

export async function completeOp(env, id, status, result = '') {
  if (status !== 'done' && status !== 'failed') return false;
  await ensureOpsTable(env);
  const res = await env.DB.prepare(
    "UPDATE pending_ops SET status = ?, result = ?, updated_at = ? WHERE id = ? AND status = 'running'"
  ).bind(status, String(result).slice(0, 2000), now(), id).run();
  return Number(res?.meta?.changes || 0) > 0;
}

// Settings > Queued operations: the refresh icon clears the finished rows it is showing. 'done' AND 'failed' go: a failed op is
// never retried (claimOps only picks pending / stale running rows), so its row is only a record, and it used to stay until
// OPS_KEEP_S expired it (2026-11-14: two 409 rows stayed for good). Waiting / running rows never go.
// With `ids`, only those rows go, so a failure that arrived after the list was drawn is not deleted unseen; without `ids`
// (an older page) only 'done' goes, as before.
const OPS_CLEAR_MAX_IDS = 90;   // D1 allows 100 bound parameters per statement; the page lists at most 50 rows

export async function clearDoneOps(env, ids = null) {
  await ensureOpsTable(env);
  if (Array.isArray(ids)) {
    const wanted = ids.map(String).filter(Boolean).slice(0, OPS_CLEAR_MAX_IDS);
    if (wanted.length === 0) return 0;
    const marks = wanted.map(() => '?').join(', ');
    const res = await env.DB.prepare(
      `DELETE FROM pending_ops WHERE status IN ('done', 'failed') AND id IN (${marks})`
    ).bind(...wanted).run();
    return Number(res?.meta?.changes || 0);
  }
  const res = await env.DB.prepare("DELETE FROM pending_ops WHERE status = 'done'").run();
  return Number(res?.meta?.changes || 0);
}

// Settings > Queued operations > Cancel: only what the PC has not claimed yet; a running one cannot be called back.
export async function cancelOps(env, ids) {
  await ensureOpsTable(env);
  const wanted = (Array.isArray(ids) ? ids : []).map(String).filter(Boolean).slice(0, OPS_CLEAR_MAX_IDS);
  if (wanted.length === 0) return 0;
  const marks = wanted.map(() => '?').join(', ');
  const res = await env.DB.prepare(`DELETE FROM pending_ops WHERE status = 'pending' AND id IN (${marks})`).bind(...wanted).run();
  return Number(res?.meta?.changes || 0);
}

export async function listOps(env, status = '', limit = 50) {
  await ensureOpsTable(env);
  const cap = Math.max(1, Math.min(Number(limit) || 50, 200));
  // `body` so the list can say what each row is about (the link, or the ids and titles); a large one (a chapter edit) is left out.
  const base = "SELECT id, method, path, status, result, created_at, updated_at, attempts, CASE WHEN length(body) <= 4000 THEN body ELSE '' END AS body FROM pending_ops";
  const stmt = status
    ? env.DB.prepare(`${base} WHERE status = ? ORDER BY created_at DESC LIMIT ?`).bind(status, cap)
    : env.DB.prepare(`${base} ORDER BY created_at DESC LIMIT ?`).bind(cap);
  const res = await stmt.all();
  return res.results || [];
}

// GET /api/files/output body. Incident 2026-10-12: every list request answered
// `error code: 1102` (Worker resource limit) because getBooks() read ALL rows
// (~5MB) from D1 and JSON.parse'd each on every call, even for one 100-row
// page. With no search/tag/fandom filter the answer is just "this page of
// rows", and each row is ALREADY stored as JSON text, so read only the page and
// splice the stored strings into the response without parsing them. A filtered
// request still needs the rows' contents, so it keeps the full scan.
//
// A later page is asked for by `after`, the previous page's `next` ("updated_at:id" of its last row): the index is
// entered at that row, so the page reads only its own rows. OFFSET reads every row it skips (~56k per walk of 10k books).
const PAGE_COLUMNS = 'SELECT id, updated_at, data FROM books';

function parseCursor(after) {
  const m = /^(\d+):([\s\S]+)$/.exec(after || '');
  return m ? { at: Number(m[1]), id: m[2] } : null;
}

// Two queries: one joined by OR would also step over every earlier row sharing the cursor's second.
async function rowsAfter(env, { at, id }, count) {
  const same = await env.DB.prepare(`${PAGE_COLUMNS} WHERE updated_at = ? AND id > ? ORDER BY id LIMIT ?`)
    .bind(at, id, count).all();
  const rows = same.results || [];
  if (rows.length >= count) return rows;
  const older = await env.DB.prepare(`${PAGE_COLUMNS} WHERE updated_at < ? ORDER BY updated_at DESC, id LIMIT ?`)
    .bind(at, count - rows.length).all();
  return rows.concat(older.results || []);
}

export async function listBooksResponse(env, { q = '', tag = '', fandom = '', mode = 'all', offset = 0, limit = 200, after = '' }) {
  const filtered = Boolean(q) || (Boolean(tag) && tag.toLowerCase() !== 'all') || Boolean(fandom);
  if (filtered) {
    const books = await getBooks(env, q, tag, fandom, mode);
    const page = books.slice(offset, offset + limit);
    return json({ items: page, total: books.length, hasMore: (offset + limit) < books.length, offset, limit });
  }
  // limit + 1 rows give hasMore; the total comes with the first page only, null on later pages.
  const page = () => env.DB.prepare(`${PAGE_COLUMNS} ORDER BY updated_at DESC, id LIMIT ? OFFSET ?`).bind(limit + 1, offset);
  const cursor = parseCursor(after);
  let total = null;
  let fetched;
  if (cursor) {
    fetched = await rowsAfter(env, cursor, limit + 1);
  } else if (offset === 0) {
    const read = await readWithBookStats(env, [page()]);
    total = read.count;
    fetched = read.results[0].results || [];
  } else {
    fetched = (await page().all()).results || [];
  }
  const hasMore = fetched.length > limit;
  const taken = fetched.slice(0, limit);
  const last = taken[taken.length - 1];
  const next = hasMore && last ? `${last.updated_at}:${last.id}` : null;
  const items = taken
    .map(r => r.data)
    .filter(d => typeof d === 'string' && d.startsWith('{') && d.endsWith('}'));
  return new Response(
    `{"items":[${items.join(',')}],"total":${total},"hasMore":${hasMore},"offset":${offset},"limit":${limit},"next":${JSON.stringify(next)}}`,
    { status: 200, headers: { ...JSON_HEADERS, ...CORS_HEADERS } },
  );
}

const DELTA_MAX = 1500;   // rows one /api/library/delta answer may carry

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname;
    const method = request.method.toUpperCase();

    if (method === 'OPTIONS') {
      return new Response(null, { status: 204, headers: CORS_HEADERS });
    }

    const accessJwt = request.headers.get('Cf-Access-Jwt-Assertion');
    if (accessJwt && await verifyAccessJwt(accessJwt, { teamDomain: env.ACCESS_TEAM_DOMAIN, aud: env.ACCESS_AUD })) {
      accessVerified.add(request);
    }

    // ── /api/tts: the online read-aloud voice ─────────────────────────────────
    if (path === '/api/tts' && method === 'POST') {
      const authErr = requireWriteAuth(request, env);
      if (authErr) return authErr;
      return handleTts(request, env, ctx);
    }

    // ── /reader/api/state ─────────────────────────────────────────────────────
    if (path === '/reader/api/state') {
      if (method === 'GET') {
        const state = await getState(env);
        // Notes page loads highlights/notes/memos from state.annotations on
        // the bulk library refresh (see getAllAnnotationsGrouped). The blob
        // no longer stores them, so merge from the annotations table here.
        state.annotations = await getAllAnnotationsGrouped(env);
        return json(state);
      }
      if (method === 'POST') {
        const authErr = requireWriteAuth(request, env);
        if (authErr) return authErr;
        const data = await request.json().catch(() => ({}));
        return json(await saveState(env, data));
      }
    }

    // ── /api/progress/:book_id ────────────────────────────────────────────────
    if (path.startsWith('/api/progress/') && path.length > 14) {
      const bookId = decodeURIComponent(path.slice(14));
      const state = await getState(env);
      if (method === 'GET') {
        const read = state.readChapters?.[bookId] || [];
        return json({ book_id: bookId, read_chapters: read, read_count: read.length });
      }
      if (method === 'POST') {
        const authErr = requireWriteAuth(request, env);
        if (authErr) return authErr;
        const data = await request.json().catch(() => ({}));
        const chapter = Number(data.chapter ?? -1);
        if (!state.readChapters) state.readChapters = {};
        if (!state.readChapters[bookId]) state.readChapters[bookId] = [];
        if (chapter >= 0 && !state.readChapters[bookId].includes(chapter)) {
          state.readChapters[bookId].push(chapter);
        }
        if (data.chapter !== undefined) state.current = { book_id: bookId, chapter };
        const saved = await saveState(env, state);
        return json({ book_id: bookId, read_chapters: saved.readChapters?.[bookId] || [] });
      }
    }

    // ── /api/annotations/:book_id ─────────────────────────────────────────────
    // Backed by the annotations table (see schema.sql), not the reader_state
    // blob — the blob's old `annotations` field is legacy and no longer read
    // or written here. deleted=1 is a real tombstone, not a hard row delete,
    // so future incremental sync (updated_at > since) can tell "deleted"
    // apart from "never existed" instead of resurrecting on merge.
    if (path.startsWith('/api/annotations/') && path.length > 17) {
      const bookId = decodeURIComponent(path.slice(17));

      if (method === 'GET') return json(await getAnnotationsForBook(env, bookId));

      const authErr = requireWriteAuth(request, env);
      if (authErr) return authErr;

      if (method === 'POST') {
        const data = await request.json().catch(() => ({}));
        const kind = data.kind || '';
        if (!['bookmarks', 'highlights', 'notes'].includes(kind)) return err('invalid kind');
        const entry = { ...(data.entry || {}), id: data.entry?.id || crypto.randomUUID().slice(0, 12) };
        await env.DB.prepare(
          'INSERT OR REPLACE INTO annotations (id, book_id, kind, entry, deleted, updated_at) VALUES (?, ?, ?, ?, 0, ?)'
        ).bind(entry.id, bookId, kind, JSON.stringify(entry), now()).run();
        return json(await getAnnotationsForBook(env, bookId));
      }

      if (method === 'DELETE') {
        const data = await request.json().catch(() => ({}));
        const kind = data.kind || '';
        const itemId = String(data.id || '');
        if (itemId && ['bookmarks', 'highlights', 'notes'].includes(kind)) {
          await env.DB.prepare(
            'UPDATE annotations SET deleted = 1, updated_at = ? WHERE id = ? AND kind = ? AND book_id = ?'
          ).bind(now(), itemId, kind, bookId).run();
        }
        return json(await getAnnotationsForBook(env, bookId));
      }
    }

    // ── /reader/api/book — 책 메타 + 챕터 본문 ─────────────────────────────
    // 우선순위: R2 캐시 → LOCAL_ORIGIN 프록시 → D1 메타 + offline:true
    // ?refresh=1 : R2 캐시 무시하고 로컬에서 재조회 후 R2 갱신
    if (path === '/reader/api/book' && method === 'GET') {
      const bookId = url.searchParams.get('id') || '';
      if (!bookId) return err('id required');
      const forceRefresh = url.searchParams.get('refresh') === '1';
      const r2Key = `books/${bookId}.json`;

      // 1. R2 캐시 확인 (refresh 강제 시 건너뜀)
      if (env.R2 && !forceRefresh) {
        try {
          const cached = await env.R2.get(r2Key);
          if (cached) {
            const body = await cached.text();
            return new Response(body, { status: 200, headers: { ...JSON_HEADERS, ...CORS_HEADERS } });
          }
        } catch (_) {
          // R2 read error — fall through to proxy
        }
      }

      // 2. LOCAL_ORIGIN 프록시 시도 — 성공 시 R2에 백그라운드 캐시
      if (env.LOCAL_ORIGIN) {
        try {
          const proxyUrl = `${env.LOCAL_ORIGIN}/api/book?id=${encodeURIComponent(bookId)}`;
          const headers = { 'Content-Type': 'application/json' };
          if (env.SYNC_TOKEN) headers['Authorization'] = `Bearer ${env.SYNC_TOKEN}`;
          const resp = await fetch(proxyUrl, {
            headers,
            signal: AbortSignal.timeout(12000),
          });
          if (resp.ok) {
            const body = await resp.text();
            // R2에 백그라운드 저장 (랩탑 꺼진 후 재독 지원)
            // ctx.waitUntil(): 응답 반환 후에도 Worker가 이 Promise를 완료할 때까지 살아있음.
            // waitUntil 없이 .catch(()=>{}) 만 쓰면 응답 직후 Worker가 종료되면 쓰기가 날아감.
            if (env.R2) {
              ctx.waitUntil(
                env.R2.put(r2Key, body, {
                  httpMetadata: { contentType: 'application/json; charset=utf-8' },
                }).catch(() => {})
              );
            }
            return new Response(body, { status: 200, headers: { ...JSON_HEADERS, ...CORS_HEADERS } });
          }
        } catch (_) {
          // proxy failed — fall through to D1 fallback
        }
      }

      // 3. D1 메타 + offline:true (본문 미캐시 + 로컬 꺼짐)
      const row = await env.DB.prepare('SELECT data FROM books WHERE id = ?').bind(bookId).first();
      if (!row) return err('book not found', 404);
      let book = {};
      try { book = JSON.parse(row.data); } catch {}
      return json({ book, chapters: [], offline: true });
    }

    // ── /api/r2/push-book — app.py에서 책 본문을 R2에 직접 업로드 ────────────
    // POST { id: string, data: object }
    if (path === '/api/r2/push-book' && method === 'POST') {
      const authErr = requireWriteAuth(request, env);
      if (authErr) return authErr;
      if (!env.R2) return err('R2 not configured');
      const data = await request.json().catch(() => ({}));
      const bookId = String(data.id || '').trim();
      if (!bookId) return err('id required');
      if (!data.data) return err('data required');
      const body = JSON.stringify(data.data);
      await env.R2.put(`books/${bookId}.json`, body, {
        httpMetadata: { contentType: 'application/json; charset=utf-8' },
      });
      return json({ ok: true, id: bookId });
    }

    // ── /api/r2/purge — R2 캐시 삭제 (재크롤 후 호출) ──────────────────────
    // POST { id: "책 파일명" }  또는  POST { all: true }
    if (path === '/api/r2/purge' && method === 'POST') {
      const authErr = requireWriteAuth(request, env);
      if (authErr) return authErr;
      if (!env.R2) return err('R2 not configured');
      const data = await request.json().catch(() => ({}));

      if (data.all) {
        // Paginate through all R2 objects — list() returns max 1000 per call.
        let cursor;
        let totalDeleted = 0;
        do {
          const listed = await env.R2.list({ prefix: 'books/', limit: 1000, cursor });
          const keys = (listed.objects || []).map(o => o.key);
          if (keys.length > 0) {
            await Promise.all(keys.map(k => env.R2.delete(k)));
            totalDeleted += keys.length;
          }
          cursor = listed.truncated ? listed.cursor : null;
        } while (cursor);
        return json({ ok: true, deleted: totalDeleted });
      }

      const bookId = data.id || '';
      if (!bookId) return err('id or all required');
      await env.R2.delete(`books/${bookId}.json`);
      return json({ ok: true, deleted: bookId });
    }

    // ── /api/r2/list-ids — R2에 캐시된 book_id 목록 반환 ────────────────────
    // push_all_books_to_r2가 이미 업로드된 책을 건너뛰는 데 사용.
    if (path === '/api/r2/list-ids' && method === 'GET') {
      if (!authOk(request, env)) return err('unauthorized', 401);
      if (!env.R2) return json({ ids: [] });
      const ids = [];
      let cursor;
      do {
        const listed = await env.R2.list({ prefix: 'books/', limit: 1000, cursor });
        for (const obj of listed.objects || []) {
          // "books/{id}.json" → "{id}"
          const id = obj.key.slice('books/'.length, -'.json'.length);
          if (id) ids.push(id);
        }
        cursor = listed.truncated ? listed.cursor : null;
      } while (cursor);
      return json({ ids });
    }

    // ── /api/library/version ──────────────────────────────────────────────────
    // Changes whenever a row is added, removed or rewritten (the app keeps the list on the device and asks this before it
    // downloads the whole list again). Costs two rows, see readWithBookStats.
    if (path === '/api/library/version' && method === 'GET') {
      const { version } = await readWithBookStats(env);
      return json({ version });
    }

    // ── /api/library/delta, /api/library/ids ──────────────────────────────────
    // What changed since a list the device already holds: the rows written at/after `since` (the MAX(updated_at) of the
    // version it holds; `>=` because one sync pass writes many rows in the same second), newest first, plus the version
    // read in the SAME batch so the rows and the version cannot disagree. More than DELTA_MAX rows: `tooMany`, the
    // device walks the whole list instead. Removed books are not listed here (see below).
    if (path === '/api/library/delta' && method === 'GET') {
      const since = Number(url.searchParams.get('since') || 0);
      if (!(since > 0)) return err('since required');
      const { version, results: [rows] } = await readWithBookStats(env, [
        env.DB.prepare('SELECT data FROM books WHERE updated_at >= ? ORDER BY updated_at DESC, id LIMIT ?').bind(since, DELTA_MAX + 1),
      ]);
      const fetched = rows.results || [];
      if (fetched.length > DELTA_MAX) return json({ version, tooMany: true, changed: [] });
      const items = fetched.map(r => r.data).filter(d => typeof d === 'string' && d.startsWith('{') && d.endsWith('}'));
      return new Response(`{"version":"${version}","tooMany":false,"changed":[${items.join(',')}]}`,
        { status: 200, headers: { ...JSON_HEADERS, ...CORS_HEADERS } });
    }
    // Every book id: the device asks this only when its count says a book was removed (count_now = count_held + new - removed).
    if (path === '/api/library/ids' && method === 'GET') {
      const rows = await env.DB.prepare('SELECT id FROM books').all();
      return json({ ids: (rows.results || []).map(r => r.id) });
    }

    // ── /api/files/output ─────────────────────────────────────────────────────
    if (path === '/api/files/output' && method === 'GET') {
      const q = url.searchParams.get('q') || '';
      const tag = url.searchParams.get('tag') || '';
      const fandom = url.searchParams.get('fandom') || '';
      const offset = Number(url.searchParams.get('offset') || 0);
      const limit = Number(url.searchParams.get('limit') || 200);
      const mode = url.searchParams.get('mode') || 'all';
      const after = url.searchParams.get('after') || '';
      return listBooksResponse(env, { q, tag, fandom, mode, offset, limit, after });
    }

    // ── /api/sync-status — the PC's last sync, kept here so Settings can show it while the PC is off ──
    if (path === '/api/sync-status' && method === 'GET') {
      if (!authOk(request, env)) return err('unauthorized', 401);
      await env.DB.prepare('CREATE TABLE IF NOT EXISTS sync_meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)').run();
      const row = await env.DB.prepare("SELECT v FROM sync_meta WHERE k = 'last_sync'").first();
      let sync = null;
      try { sync = row ? JSON.parse(row.v) : null; } catch { /* unreadable row = no record */ }
      return json({ sync });
    }
    if (path === '/api/sync-status' && method === 'POST') {
      const authErr = requireWriteAuth(request, env);
      if (authErr) return authErr;
      const d = await request.json().catch(() => ({}));
      const sync = {
        last_sync_at: Number(d.last_sync_at) || null,
        last_ok: typeof d.last_ok === 'boolean' ? d.last_ok : null,
        last_reason: typeof d.last_reason === 'string' ? d.last_reason.slice(0, 200) : null,
        consecutive_failures: Number(d.consecutive_failures) || 0,
      };
      await env.DB.prepare('CREATE TABLE IF NOT EXISTS sync_meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)').run();
      await env.DB.prepare("INSERT OR REPLACE INTO sync_meta (k, v) VALUES ('last_sync', ?)").bind(JSON.stringify(sync)).run();
      return json({ ok: true });
    }

    // ── /api/ops — command queue for the PC (see QUEUEABLE_OPS) ───────────────
    if (path === '/api/ops' && method === 'GET') {
      if (!authOk(request, env)) return err('unauthorized', 401);
      const items = await listOps(env, url.searchParams.get('status') || '', Number(url.searchParams.get('limit') || 50));
      return json({ items });
    }
    if (path === '/api/ops/clear-done' && method === 'POST') {
      const authErr = requireWriteAuth(request, env);
      if (authErr) return authErr;
      const data = await request.json().catch(() => ({}));
      return json({ ok: true, deleted: await clearDoneOps(env, Array.isArray(data?.ids) ? data.ids : null) });
    }
    if (path === '/api/ops/cancel' && method === 'POST') {
      const authErr = requireWriteAuth(request, env);
      if (authErr) return authErr;
      const data = await request.json().catch(() => ({}));
      return json({ ok: true, deleted: await cancelOps(env, data?.ids) });
    }
    if (path === '/api/ops/claim' && method === 'POST') {
      const authErr = requireWriteAuth(request, env);
      if (authErr) return authErr;
      const data = await request.json().catch(() => ({}));
      return json({ ops: await claimOps(env, data.limit) });
    }
    if (path === '/api/ops/complete' && method === 'POST') {
      const authErr = requireWriteAuth(request, env);
      if (authErr) return authErr;
      const data = await request.json().catch(() => ({}));
      if (!data.id) return err('id required');
      return json({ ok: await completeOp(env, String(data.id), data.status, data.result || '') });
    }

    // ── /api/book/meta — 프론트엔드 편집 (PATCH) ─────────────────────────────
    if (path === '/api/book/meta' && method === 'PATCH') {
      const authErr = requireWriteAuth(request, env);
      if (authErr) return authErr;
      const data = await request.json().catch(() => ({}));
      const bookId = data.id || '';
      if (!bookId) return err('id required');

      // D1 books 테이블에서 현재 데이터 읽기
      const row = await env.DB.prepare('SELECT data FROM books WHERE id = ?').bind(bookId).first();
      if (!row) return err('book not found', 404);
      let bookData = {};
      try { bookData = JSON.parse(row.data); } catch {}

      // 변경 적용 — Admin의 MetaForm이 보내는 10개 필드 전부 반영한다.
      // 이전에는 title/author/tags 3개만 적용되고 나머지는 조용히 버려져,
      // "저장됨" 응답은 오지만 실제로는 저장되지 않는 필드가 있었다.
      if (data.title       !== undefined) bookData.title       = data.title;
      if (data.author      !== undefined) bookData.author      = data.author;
      if (Array.isArray(data.tags))        bookData.tags        = data.tags;
      if (data.subtitle    !== undefined) bookData.subtitle    = data.subtitle;
      if (data.adult       !== undefined) bookData.adult       = !!data.adult;
      if (data.memo        !== undefined) bookData.memo        = data.memo;
      if (data.view_count  !== undefined) bookData.view_count  = data.view_count;
      if (data.date        !== undefined) bookData.date        = data.date;
      if (data.source      !== undefined) bookData.source      = data.source;

      await env.DB.prepare(UPSERT_BOOK_SQL)
        .bind(bookId, JSON.stringify(bookData), now()).run();

      // meta_edits에도 기록 (app.py 재연결 시 파일에 적용) — 위와 동일한 10개 필드.
      const metaStmts = [];
      for (const field of [
        'title', 'author', 'fandom', 'pairing', 'tags',
        'subtitle', 'adult', 'memo', 'view_count', 'date', 'source',
      ]) {
        if (field in data) {
          metaStmts.push(
            env.DB.prepare(
              'INSERT OR REPLACE INTO meta_edits (book_id, field, value, updated_at, applied) VALUES (?, ?, ?, ?, 0)'
            ).bind(bookId, field, JSON.stringify(data[field]), now())
          );
        }
      }
      if (metaStmts.length > 0) await env.DB.batch(metaStmts);

      return json({ ok: true, newId: bookId });
    }

    // ── /api/overrides/:book_id — rating/starred/memo/comments (PATCH only) ─
    // Mirrors /api/book/meta's dual-write pattern so an edit made while
    // app.py is offline isn't silently lost: bookData is updated immediately
    // (visible in the library list on any device right away) AND queued into
    // meta_edits, which _apply_meta_edits() (cloudflare_sync.py) already
    // applies generically via core.overrides.save_override() on the next
    // startup_pull() -- save_override() whitelists these fields
    // (core/overrides.py::ALLOWED_KEYS) and turns a legacy `memo` into one comment.
    // `comments` (the series' comment LIST) is also copied onto the other D1 rows
    // of the same series right here, since the PC may be off.
    // Scoped to exactly the 4 fields the app's apiPatchOverride() (data/
    // annotationClient.ts) actually sends from the reader; other overrides
    // fields (highlights/notes/tags/text_patch/etc.) already have their own
    // dedicated D1-backed paths (/api/annotations/, /api/book/meta) and are
    // deliberately not accepted here.
    if (path.startsWith('/api/overrides/') && path.length > 15) {
      const bookId = decodeURIComponent(path.slice(15));

      if (method === 'PATCH') {
        const authErr = requireWriteAuth(request, env);
        if (authErr) return authErr;
        const data = await request.json().catch(() => ({}));

        const row = await env.DB.prepare('SELECT data FROM books WHERE id = ?').bind(bookId).first();
        if (!row) return err('book not found', 404);
        let bookData = {};
        try { bookData = JSON.parse(row.data); } catch {}

        if (data.rating     !== undefined) bookData.rating     = data.rating;
        if (data.bookmarked !== undefined) bookData.bookmarked = !!data.bookmarked;
        if (data.memo       !== undefined) bookData.memo       = data.memo;
        // The series' comments (a LIST, user 2026-10-23): the whole list, null when the body sent none (or not a list).
        const comments = cleanComments(data.comments);
        if (comments) bookData.comments = comments;

        await env.DB.prepare(UPSERT_BOOK_SQL)
          .bind(bookId, JSON.stringify(bookData), now()).run();
        if (comments && bookData.seriesId) await copyCommentsToSeries(env, bookData.seriesId, bookId, comments);

        const metaStmts = [];
        const queueEdit = (field, value) => metaStmts.push(
          env.DB.prepare(
            'INSERT OR REPLACE INTO meta_edits (book_id, field, value, updated_at, applied) VALUES (?, ?, ?, ?, 0)'
          ).bind(bookId, field, JSON.stringify(value), now())
        );
        for (const field of ['rating', 'bookmarked', 'memo']) {
          if (field in data) queueEdit(field, data[field]);
        }
        if (comments) queueEdit('comments', comments);       // the PC re-normalizes it and writes every file of the series
        if (metaStmts.length > 0) await env.DB.batch(metaStmts);

        return json({ ok: true });
      }
    }

    // ── /api/d1/pending — app.py가 시작할 때 pending 항목 가져오기 ─────────────
    if (path === '/api/d1/pending' && method === 'GET') {
      if (!authOk(request, env)) return err('unauthorized', 401);
      // ?annotations_since=<epoch>: only annotation rows changed at/after it (the PC's periodic pull passes the
      // newest updated_at it has seen). Without it: every row, as app.py's startup pull always got them.
      const annSince = Number(url.searchParams.get('annotations_since') || 0);
      const annStmt = annSince > 0
        ? env.DB.prepare('SELECT id, book_id, kind, entry, deleted, updated_at FROM annotations WHERE updated_at >= ?').bind(annSince)
        : env.DB.prepare('SELECT id, book_id, kind, entry, deleted, updated_at FROM annotations');
      const [queueRows, metaRows, stateRow, annRows] = await Promise.all([
        env.DB.prepare("SELECT id, url FROM crawl_queue WHERE status = 'pending'").all(),
        env.DB.prepare("SELECT book_id, field, value FROM meta_edits WHERE applied = 0").all(),
        env.DB.prepare("SELECT value FROM reader_state WHERE key = 'global'").first(),
        annStmt.all(),
      ]);
      return json({
        queue: queueRows.results || [],
        meta_edits: metaRows.results || [],
        state: stateRow ? JSON.parse(stateRow.value) : null,
        annotations: annRows.results || [],
      });
    }

    // ── /api/d1/sync — app.py가 D1에 push / 상태 업데이트 ───────────────────
    if (path === '/api/d1/sync' && method === 'POST') {
      if (!authOk(request, env)) return err('unauthorized', 401);
      const data = await request.json().catch(() => ({}));

      // 1. 큐 picked_up 처리 (links.txt에 추가됨, 아직 크롤링 전)
      if (Array.isArray(data.mark_queue_picked_up)) {
        for (const id of data.mark_queue_picked_up) {
          await env.DB.prepare("UPDATE crawl_queue SET status = 'picked_up' WHERE id = ?").bind(id).run();
        }
      }
      // 큐 done 처리 (크롤링 성공 후 호출)
      if (Array.isArray(data.mark_queue_done)) {
        for (const id of data.mark_queue_done) {
          await env.DB.prepare("UPDATE crawl_queue SET status = 'done' WHERE id = ?").bind(id).run();
        }
      }

      // 2. meta_edits 적용 완료 처리
      if (Array.isArray(data.mark_meta_applied)) {
        for (const { book_id, field } of data.mark_meta_applied) {
          await env.DB.prepare("UPDATE meta_edits SET applied = 1 WHERE book_id = ? AND field = ?")
            .bind(book_id, field).run();
        }
      }

      // Auto-cleanup: remove stale done/applied entries older than 30 days
      const cutoff = now() - (30 * 24 * 60 * 60);
      await env.DB.batch([
        env.DB.prepare("DELETE FROM crawl_queue WHERE status = 'done' AND added_at < ?").bind(cutoff),
        env.DB.prepare("DELETE FROM meta_edits WHERE applied = 1 AND updated_at < ?").bind(cutoff),
      ]);

      // 3. 책 목록 업데이트
      // push_books()가 라이브러리 전체를 한 번에 안 보내고 청크로 나눠 여러 번
      // 호출한다(Worker 실행시간 제한 때문에 큰 라이브러리가 한 요청에서 부분
      // 실패한 사례 있음 — DEVLOG [Sync P1] 참고) — 이 블록은 upsert만 한다.
      if (Array.isArray(data.books) && data.books.length > 0) {
        const CHUNK = 100;
        const stmts = data.books.map(b =>
          env.DB.prepare(UPSERT_BOOK_SQL)
            .bind(b.id || b.name, JSON.stringify(b), now())
        );
        for (let i = 0; i < stmts.length; i += CHUNK) {
          await env.DB.batch(stmts.slice(i, i + CHUNK));
        }
      }

      // 3.5 책 목록 정리 — push_books()의 마지막 호출에서 "이번에 보낸 전체
      // id 목록"으로 한 번만 온다. 빈 배열이면 아무것도 안 지운다(클라이언트도
      // 빈 목록은 절대 안 보내지만, Worker 쪽에서도 한 번 더 방어).
      if (Array.isArray(data.prune_books_not_in) && data.prune_books_not_in.length > 0) {
        const CHUNK = 100;
        const keepIds = new Set(data.prune_books_not_in);
        const existing = await env.DB.prepare('SELECT id FROM books').all();
        const toDelete = (existing.results || []).map(r => r.id).filter(id => !keepIds.has(id));
        if (toDelete.length > 0) {
          const delStmts = toDelete.map(id => env.DB.prepare('DELETE FROM books WHERE id = ?').bind(id));
          for (let i = 0; i < delStmts.length; i += CHUNK) {
            await env.DB.batch(delStmts.slice(i, i + CHUNK));
          }
        }
      }

      // 4. 로컬 state push (app.py state → D1, merged with what the phone saved: mergePcState)
      if (data.state && typeof data.state === 'object') {
        const merged = mergePcState(await getState(env), data.state);
        await env.DB.prepare(
          'INSERT OR REPLACE INTO reader_state (key, value, updated_at) VALUES (?, ?, ?)'
        ).bind('global', JSON.stringify(merged), now()).run();
      }

      // 5. merge-suggestion snapshot (PC -> D1), see saveSeriesSuggestions
      if (data.series_suggestions !== undefined) {
        if (!(await saveSeriesSuggestions(env, data.series_suggestions))) return err('invalid or too large series_suggestions', 400);
      }

      // 6. series list + series details (PC -> D1), see saveSeriesSnapshot. The reply says it was stored: a Worker that
      // predates this key answers {ok:true} without it, and the PC must not take that for an accepted snapshot.
      let seriesStored = false;
      if (data.series_snapshot !== undefined) {
        if (!(await saveSeriesSnapshot(env, data.series_snapshot))) return err('invalid or too large series_snapshot', 400);
        seriesStored = true;
      }

      return json(seriesStored ? { ok: true, series_snapshot: true } : { ok: true });
    }

    // ── /api/r2/push-image — app.py가 로컬 이미지를 R2에 업로드 ─────────────
    // POST { file_id, filename, scope, data_b64, content_type }
    if (path === '/api/r2/push-image' && method === 'POST') {
      const authErr = requireWriteAuth(request, env);
      if (authErr) return authErr;
      if (!env.R2) return err('R2 not configured');
      const data = await request.json().catch(() => ({}));
      const { file_id, filename, data_b64, content_type } = data;
      if (!file_id || !filename || !data_b64) return err('file_id, filename, data_b64 required');
      const safeFileId = cleanR2PathPart(file_id);
      const safeFilename = cleanR2PathPart(filename);
      if (!safeFileId || !safeFilename) return err('invalid image path');
      // Decode straight into ONE Uint8Array. Uint8Array.from(atob(b64), fn) builds an intermediate
      // array with a slot per byte (~8 bytes each): a 14 MB GIF needed ~110 MB extra and blew the
      // 128 MB Worker limit -> HTTP 503 on every sync pass (2026-10-14).
      const bin = atob(data_b64);
      const binary = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) binary[i] = bin.charCodeAt(i);
      const scope = data.scope === 'raw' ? 'raw' : data.scope === 'custom' ? 'custom' : 'library';
      // 'custom' = a picture the user set by hand (series cover / author picture); file_id is its kind.
      const r2Key = scope === 'raw'
        ? `raw-images/${safeFilename}`
        : scope === 'custom'
          ? `custom-images/${safeFileId}/${safeFilename}`
          : `images/${safeFileId}/${safeFilename}`;
      await env.R2.put(r2Key, binary, {
        httpMetadata: { contentType: content_type || 'image/jpeg' },
      });
      return json({ ok: true, key: r2Key });
    }

    // ── /api/custom-image/:kind/:filename — a picture the user set by hand: R2 first, else the PC (same URL on both) ──
    // The name carries the content hash, so a copy can be cached for good.
    const customImg = path.match(/^\/api\/custom-image\/(series|author)\/([0-9a-f]{12}-[0-9a-f]{10}\.webp)$/);
    if (customImg && method === 'GET') {
      if (env.R2) {
        const media = await getR2Media(env, request, `custom-images/${customImg[1]}/${customImg[2]}`);
        if (media) return media;
      }
      if (!env.LOCAL_ORIGIN) return new Response('Image not found', { status: 404, headers: CORS_HEADERS });
    }

    // ── /api/library/:file_id/images/:filename — R2 먼저, 없으면 LOCAL_ORIGIN ──
    // R2에 이미지가 있으면 터널 없이도 서빙. 없으면 기존 LOCAL_ORIGIN 프록시로 fallback.
    const imgMatch = path.match(/^\/api\/library\/([^/]+)\/images\/(.+)$/);
    if (imgMatch && method === 'GET') {
      if (env.R2) {
        const fileId = decodeURIComponent(imgMatch[1]);
        const filename = decodeURIComponent(imgMatch[2]);
        const safeFileId = cleanR2PathPart(fileId);
        const safeFilename = cleanR2PathPart(filename);
        // Thread books keep their media under raw-images/ (same rule as api/books.py serve_library_image).
        const r2Key = fileId.startsWith('threads:')
          ? `raw-images/${safeFilename}`
          : `images/${safeFileId}/${safeFilename}`;
        const media = await getR2Media(env, request, r2Key);
        if (media) return media;
      }
      // R2에 없고 LOCAL_ORIGIN도 없으면 404 즉시 반환 (502 방지)
      if (!env.LOCAL_ORIGIN) return new Response('Image not found', { status: 404, headers: CORS_HEADERS });
      // LOCAL_ORIGIN이 있으면 아래 catchall이 프록시 처리
    }

    // ── /api/proxy/image — CDN 이미지 직접 fetch (LOCAL_ORIGIN 없이도 동작) ────
    // postype/joara CDN 이미지를 Worker에서 직접 가져와 CORS 문제 없이 서빙.
    // 로컬 파일 이미지(library/ 폴더)는 LOCAL_ORIGIN이 있어야 서빙 가능.
    const rawImgMatch = path.match(/^\/api\/files\/raw\/images\/(.+)$/);
    if (rawImgMatch && method === 'GET') {
      if (env.R2) {
        const filename = decodeURIComponent(rawImgMatch[1]);
        const safeFilename = cleanR2PathPart(filename);
        if (safeFilename) {
          const media = await getR2Media(env, request, `raw-images/${safeFilename}`);
          if (media) return media;
        }
      }
    }

    if (path === '/api/proxy/image' && method === 'GET') {
      const imgUrl = url.searchParams.get('url') || '';
      if (!imgUrl.startsWith('https://') || !isAllowedProxyDomain(imgUrl)) {
        // Not a CDN URL or not on allowlist — fall through to LOCAL_ORIGIN proxy below
      } else {
        try {
          const imgResp = await fetch(imgUrl, {
            headers: {
              'Referer': imageProxyReferer(imgUrl),
              'User-Agent': 'Mozilla/5.0',
              'Accept': 'image/avif,image/webp,image/apng,image/*,*/*;q=0.8',
            },
            signal: AbortSignal.timeout(10000),
          });
          const ct = imgResp.headers.get('Content-Type') || 'image/jpeg';
          return new Response(imgResp.body, {
            status: imgResp.status,
            headers: { 'Content-Type': ct, 'Cache-Control': 'public, max-age=86400', ...CORS_HEADERS },
          });
        } catch {
          return new Response(null, { status: 502, headers: CORS_HEADERS });
        }
      }
    }

    // ── 미처리 /api/ 경로 — LOCAL_ORIGIN 프록시 시도 → (허용된 쓰기는 큐) → 503 ──
    // Merge inbox list: the PC when reachable (live), otherwise the snapshot its last sync pushed.
    if (path === '/api/series/suggestions' && method === 'GET') {
      if (!authOk(request, env)) return err('unauthorized', 401);
      if (env.LOCAL_ORIGIN) {
        try {
          const headers = env.SYNC_TOKEN ? { Authorization: `Bearer ${env.SYNC_TOKEN}` } : {};
          const resp = await fetch(`${env.LOCAL_ORIGIN}${path}${url.search}`, { headers, signal: AbortSignal.timeout(15000) });
          if (resp.ok) return new Response(resp.body, { status: resp.status, headers: { ...CORS_HEADERS, 'Content-Type': 'application/json' } });
        } catch (_) { /* PC unreachable: fall back to the snapshot */ }
      }
      const snap = await loadSeriesSuggestions(env);
      if (snap) return json(snap);
      return json({ error: 'offline', message: 'No suggestion snapshot yet: run sync-mobile or sync-watch on the PC' }, 503);
    }

    // Series list / one series: the PC when it answers, otherwise the copy its last sync pushed (saveSeriesSnapshot). A 404 from
    // a reachable PC is passed on as it is: that series really does not exist.
    if ((path === '/api/series/list' || path === '/api/series/detail') && method === 'GET') {
      if (env.LOCAL_ORIGIN) {
        try {
          const headers = env.SYNC_TOKEN ? { Authorization: `Bearer ${env.SYNC_TOKEN}` } : {};
          const resp = await fetch(`${env.LOCAL_ORIGIN}${path}${url.search}`, { headers, signal: AbortSignal.timeout(15000) });
          if (resp.ok || resp.status === 404) return new Response(resp.body, { status: resp.status, headers: { ...CORS_HEADERS, 'Content-Type': 'application/json' } });
        } catch (_) { /* PC unreachable: fall back to the snapshot */ }
      }
      // The live proxy above is open like every other GET; the stored copy is only given to an authenticated caller.
      if (!authOk(request, env)) return json({ error: 'offline', message: 'app.py is not running' }, 503);
      if (path === '/api/series/list') {
        const snap = await loadSeriesList(env);
        if (snap) return new Response(JSON.stringify(snap.items), { status: 200, headers: { ...CORS_HEADERS, 'Content-Type': 'application/json', 'X-Snapshot-At': snap.generated_at } });
      } else {
        const id = (url.searchParams.get('id') || '').trim();
        if (!id) return err('id required', 400);
        const snap = await loadSeriesDetail(env, id);
        if (snap) return json({ ...snap.detail, snapshot: true, snapshot_at: snap.generated_at });
      }
      return json({ error: 'offline', message: 'No series snapshot yet: run sync-mobile or sync-watch on the PC' }, 503);
    }

    // LOCAL_ORIGIN이 설정되어 있으면 로컬 app.py로 프록시 (Cloudflare Tunnel).
    // 프록시가 안 되고 요청이 QUEUEABLE_OPS 쓰기이면 D1 큐에 넣어 202로 응답한다
    // (PC의 sync-watch가 나중에 실행). 그 외에는 JSON 503 (HTML fallback 방지).
    if (path.startsWith('/api/') || path.startsWith('/reader/api/')) {
      const queueable = method !== 'GET' && method !== 'HEAD' && isQueueableOp(method, path);
      let bodyText;
      if (queueable) {
        const authErr = requireWriteAuth(request, env);
        if (authErr) return authErr;
        bodyText = await request.text();      // read once: a proxy attempt consumes the stream
      }
      if (env.LOCAL_ORIGIN) {
        try {
          const proxyUrl = `${env.LOCAL_ORIGIN}${path}${url.search}`;
          const proxyHeaders = {};
          for (const [k, v] of request.headers.entries()) proxyHeaders[k] = v;
          if (env.SYNC_TOKEN) proxyHeaders['Authorization'] = `Bearer ${env.SYNC_TOKEN}`;
          const resp = await fetch(proxyUrl, {
            method: request.method,
            headers: proxyHeaders,
            body: queueable ? bodyText : (method !== 'GET' && method !== 'HEAD' ? request.body : undefined),
            signal: AbortSignal.timeout(15000),
          });
          const respHeaders = { ...CORS_HEADERS };
          const ct = resp.headers.get('Content-Type');
          if (ct) respHeaders['Content-Type'] = ct;
          return new Response(resp.body, { status: resp.status, headers: respHeaders });
        } catch (_) {
          // proxy failed — fall through to the queue / 503
        }
      }
      if (queueable) {
        try {
          const opId = await enqueueOp(env, { method, path, search: url.search, body: bodyText });
          return json({
            ok: true, queued: true, op_id: opId,
            message: '요청이 큐에 저장됨. PC의 sync-watch가 켜져 있으면 곧 적용됩니다.',
          }, 202);
        } catch (e) {
          const msg = String((e && e.message) || e);
          return json({ error: msg }, msg.includes('full') ? 429 : msg.includes('large') ? 413 : 400);
        }
      }
      return json({ error: 'offline', message: 'app.py가 실행 중이 아닙니다' }, 503);
    }

    // ── 정적 파일 fallback (web/ 디렉토리) ───────────────────────────────────
    return env.ASSETS.fetch(request);
  },
};
