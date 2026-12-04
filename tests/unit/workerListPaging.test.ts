// @vitest-environment node
// A later list page starts at the previous page's cursor: OFFSET would make D1 read (and bill) every row it skips.
import { readFileSync } from "node:fs"
import { DatabaseSync } from "node:sqlite"
import { beforeEach, describe, expect, it } from "vitest"
import worker from "../../server/cloudflare/src/worker.js"
import { d1, prepared } from "./fakeD1"

const SCHEMA = readFileSync("server/cloudflare/schema.sql", "utf8")

describe("the library list by cursor", () => {
  let db: DatabaseSync
  const add = (id: string, at: number) =>
    db.prepare("INSERT INTO books VALUES (?, ?, ?)").run(id, JSON.stringify({ id }), at)
  const listed = () => db.prepare("SELECT id FROM books ORDER BY updated_at DESC, id").all().map((r: any) => r.id)
  const page = async (query: string) => {
    const res = await worker.fetch(
      new Request(`https://x.test/api/files/output?${query}`, { headers: { Authorization: "Bearer t" } }),
      { DB: d1(db), SYNC_TOKEN: "t" } as any,
      { waitUntil() {} } as any,
    )
    expect(res.status).toBe(200)
    return res.json() as Promise<any>
  }
  const after = (next: string, limit: number, offset: number) =>
    page(`offset=${offset}&limit=${limit}&after=${encodeURIComponent(next)}`)
  async function walk(limit: number, between?: (pages: number) => void) {
    let got = await page(`offset=0&limit=${limit}`)
    const ids: string[] = got.items.map((b: any) => b.id)
    for (let pages = 1; got.hasMore; pages++) {
      between?.(pages)
      got = await after(got.next, limit, pages * limit)
      ids.push(...got.items.map((b: any) => b.id))
    }
    expect(got.next).toBeNull()
    return ids
  }

  beforeEach(() => {
    db = new DatabaseSync(":memory:")
    db.exec(SCHEMA)
    // several books written in the same second, and ids that hold the cursor's own separator, spaces and Hangul
    add("a:1", 30); add("b & c", 30); add("[작가] 제목.txt", 30); add("d", 20); add("e", 20); add("f", 20); add("g", 20); add("h", 10)
  })

  it("gives every row once, in list order, whatever the page size", async () => {
    for (const limit of [1, 2, 3, 5, 8, 20]) expect(await walk(limit)).toEqual(listed())
  })

  it("skips no unchanged row when books are removed or rewritten during the walk", async () => {
    const before = listed()
    const ids = await walk(2, pages => {
      if (pages !== 2) return
      db.prepare("DELETE FROM books WHERE id = ?").run(before[0])
      db.prepare("UPDATE books SET updated_at = 40 WHERE id = ?").run(before[1])
    })
    expect(ids).toEqual(before)
  })

  it("enters the index at the cursor instead of skipping rows", async () => {
    const first = await page("offset=0&limit=2")
    prepared.length = 0
    await after(first.next, 5, 2)
    expect(prepared).toHaveLength(2)
    for (const sql of prepared) {
      expect(sql).not.toMatch(/OFFSET/)
      const plan = db.prepare(`EXPLAIN QUERY PLAN ${sql}`).all().map((r: any) => r.detail)
      expect(plan).toHaveLength(1)
      expect(plan[0]).toMatch(/^SEARCH books USING INDEX idx_books_updated \(updated_at(=\? AND id>\?|<\?)\)/)
    }
  })

  it("still pages by offset without a usable cursor", async () => {
    for (const query of ["offset=3&limit=2", "offset=3&limit=2&after=nonsense"]) {
      expect((await page(query)).items.map((b: any) => b.id)).toEqual(listed().slice(3, 5))
    }
  })
})
