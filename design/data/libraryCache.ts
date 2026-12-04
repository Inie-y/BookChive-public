import type { Book } from "../types"

// The library list kept on this device (IndexedDB), so opening the app does not download and parse the whole list again.
// The list is ~34 MB of JSON for 9,600 books: fetched on every launch it kept the radio and the CPU busy for tens of seconds
// (measured 2026-11-21). A cached list is shown at once; a tiny "library version" request says whether the server's list is still
// the one that was cached, and only a different version downloads the rows again.
//
// Never throws: IndexedDB can be missing, blocked (private window) or full, and then the app simply loads as it always did.

const DB_NAME = "bookchive-cache"
const STORE = "kv"
const CHUNK_ROWS = 1000

// A kept row is what normalizeBook made of it, so the cache belongs to that code (vite.config.ts hashes it), not to the
// build: a deploy that leaves the rows as they are keeps the list on every device.
declare const __ROW_SHAPE__: string
const SHAPE = typeof __ROW_SHAPE__ !== "undefined" ? __ROW_SHAPE__ : "dev"

interface CacheMeta {
  shape: string
  version: string
  total: number
  chunks: number
  savedAt: number
  complete?: boolean      // false: the list walk was cut short; `nextOffset` is where to go on (absent in older caches = complete)
  nextOffset?: number
  after?: string          // the server's cursor for that page, when it gave one
}

export interface CachedLibrary {
  version: string
  total: number
  books: Book[]
  complete: boolean
  chunks: number
  nextOffset: number
  after?: string
}

function open(): Promise<IDBDatabase | null> {
  return new Promise(resolve => {
    try {
      const req = indexedDB.open(DB_NAME, 1)
      req.onupgradeneeded = () => { req.result.createObjectStore(STORE) }
      req.onsuccess = () => resolve(req.result)
      req.onerror = () => resolve(null)
      req.onblocked = () => resolve(null)
    } catch {
      resolve(null)
    }
  })
}

function get<T>(db: IDBDatabase, key: string): Promise<T | undefined> {
  return new Promise(resolve => {
    try {
      const req = db.transaction(STORE, "readonly").objectStore(STORE).get(key)
      req.onsuccess = () => resolve(req.result as T | undefined)
      req.onerror = () => resolve(undefined)
    } catch {
      resolve(undefined)
    }
  })
}

function put(db: IDBDatabase, key: string, value: unknown): Promise<boolean> {
  return new Promise(resolve => {
    try {
      const tx = db.transaction(STORE, "readwrite")
      tx.objectStore(STORE).put(value, key)
      tx.oncomplete = () => resolve(true)
      tx.onerror = () => resolve(false)
      tx.onabort = () => resolve(false)
    } catch {
      resolve(false)
    }
  })
}

const tick = () => new Promise<void>(r => setTimeout(r, 0))

/** The cached list, or null when there is none, its rows were shaped by other code, or a piece of it is missing. */
export async function loadLibraryCache(): Promise<CachedLibrary | null> {
  const db = await open()
  if (!db) return null
  try {
    const meta = await get<CacheMeta>(db, "library:meta")
    if (!meta || meta.shape !== SHAPE || !meta.version || !(meta.chunks > 0)) return null
    const books: Book[] = []
    for (let i = 0; i < meta.chunks; i++) {
      const chunk = await get<Book[]>(db, `library:chunk:${i}`)
      if (!Array.isArray(chunk)) return null
      books.push(...chunk)
    }
    return { version: meta.version, total: meta.total, books, complete: meta.complete !== false, chunks: meta.chunks, nextOffset: meta.nextOffset ?? books.length, after: meta.after }
  } finally {
    db.close()
  }
}

// One writer at a time: a newer writer makes every older one a no-op, and writes run in order, so a slow older page can never
// land between the newer writer's records.
let session = 0
let queue: Promise<unknown> = Promise.resolve()

export interface LibraryCacheWriter {
  /** Add one page of rows (one chunk). The meta record follows the chunk, so a cut-off write leaves a usable shorter cache. */
  append(rows: Book[], state: { total: number; nextOffset: number; after?: string; complete: boolean }): Promise<boolean>
}

/** Start writing the list for `version`. `startChunk` > 0 continues a cache of the same version that was cut short. */
export function beginLibraryCache(version: string, startChunk = 0): LibraryCacheWriter {
  const mine = ++session
  let next = startChunk
  return {
    append(rows, state) {
      const job = queue.then(async () => {
        if (session !== mine) return false
        const db = await open()
        if (!db) return false
        try {
          // A fresh cache first says "nothing usable" (0 chunks), so the old list's meta never points at new chunks.
          if (next === 0 && !(await put(db, "library:meta", { shape: SHAPE, version, total: 0, chunks: 0, savedAt: Date.now() } satisfies CacheMeta))) return false
          if (!(await put(db, `library:chunk:${next}`, rows))) return false
          next += 1
          const meta: CacheMeta = { shape: SHAPE, version, total: state.total, chunks: next, savedAt: Date.now(), complete: state.complete, nextOffset: state.nextOffset, after: state.after }
          return await put(db, "library:meta", meta)
        } finally {
          db.close()
        }
      })
      queue = job.catch(() => false)
      return job.catch(() => false)
    },
  }
}

/** Replace the cache with a complete `books` for `version` (a list that arrived in one piece or was merged on the device). */
export async function saveLibraryCache(version: string, total: number, books: Book[]): Promise<boolean> {
  if (!books.length) return false
  const writer = beginLibraryCache(version)
  const pages = Math.max(1, Math.ceil(books.length / CHUNK_ROWS))
  for (let i = 0; i < pages; i++) {
    const end = Math.min((i + 1) * CHUNK_ROWS, books.length)     // cut off here, the next walk goes on from here
    if (!(await writer.append(books.slice(i * CHUNK_ROWS, end), { total, nextOffset: end, complete: i === pages - 1 }))) return false
    await tick()                                     // one chunk at a time, the page stays responsive
  }
  return true
}
