import { describe, expect, it } from "vitest"
import { threadSeriesView } from "../../design/components/ThreadSeriesDigest"

describe("a thread series card in the library", () => {
  const threads = [1, 2, 3, 4, 5].map(n => ({ id: `t${n}`, seriesId: "s", contentKind: "thread", title: `${n}`, addedAt: n }))

  it("shows two threads and counts the rest", () => {
    const { shown, rest } = threadSeriesView(threads, "s", "recent")
    expect(shown).toHaveLength(2)
    expect(rest).toBe(3)
  })

  it("shows a series of one or two whole", () => {
    expect(threadSeriesView(threads.slice(0, 2), "s", "recent").rest).toBe(0)
  })
})
