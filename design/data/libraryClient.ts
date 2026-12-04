/**
 * libraryClient.ts — pure API calls and data normalization for the library.
 * No React, no state. Imported by useLibrary.ts.
 */
import { fetchJson } from "../api";
import type { Book } from "../types";
import { announceQueued, isQueuedResponse } from "./queuedOps";
import { normalizeComments } from "./comments";
import { parseLibraryVersion, mergeLibraryDelta, keepOnlyIds } from "./libraryDelta";
import type { CachedLibrary } from "./libraryCache";

// ── Data normalization ────────────────────────────────────────────────────────

function _normalizeViews(f: any, stats: any): number {
  const raw = f.views ?? f.viewCount ?? f.view_count ?? f.hitCount ?? stats.views ?? stats.view_count ?? stats.hit_count ?? 0;
  if (typeof raw === "string") {
    const parsed = Number(raw.replace(/[^\d.-]/g, ""));
    return Number.isFinite(parsed) ? parsed : 0;
  }
  const parsed = Number(raw || 0);
  return Number.isFinite(parsed) ? parsed : 0;
}

function _normalizeModifiedSeconds(f: any): number {
  const raw = Number(f.modified || 0);
  if (!Number.isFinite(raw) || raw <= 0) return 0;
  return raw > 10_000_000_000 ? Math.floor(raw / 1_000_000_000) : raw;
}

// Prefer firstAddedAt (ms epoch, stable across rebuild/merge/split) over
// `modified` (mtime -- changes on every rebuild, so a merged/split book
// would otherwise always show "added today"). Fall back to `modified`
// only for the rare case firstAddedAt hasn't been backfilled yet.
function _normalizeAddedAt(f: any, modifiedSeconds: number): string {
  const firstAddedMs = Number(f.firstAddedAt) || 0;
  if (firstAddedMs) {
    const d = new Date(firstAddedMs);
    if (!Number.isNaN(d.getTime())) return d.toISOString().slice(0, 10);
  }
  if (!modifiedSeconds) return "";
  const d = new Date(modifiedSeconds * 1000);
  return Number.isNaN(d.getTime()) ? "" : d.toISOString().slice(0, 10);
}

function _normalizeIdentity(f: any): Pick<Book, "id" | "fileName" | "title" | "author" | "subtitle"> {
  return {
    id: f.id || f.name,
    fileName: f.fileName || f.name,
    title: f.title || f.name,
    author: f.author || "Unknown",
    subtitle: f.subtitle || "",
  };
}

function _normalizeContentMeta(
  f: any
): Pick<Book, "chapterCount" | "chapterUnit" | "publishedAt" | "tags" | "adult" | "charCount" | "imageCount" | "contentKind" | "starred" | "rating" | "comments" | "seriesCount" | "seriesViewCount" | "seriesId" | "seriesTitle" | "seriesOrder" | "consolidated"> {
  return {
    chapterCount: f.chapterCount || f.progress?.total || 1,
    chapterUnit: typeof f.chapterUnit === "string" ? f.chapterUnit : "",
    publishedAt: f.publishedAt ? String(f.publishedAt) : "",
    tags: f.tags || [],
    adult: Boolean(f.adult),
    charCount: f.charCount || 0,
    imageCount: f.imageCount || 0,
    contentKind: f.contentKind || (f.imageCount > 0 && (f.charCount || 0) <= f.imageCount * 220 ? "image" : "text"),
    starred: Boolean(f.starred || f.bookmarked),
    rating: Math.max(0, Math.min(5, Math.round(Number(f.rating || f.userRating || 0) * 2) / 2)),
    comments: normalizeComments(f.comments),
    seriesCount: f.seriesCount || 0,
    seriesViewCount: f.seriesViewCount || 0,
    seriesId: f.seriesId || "",
    seriesTitle: f.seriesTitle || "",
    seriesOrder: typeof f.seriesOrder === "number" ? f.seriesOrder : -1,
    consolidated: Boolean(f.consolidated),
  };
}

