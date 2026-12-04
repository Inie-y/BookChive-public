import { describe, expect, it } from "vitest"
import { SORT_OPTIONS, latestReleaseBySeries, normalizeSortKey, sortBooks } from "../../design/components/bookSort"

const ids = (rows: any[]) => rows.map(r => r.id)

const ms = (iso: string) => Date.parse(iso)

describe("New release sort (publication date, else added date)", () => {
  const books = [
    { id: "A", publishedAt: "2024-01-01T00:00:00Z", firstAddedAt: ms("2026-11-01") },   // added late, but written in 2024
    { id: "B", publishedAt: "2025-06-01", firstAddedAt: ms("2026-11-02") },            // date-only form
    { id: "C", publishedAt: "", firstAddedAt: ms("2025-12-01") },                      // undated: ranked by its added date
    { id: "D", firstAddedAt: ms("2023-03-01") },
    { id: "E", modified: ms("2026-01-01") / 1000 },                                    // no firstAddedAt: `modified` is in SECONDS
  ]

  it("ranks by publication date, or by added date when there is none", () => {
    expect(ids(sortBooks(books, "released"))).toEqual(["E", "C", "B", "A", "D"])
  })

  it("a series row ranks by its newest member, not by the representative volume", () => {
    const pool = [
      { id: "s1", seriesId: "S", publishedAt: "2023-01-01" },
      { id: "s2", seriesId: "S", firstAddedAt: ms("2026-03-01") },                     // undated newest member: its added date counts
      { id: "x", publishedAt: "2025-01-01" },
    ]
    const rows = [pool[0], pool[2]]                                                    // what dedupeSeriesForList leaves: s1 stands for S
    expect(ids(sortBooks(rows, "released", { seriesRelease: latestReleaseBySeries(pool) }))).toEqual(["s1", "x"])
    expect(ids(sortBooks(rows, "released"))).toEqual(["x", "s1"])                      // without the map the representative's own date decides
  })
})

describe("sort options", () => {
  it("has no Title / Progress entry (Progress overlapped Recent) and offers New release", () => {
    const values = SORT_OPTIONS.map(o => o.value)
    expect(values).not.toContain("title")
    expect(values).not.toContain("progress")
    expect(values).toContain("released")
    expect(normalizeSortKey("progress")).toBe("recent")
  })

  it("a stored removed / unknown key falls back to Recent", () => {
    expect(normalizeSortKey("title")).toBe("recent")
    expect(normalizeSortKey(undefined)).toBe("recent")
    expect(normalizeSortKey("released")).toBe("released")
  })
})
