// A series' comments (한줄평): a LIST, each one added / edited / deleted on its own (user 2026-10-23), like the notes of a
// highlight. The server owns the shape (server/core/comments.py): [{id, text, createdAt}], written to every file of the
// series. These helpers are the client's whole vocabulary for it -- pure, they never mutate the list they are given.

import type { BookComment } from "../types"
import { uid } from "../utils"
import { seriesIdsOf } from "./seriesIds"

export const MAX_COMMENT_LEN = 500

/** What the server sent as `comments`: only well-formed entries, anything else (null, a string, junk) is []. */
export function normalizeComments(value: unknown): BookComment[] {
  if (!Array.isArray(value)) return []
  const out: BookComment[] = []
  for (const raw of value) {
    if (!raw || typeof raw !== "object") continue
    const { id, text, createdAt } = raw as Record<string, unknown>
    const clean = typeof text === "string" ? text.trim() : ""
    if (typeof id !== "string" || !id || !clean) continue
    out.push({ id, text: clean, createdAt: typeof createdAt === "string" ? createdAt : "" })
  }
  return out
}

/** `list` + one new comment. A blank text adds nothing (the same list comes back). */
export function addComment(list: BookComment[], text: string, now: Date = new Date()): BookComment[] {
  const clean = text.trim().slice(0, MAX_COMMENT_LEN)
  if (!clean) return list
  return [...list, { id: `c${uid()}`, text: clean, createdAt: now.toISOString() }]
}

/** Only that comment's text changes (id, time, order stay). A blank text or an unknown id: the same list back. */
export function editComment(list: BookComment[], id: string, text: string): BookComment[] {
  const clean = text.trim().slice(0, MAX_COMMENT_LEN)
  if (!clean || !list.some(c => c.id === id)) return list
  return list.map(c => (c.id === id ? { ...c, text: clean } : c))
}

export function deleteComment(list: BookComment[], id: string): BookComment[] {
  return list.filter(c => c.id !== id)
}

/** `books` with `list` set on every loaded file of `bookId`'s series (a one-shot: just itself); other files are the same objects. */
export function withSeriesComments<T extends { id: string; seriesId?: string; comments?: BookComment[] }>(
  books: T[], bookId: string, list: BookComment[],
): T[] {
  const ids = new Set(seriesIdsOf(books, bookId))
  return books.map(b => (ids.has(b.id) ? { ...b, comments: list } : b))
}