function _normalizeSourceMeta(
  f: any
): Pick<Book, "sourceStatus" | "sourceStatusMsg" | "sourceType" | "sourceUrl" | "content_type" | "cover" | "seriesCover" | "bodyImage" | "imageBase"> {
  return {
    sourceStatus: f.sourceStatus || "",
    sourceStatusMsg: f.sourceStatusMsg || "",
    sourceType: f.sourceType || f.source_type || "",
    sourceUrl: f.sourceUrl || f.source_url || "",
    content_type: f.content_type || "",
    cover: f.cover || f.coverImage || f.cover_url || "",
    seriesCover: f.seriesCover || "",
    bodyImage: f.bodyImage || "",
    imageBase: f.imageBase || "",
  };
}

function _normalizeAuthorMeta(
  f: any
): Pick<Book, "displayName" | "authorAvatar" | "author_handle" | "author_url" | "author_bio"> {
  return {
    displayName: f.displayName || f.display_name || "",
    authorAvatar: f.authorAvatar || f.author_avatar || "",
    author_handle: f.author_handle || f.authorHandle || "",
    author_url: f.author_url || f.authorUrl || "",
    author_bio: f.author_bio || "",
  };
}

function _normalizeFandomMeta(f: any): Pick<Book, "fandom" | "pairing" | "series_title" | "series_name"> {
  return {
    fandom: f.fandom || "",
    pairing: Array.isArray(f.pairing) ? f.pairing : [],
    series_title: f.series_title || f.seriesTitle || "",
    series_name: f.series_name || "",
  };
}

function _normalizeMediaMeta(
  f: any,
  stats: any
): Pick<Book, "stats" | "excerpt" | "previewImages" | "galleryName" | "chapterChars" | "chapterImages" | "chapterAdult" | "tweetCount"> {
  return {
    stats,
    excerpt: f.excerpt || "",
    previewImages: Array.isArray(f.previewImages) ? f.previewImages : [],
    galleryName: f.gallery_name || f.galleryName || "",
    chapterChars: f.chapterChars || [],
    chapterImages: f.chapterImages || [],
    chapterAdult: f.chapterAdult || [],
    tweetCount: f.tweetCount,
  };
}

export function normalizeBook(f: any): Book {
  const stats = f.stats || {};
  const views = _normalizeViews(f, stats);
  const modifiedSeconds = _normalizeModifiedSeconds(f);
  const addedAt = _normalizeAddedAt(f, modifiedSeconds);
  return {
    ..._normalizeIdentity(f),
    ..._normalizeContentMeta(f),
    ..._normalizeSourceMeta(f),
    ..._normalizeAuthorMeta(f),
    ..._normalizeFandomMeta(f),
    ..._normalizeMediaMeta(f, stats),
    views,
    addedAt,
    // Never derived here: lastRead comes from the recent-reads list (app.tsx overlays it)
    // or updateReadProgress(). The server's `current` book used to be stamped with TODAY
    // on every refresh -- a false "last opened" for whatever was open days ago elsewhere.
    lastRead: null,
    progress: f.progress?.pct || 0,
    blurb: "",
    chapters: null,
    modified: modifiedSeconds,
    firstAddedAt: Number(f.firstAddedAt) || 0,
  };
}

// ── API calls ─────────────────────────────────────────────────────────────────

export async function apiFetchLibrary(offset = 0, limit = 500) {
  try {
    return await fetchJson(`/api/files/output?offset=${offset}&limit=${limit}`);
  } catch (err: any) {
    console.warn("Primary library API failed, falling back to legacy endpoint:", err.message);
    return fetchJson("/reader/api/books");
  }
}

/** A short string that changes whenever the library list changes (null: the server cannot say). Tiny, so it is asked before
 *  the rows are, and only a different value than the cached one downloads the list again. */
export async function apiFetchLibraryVersion(): Promise<string | null> {
  try {
    const res = await fetch("/api/library/version")
    if (!res.ok) return null
    const body = await res.json()
    return typeof body?.version === "string" && body.version ? body.version : null
  } catch {
    return null
  }
}

/** The kept list brought up to date from only what changed (see libraryDelta.ts), or null when that is not possible (the
 *  server has no delta route, too much changed, the numbers do not add up): the caller then walks the whole list. */
