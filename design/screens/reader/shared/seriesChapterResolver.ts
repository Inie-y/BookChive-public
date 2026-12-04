// Series neighbours for the reader (physical merging is retired: a series is separate library entries).

// ── Prev/next volume, derived from the library list alone ────────────────────
// The reader opens ONE library entry at a time. At its first/last chapter,
// prev/next must hop to the neighboring entry of the same series. Members are
// taken from the already-loaded library list (seriesId + persisted
// seriesOrder), not from /api/series/detail: that route exists only on the
// Flask app, and the phone talks to the Worker with app.py off.

export interface SeriesNeighbor {
  id: string
  chapterCount: number
}

/** The open book's series in reading order (itself included); empty when it belongs to none. */
export function seriesMembersFor(books: any[], book: { id: string }): any[] {
  // Read seriesId from the list row, not from `book`: the hydrated reader book
  // is a merge of a detail response and may not carry the list-only fields.
  const row = (books || []).find(b => b.id === book.id)
  if (!row?.seriesId) return []
  return books
    .filter(b => b.seriesId === row.seriesId && typeof b.seriesOrder === "number" && b.seriesOrder >= 0)
    .sort((a, b) => a.seriesOrder - b.seriesOrder)
}

/** Where the open book stands in its series ("3 of 12"). */
export interface SeriesPosition {
  at: number
  total: number
}

export function seriesNeighborsFor(
  books: any[],
  book: { id: string },
): { prev: SeriesNeighbor | null; next: SeriesNeighbor | null; position: SeriesPosition | null } {
  const members = seriesMembersFor(books, book)
  const at = members.findIndex(m => m.id === book.id)
  if (at === -1) return { prev: null, next: null, position: null }
  const pick = (m: any | undefined): SeriesNeighbor | null =>
    m ? { id: m.id, chapterCount: Number(m.chapterCount) || 0 } : null
  return {
    prev: pick(members[at - 1]),
    next: pick(members[at + 1]),
    position: members.length > 1 ? { at, total: members.length } : null,
  }
}
