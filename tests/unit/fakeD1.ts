// Just enough of the D1 binding over a real SQLite (node:sqlite) for the Worker tests.
import type { DatabaseSync } from "node:sqlite"

/** Every statement prepared since the last `prepared.length = 0`. */
export const prepared: string[] = []

/** prepare / bind / first / all / run, and a transactional batch. */
export function d1(db: DatabaseSync) {
  const statement = (sql: string, args: any[]): any => {
    const all = () => ({ results: db.prepare(sql).all(...args) as any[] })
    return {
      bind: (...next: any[]) => statement(sql, next),
      all: async () => all(),
      first: async () => all().results[0] ?? null,
      run: async () => all(),
      now: all,
    }
  }
  const prepare = (sql: string) => { prepared.push(sql); return statement(sql, []) }
  return {
    prepare,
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
