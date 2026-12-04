// Pure helpers for the Series Registry editor (no React, no fetch).

/** Move `id` to a 1-based `position` (clamped into the list); an unknown id leaves the order unchanged. */
export function moveToPosition(ids: string[], id: string, position: number): string[] {
  const from = ids.indexOf(id)
  if (from < 0) return ids
  const target = Math.min(Math.max(Math.round(position), 1), ids.length) - 1
  const next = ids.filter(x => x !== id)
  next.splice(target, 0, id)
  return next
}

// ── Phone with the PC off: what the screen shows before the PC has applied a queued write ─────────────────────────────

/** `books` in the order of `ids` (the series' own "upload" / "story" lists from the server). Rows the list does not
 *  know -- added since it was made -- keep their relative order after the others; ids no longer in `books` are skipped. */
export function applyOrder<T extends { file_id: string }>(books: T[], ids: readonly string[] | undefined): T[] {
  if (!ids || ids.length === 0) return books
  const byId = new Map(books.map(b => [b.file_id, b]))
  const placed = new Set<string>()
  const ordered: T[] = []
  for (const id of ids) {
    const row = byId.get(id)
    if (row && !placed.has(id)) { ordered.push(row); placed.add(id) }
  }
  return [...ordered, ...books.filter(b => !placed.has(b.file_id))]
}

/** A library row from the "Add entry" picker, as one row of the series screen. */
export function pickerBookToSeriesRow(book: Record<string, any>): { file_id: string } & Record<string, any> {
  const id = String(book.id || book.file_id || "")
  return {
    file_id: id,
    title: String(book.title || id),
    subtitle: String(book.subtitle || ""),
    author: String(book.author || ""),
    published_at: String(book.publishedAt || book.published_at || ""),
    platform: String(book.platform || ""),
    views: Number(book.views || 0),
    chapterCount: Number(book.chapterCount || 0),
    charCount: Number(book.charCount || 0),
    source_label: "",
    source_number: "",
  }
}

/** `rows` appended to `books`, skipping a file that is already there (or listed twice). */
export function appendNewRows<T extends { file_id: string }>(books: T[], rows: T[]): T[] {
  const have = new Set(books.map(b => b.file_id))
  const added: T[] = []
  for (const row of rows) {
    if (row.file_id && !have.has(row.file_id)) { have.add(row.file_id); added.push(row) }
  }
  return [...books, ...added]
}
