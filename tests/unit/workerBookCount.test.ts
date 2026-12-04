// @vitest-environment node
// The library list and its version must not count `books` row by row: D1 bills every row read.
import { readFileSync } from "node:fs"
import { DatabaseSync } from "node:sqlite"
import { beforeEach, describe, expect, it } from "vitest"
import worker from "../../server/cloudflare/src/worker.js"

const SCHEMA = readFileSync("server/cloudflare/schema.sql", "utf8")

const prepared: string[] = []

/** Just enough of the D1 binding over a real SQLite: prepare / bind / first / all / run, and a transactional batch. */
function d1(db: DatabaseSync) {
  const prepare = (sql: string, args: any[] = []): any => {
    prepared.push(sql)
    const all = () => ({ results: db.prepare(sql).all(...args) as any[] })
    return {
      bind: (...next: any[]) => prepare(sql, next),
      all: async () => all(),
      first: async () => all().results[0] ?? null,
      run: async () => all(),
      now: all,
    }
  }
  return {
    prepare: (sql: string) => prepare(sql),
    batch: async (statements: any[]) => {
      db.exec("BEGIN")
      try {
        const out = statements.map(s => s.now())
        db.exec("COMMIT")
        return out
      } catch (e: any) {
        db.exec("ROLLBACK")
        throw new Error(`D1_ERROR: ${e.message}: SQLITE_ERROR`)
      }
    },
  }
}

/** A database from before the counter: the books table and its index only. */
function oldDatabase() {
  const db = new DatabaseSync(":memory:")
  db.exec("CREATE TABLE books (id TEXT PRIMARY KEY, data TEXT NOT NULL, updated_at INTEGER NOT NULL)")
  db.exec("CREATE INDEX idx_books_updated ON books(updated_at DESC, id)")
  return db
}

describe("the kept book count", () => {
  let db: DatabaseSync
  const add = (id: string, at: number) => db.prepare("INSERT INTO books VALUES (?, ?, ?)").run(id, `{"id":"${id}"}`, at)
  const get = async (path: string) => {
    const res = await worker.fetch(
      new Request(`https://x.test${path}`, { headers: { Authorization: "Bearer t" } }),
      { DB: d1(db), SYNC_TOKEN: "t" } as any,
      { waitUntil() {} } as any,
    )
    expect(res.status).toBe(200)
    return res.json() as Promise<any>
  }
  const version = async () => (await get("/api/library/version")).version

  beforeEach(() => {
    db = oldDatabase()
    add("a", 10)
    add("b", 20)
  })

  it("is added to an existing database on the first request", async () => {
    expect(await version()).toBe("2:20")
  })

  it("follows inserts, rewrites and removals", async () => {
    await version()
    add("c", 30)
    expect(await version()).toBe("3:30")
    db.prepare(
      "INSERT INTO books VALUES ('a', '{}', 40) ON CONFLICT(id) DO UPDATE SET data = excluded.data, updated_at = excluded.updated_at",
    ).run()
    expect(await version()).toBe("3:40")
    db.exec("DELETE FROM books WHERE id IN ('a', 'c')")
    expect(await version()).toBe("1:20")
  })

  it("gives the list its total and the delta its version", async () => {
    const first = await get("/api/files/output?offset=0&limit=1")
    expect([first.total, first.hasMore, first.items.length]).toEqual([2, true, 1])
    expect((await get("/api/files/output?offset=1&limit=1")).total).toBeNull()
    const delta = await get("/api/library/delta?since=20")
    expect(delta.version).toBe("2:20")
    expect(delta.changed.map((b: any) => b.id)).toEqual(["b"])
  })

  it("reads no table row by row for the version", async () => {
    await version()
    prepared.length = 0
    await version()
    expect(prepared).toHaveLength(1)
    const plan = db.prepare(`EXPLAIN QUERY PLAN ${prepared[0]}`).all().map((r: any) => r.detail)
    expect(plan.filter((line: string) => line.startsWith("SCAN") && line.includes("books"))).toEqual([])
    expect(plan.some((line: string) => /SEARCH books USING COVERING INDEX idx_books_updated/.test(line))).toBe(true)
  })

  it("is what a new database gets from schema.sql", async () => {
    db = new DatabaseSync(":memory:")
    db.exec(SCHEMA)
    add("a", 10)
    expect(await version()).toBe("1:10")
  })
})
