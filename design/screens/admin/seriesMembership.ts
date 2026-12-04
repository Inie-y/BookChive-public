// Series membership as the Edit tab sees it: derived from the series fields every row of
// /api/files/output already carries (seriesId / seriesTitle / seriesCount / seriesOrder), so the
// panel needs no extra request (and works from the phone, where /api/series/detail may be offline).
//
// After a write the Edit tab patches its own list with applySeriesChange() instead of refetching
// 5000 rows. The rules mirror the server's (core.series_registry): a series with ONE member is not
// a series (seriesCount must be > 1), a loose row reports seriesId "" / seriesCount 0 / seriesOrder -1,
// and a file belongs to one series only (assigning it elsewhere moves it).

export interface SeriesRow {
  id: string
  title?: string
  seriesId?: string
  seriesTitle?: string
  seriesCount?: number
  seriesOrder?: number
}

export type SeriesChange =
  | { kind: "assign"; fileIds: string[]; seriesId: string; seriesTitle: string }
  | { kind: "remove"; fileId: string }
  | { kind: "dissolve"; seriesId: string }

const LOOSE = { seriesId: "", seriesTitle: "", seriesCount: 0, seriesOrder: -1 } as const

/** The row's series id, or "" when it is in no real (2+ member) series. */
export function realSeriesId(b: SeriesRow): string {
  return b.seriesId && (b.seriesCount ?? 0) > 1 ? b.seriesId : ""
}

/** Members of one series in story order; rows with no order yet come last, in list order. */
export function membersOfSeries<T extends SeriesRow>(books: T[], seriesId: string): T[] {
  if (!seriesId) return []
  const rank = (b: T) => ((b.seriesOrder ?? -1) >= 0 ? (b.seriesOrder as number) : Number.MAX_SAFE_INTEGER)
  return books
    .map((b, i) => ({ b, i }))
    .filter(({ b }) => b.seriesId === seriesId)
    .sort((x, y) => rank(x.b) - rank(y.b) || x.i - y.i)
    .map(({ b }) => b)
}

/** Every real series once, with its size, by title -- the "Add to series" picker's choices. */
export function listSeries(books: SeriesRow[]): { id: string; title: string; count: number }[] {
  const found = new Map<string, { id: string; title: string; count: number }>()
  for (const b of books) {
    const id = realSeriesId(b)
    if (!id || found.has(id)) continue
    found.set(id, { id, title: b.seriesTitle || id, count: b.seriesCount ?? 0 })
  }
  return [...found.values()].sort((a, b) => a.title.localeCompare(b.title))
}

/** A new list with `change` applied; the input is never mutated and untouched rows keep their identity. */
export function applySeriesChange<T extends SeriesRow>(books: T[], change: SeriesChange): T[] {
  const touched = new Set<string>()
  let next: T[]

  if (change.kind === "dissolve") {
    next = books.map(b => (b.seriesId === change.seriesId ? { ...b, ...LOOSE } : b))
  } else if (change.kind === "remove") {
    next = books.map(b => {
      if (b.id !== change.fileId) return b
      if (b.seriesId) touched.add(b.seriesId)
      return { ...b, ...LOOSE }
    })
  } else {
    const wanted = new Set(change.fileIds)
    const lastOrder = Math.max(-1, ...books.filter(b => b.seriesId === change.seriesId).map(b => b.seriesOrder ?? -1))
    let order = lastOrder
    next = books.map(b => {
      if (!wanted.has(b.id)) return b
      if (b.seriesId && b.seriesId !== change.seriesId) touched.add(b.seriesId)
      order += 1
      return { ...b, seriesId: change.seriesId, seriesTitle: change.seriesTitle, seriesOrder: b.seriesId === change.seriesId ? b.seriesOrder : order }
    })
    if (next.every((b, i) => b === books[i])) return books
    touched.add(change.seriesId)
  }

  // Every member of a touched series reports the series' new size.
  if (touched.size === 0) return next
  const sizes = new Map<string, number>()
  for (const b of next) if (b.seriesId && touched.has(b.seriesId)) sizes.set(b.seriesId, (sizes.get(b.seriesId) ?? 0) + 1)
  return next.map(b => (b.seriesId && sizes.has(b.seriesId) && b.seriesCount !== sizes.get(b.seriesId) ? { ...b, seriesCount: sizes.get(b.seriesId) } : b))
}
