/**
 * libraryClient.ts — pure API calls for the library (a row is shaped by normalizeBook.ts).
 * No React, no state. Imported by useLibrary.ts.
 */
import { fetchJson } from "../api";
import type { Book } from "../types";
import { announceQueued, isQueuedResponse } from "./queuedOps";
import { normalizeBook } from "./normalizeBook";
import { parseLibraryVersion, mergeLibraryDelta, keepOnlyIds } from "./libraryDelta";
import type { CachedLibrary } from "./libraryCache";

export { normalizeBook };

// ── API calls ─────────────────────────────────────────────────────────────────

// `after` is the previous page's `next`: the Worker then starts at that row instead of reading and skipping `offset` rows.
// The PC server knows only `offset`, so both are sent.
export async function apiFetchLibrary(offset = 0, limit = 500, after?: string | null) {
  const cursor = after ? `&after=${encodeURIComponent(after)}` : "";
  try {
    return await fetchJson(`/api/files/output?offset=${offset}&limit=${limit}${cursor}`);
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
