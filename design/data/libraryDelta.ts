import type { Book } from "../types"

// Bringing a list kept on the device up to date from only the rows that changed. The Worker's library version is
// "COUNT:MAX(updated_at)" and a row's updated_at is its write time, so the rows written at/after the held MAX are all that
// can differ, plus removed books, which leave no row behind: those are found by the count
//   count_now = count_held + (changed rows the device did not have) - removed.

export interface LibraryVersion { count: number; stamp: number }

/** "9663:1795272129" -> { count: 9663, stamp: 1795272129 }; any other shape (the PC server's hash) -> null. */
export function parseLibraryVersion(version: string): LibraryVersion | null {
  const m = /^(\d+):(\d+)$/.exec(version)
  if (!m) return null
  const stamp = Number(m[2])
  return stamp > 0 ? { count: Number(m[1]), stamp } : null
}

export interface DeltaMerge { books: Book[]; removed: number }

/**
 * `held` is the kept list (server order: newest write first), `changed` the rows written since (newest first, already
 * normalized). The changed rows go in front, which is where the server would put them; a held row they replace is dropped.
 * `removed` is how many books the server no longer has; null when the numbers cannot be right (a negative count), so the
 * caller walks the whole list instead of trusting a wrong merge.
 */
export function mergeLibraryDelta(held: Book[], heldCount: number, changed: Book[], nowCount: number): DeltaMerge | null {
  const heldIds = new Set(held.map(b => b.id))
  const changedIds = new Set<string>()
  const front: Book[] = []
  for (const b of changed) {
    if (changedIds.has(b.id)) continue
    changedIds.add(b.id)
    front.push(b)
  }
  let added = 0
  for (const id of changedIds) if (!heldIds.has(id)) added++
  const removed = heldCount + added - nowCount
  if (removed < 0) return null
  return { books: [...front, ...held.filter(b => !changedIds.has(b.id))], removed }
}

/** Drop the books the server no longer lists. */
export function keepOnlyIds(books: Book[], ids: string[]): Book[] {
  const keep = new Set(ids)
  return books.filter(b => keep.has(b.id))
}