export async function apiLoadLibraryDelta(held: CachedLibrary): Promise<{ books: Book[]; total: number; version: string } | null> {
  try {
    const before = parseLibraryVersion(held.version);
    if (!before) return null;
    const delta = await fetchJson(`/api/library/delta?since=${before.stamp}`);
    const after = typeof delta?.version === "string" ? parseLibraryVersion(delta.version) : null;
    if (!after || delta.tooMany || !Array.isArray(delta.changed)) return null;
    const merged = mergeLibraryDelta(held.books, before.count, delta.changed.map((f: any) => normalizeBook(f)), after.count);
    if (!merged) return null;
    let books = merged.books;
    if (merged.removed > 0) {
      const listed = await fetchJson("/api/library/ids");
      if (!Array.isArray(listed?.ids)) return null;
      books = keepOnlyIds(books, listed.ids);
    }
    return { books, total: after.count, version: delta.version };
  } catch {
    return null;
  }
}

export async function apiFetchReaderState() {
  return fetchJson("/reader/api/state");
}

export function apiSaveTweaks(tweaks: Record<string, any>) {
  return fetch("/reader/api/state", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tweaks }),
  }).catch(() => {});
}

export async function apiFetchBookDetail(bookId: string, highlightText?: string) {
  // highlightText: last-resort server-side recovery for an id with no
  // absorption record at all (api/books.py::reader_book() searches the
  // library's full-text index for this EXACT passage, resolving only when
  // it uniquely identifies 1 live file -- see devlogs/TODO.md 2026-09-02).
  // Optional and additive; every existing caller is unaffected.
  const textParam = highlightText ? `&text=${encodeURIComponent(highlightText)}` : "";
  const res = await fetch(`/reader/api/book?id=${encodeURIComponent(bookId)}${textParam}`);
  if (res.status === 404) {
    const err: any = new Error("not_found");
    err.notFound = true;
    err.bookId = bookId;
    throw err;
  }
  const data = await res.json().catch(() => null);
  if (data?.offline || !res.ok) {
    const err: any = new Error("offline");
    err.offline = true;
    throw err;
  }
  return { res, data };
}

// The home search engine: /api/files/output serves title/author/tag matches from the library index (the same
// call the Search screen makes). q="" lists the most recently changed books. Returns the page and the total.
// series="none": only books that are in no real series (the series pickers' hide filter, done on the server).
export async function apiSearchFiles(q: string, mode = "all", limit = 500, offset = 0, series: "" | "none" = ""): Promise<{ items: any[]; total: number }> {
  const query = q ? `q=${encodeURIComponent(q)}&` : "";
  const from = offset ? `offset=${offset}&` : "";
  const only = series ? `&series=${series}` : "";
  const payload = await fetchJson(`/api/files/output?${query}${from}limit=${limit}&mode=${mode}${only}`);
  const items = (payload?.items || []) as any[];
  return { items, total: Number(payload?.total ?? items.length) };
}

export async function apiFetchFulltext(q: string, limit = 50, mode: "all" | "body" = "all", offset = 0) {
  const from = offset ? `&offset=${offset}` : "";
  return fetchJson(`/api/search/fulltext?q=${encodeURIComponent(q)}&limit=${limit}&mode=${mode}${from}`);
}

export async function apiTrashBook(bookId: string) {
  const res = await fetch(`/api/books/${encodeURIComponent(bookId)}/trash`, { method: "POST" });
  if (isQueuedResponse(res)) announceQueued(`/api/books/${bookId}/trash`);
  return res;
}

export async function apiTrashChapter(bookId: string, chapterIdx: number) {
  const res = await fetch(`/api/books/${encodeURIComponent(bookId)}/chapters/${chapterIdx}/trash`, { method: "POST" });
  if (isQueuedResponse(res)) { announceQueued(`/api/books/${bookId}/chapters/${chapterIdx}/trash`); return { ok: true, queued: true }; }
  return res.json();
}

export async function apiDeleteTweet(bookId: string, tweetIdx: number) {
  const res = await fetch(`/api/books/${encodeURIComponent(bookId)}/tweets/${tweetIdx}/delete`, { method: "POST" });
  if (isQueuedResponse(res)) { announceQueued(`/api/books/${bookId}/tweets/${tweetIdx}/delete`); return { ok: true, queued: true }; }
  return res.json();
}

export async function apiSaveProgress(bookId: string, chapter: number) {
  return fetch(`/api/progress/${encodeURIComponent(bookId)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ chapter }),
  }).catch(() => {});
}
