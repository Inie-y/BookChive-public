// Where a book was left: the paragraph last on screen and the paragraph last read aloud. The same on every device of the
// account: the places travel inside the book's entry of the reading history (`recentReads`), which the server syncs.
export interface Spot { chapter: number; block: number; at?: number }
export type SpotKind = "read" | "audio"
export type BookSpots = Partial<Record<SpotKind, Spot>>

const KEY = "bc_read_spots"
const MAX_BOOKS = 200

type Spots = Record<string, BookSpots>

function load(): Spots {
  try { return JSON.parse(localStorage.getItem(KEY) || "{}") || {} } catch { return {} }
}

const newest = (spots: BookSpots): number => Math.max(spots.read?.at || 0, spots.audio?.at || 0)

function store(all: Spots): void {
  const kept = Object.entries(all).sort((a, b) => newest(b[1]) - newest(a[1])).slice(0, MAX_BOOKS)
  try { localStorage.setItem(KEY, JSON.stringify(Object.fromEntries(kept))) } catch { /* storage full or off */ }
}

const listeners = new Set<(bookId: string) => void>()

/** Called after a place of this device moved. */
export function onSpotSaved(listener: (bookId: string) => void): () => void {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function spotsOf(bookId: string): BookSpots {
  return load()[bookId] ?? {}
}

export function readSpot(bookId: string, kind: SpotKind): Spot | null {
  return load()[bookId]?.[kind] ?? null
}

/** `spot` null: back to the start (a book heard to its end). Stored as the first paragraph, so other devices learn it. */
export function saveSpot(bookId: string, kind: SpotKind, spot: Spot | null): void {
  const all = load()
  const old = all[bookId]?.[kind]
  const next = spot ?? { chapter: 0, block: 0 }
  if (old && old.chapter === next.chapter && old.block === next.block) return
  all[bookId] = { ...all[bookId], [kind]: { chapter: next.chapter, block: next.block, at: Date.now() } }
  store(all)
  listeners.forEach(listener => listener(bookId))
}

/** Takes over the places another device saved later than this one. */
export function importSpots(entries: { book_id: string; spots?: BookSpots }[]): void {
  const all = load()
  let changed = false
  for (const { book_id: bookId, spots } of entries) {
    for (const kind of ["read", "audio"] as const) {
      const theirs = spots?.[kind]
      if (!theirs || (theirs.at || 0) <= (all[bookId]?.[kind]?.at || 0)) continue
      all[bookId] = { ...all[bookId], [kind]: theirs }
      changed = true
    }
  }
  if (changed) store(all)
}
