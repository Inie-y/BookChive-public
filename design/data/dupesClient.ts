import type { Book } from "../types"
import { normalizeBook } from "./libraryClient"
import { throwIfPcOffline } from "./pcOffline"

// The Admin Dupes tab's own book list: GET /api/dupes/books answers from index.json alone (title, author,
// subtitle, size, opening, series membership). The tab used to refresh the whole library on every open
// (/api/files/output?limit=5000: 12.6 MB, 44.6 s on 2026-10-14).
export async function fetchDupesBooks(): Promise<Book[]> {
  const res = await fetch("/api/dupes/books")
  const data = await res.json().catch(() => ({}))
  if (!res.ok) { throwIfPcOffline(res.status, data); throw new Error(data?.error || res.statusText) }
  return (Array.isArray(data?.books) ? data.books : []).map((row: any) => ({ ...normalizeBook(row), userData: row.userData }))
}

// Pairs the list-level check (title / author / size / opening) cannot decide: the server reads both texts and compares a
// position-independent fingerprint (POST /api/dupes/compare -> core.dupes_compare). Returns the keys ("idA|idB", ids sorted)
// of the pairs it confirmed as the same text, and how many pairs it could not read. Asked in batches of 30 (the route's cap).
const COMPARE_BATCH = 30
export async function compareTexts(pairs: [string, string][]): Promise<{ same: string[]; unreadable: number }> {
  const same: string[] = []
  let unreadable = 0
  for (let i = 0; i < pairs.length; i += COMPARE_BATCH) {
    const res = await fetch("/api/dupes/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pairs: pairs.slice(i, i + COMPARE_BATCH) }),
    })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) { throwIfPcOffline(res.status, data); throw new Error(data?.error || res.statusText) }
    for (const r of Array.isArray(data?.results) ? data.results : []) {
      if (r.error) unreadable += 1
      else if (r.same) same.push([r.a, r.b].sort().join("|"))
    }
  }
  return { same, unreadable }
}

// "Keep this one": the copy about to be replaced hands over what the kept one lacks (POST /api/dupes/adopt-metadata). The user's own
// data (highlights, notes, bookmarks, rating, one-line comment, star: core.dupes_userdata) always moves; the facts (EMPTY date / views /
// source URL / tags: core.metadata_adopt) only unless `facts: false`. Never overwrites a value; returns what was adopted.
export async function adoptMetadata(
  fromId: string, toId: string, options: { facts?: boolean } = {},
): Promise<{ adopted: string[]; queued?: boolean }> {
  const res = await fetch("/api/dupes/adopt-metadata", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ from_id: fromId, to_id: toId, ...(options.facts === false ? { facts: false } : {}) }),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) { throwIfPcOffline(res.status, data); throw new Error(data?.error || res.statusText) }
  return { adopted: Array.isArray(data?.adopted) ? data.adopted : [], queued: res.status === 202 || !!data?.queued }
}

