// The library list kept on the device outlives a new build; only a change of the row-shaping code throws it away.
import { readFileSync } from "node:fs"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const kept = new Map<string, any>()
let refused = ""

/** Just enough of IndexedDB: one key-value store; a put of the key `refused` fails (a full or closed store). */
const fakeIndexedDB = {
  open() {
    const request: any = {}
    const store = (tx: any) => ({
      get(key: string) {
        const r: any = {}
        queueMicrotask(() => { r.result = kept.get(key); r.onsuccess() })
        return r
      },
      put(value: unknown, key: string) {
        queueMicrotask(() => {
          if (key === refused) return tx.onerror()
          kept.set(key, structuredClone(value))
          tx.oncomplete()
        })
      },
    })
    request.result = { close() {}, transaction() { const tx: any = {}; tx.objectStore = () => store(tx); return tx } }
    queueMicrotask(() => request.onsuccess())
    return request
  },
}

async function cacheBuiltFor(shape: string) {
  vi.resetModules()
  vi.stubGlobal("__ROW_SHAPE__", shape)
  return import("../../design/data/libraryCache")
}

const books = (n: number) => Array.from({ length: n }, (_, i) => ({ id: `b${i}` }) as any)

describe("the kept library list", () => {
  beforeEach(() => { kept.clear(); refused = ""; vi.stubGlobal("indexedDB", fakeIndexedDB) })
  afterEach(() => vi.unstubAllGlobals())

  it("is read again by another build with the same row shape, and not by another shape", async () => {
    await (await cacheBuiltFor("one")).saveLibraryCache("2:5", 2, books(2))
    expect((await (await cacheBuiltFor("one")).loadLibraryCache())?.books).toHaveLength(2)
    expect(await (await cacheBuiltFor("two")).loadLibraryCache()).toBeNull()
  })

  it("keeps the server's cursor of a walk cut short", async () => {
    const cache = await cacheBuiltFor("one")
    await cache.beginLibraryCache("9:5").append(books(3), { total: 9, nextOffset: 3, after: "5:b2", complete: false })
    expect(await cache.loadLibraryCache()).toMatchObject({ complete: false, nextOffset: 3, after: "5:b2" })
  })

  it("goes on from the rows it has when saving a whole list is cut off", async () => {
    const cache = await cacheBuiltFor("one")
    refused = "library:chunk:1"
    expect(await cache.saveLibraryCache("2500:5", 2500, books(2500))).toBe(false)
    expect(await cache.loadLibraryCache()).toMatchObject({ complete: false, nextOffset: 1000 })
  })

  it("is keyed by every file normalizeBook is made of", () => {
    const source = readFileSync("design/data/normalizeBook.ts", "utf8")
    const used = [...source.matchAll(/^import (?!type ).* from "(.+)"/gm)].map(m => `design/data/${m[1].replace("./", "")}.ts`)
    const config = readFileSync("vite.config.ts", "utf8")
    for (const file of ["design/data/normalizeBook.ts", ...used]) expect(config).toContain(`'${file}'`)
  })
})
