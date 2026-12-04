import { describe, expect, it } from "vitest"
import { seriesNeighborsFor } from "../../design/screens/reader/shared/seriesChapterResolver"

const book = (id: string, seriesOrder: number, seriesId = "s") => ({ id, seriesId, seriesOrder, chapterCount: 1 })

describe("the open book's place in its series", () => {
  it("counts by series order, not by list order", () => {
    const books = [book("c", 2), book("a", 0), book("other", 0, "t"), book("b", 1)]
    expect(seriesNeighborsFor(books, { id: "b" }).position).toEqual({ at: 1, total: 3 })
    expect(seriesNeighborsFor(books, { id: "c" }).position).toEqual({ at: 2, total: 3 })
  })

  it("is absent without a series of two or more", () => {
    expect(seriesNeighborsFor([book("a", 0)], { id: "a" }).position).toBeNull()
    expect(seriesNeighborsFor([{ id: "a" }], { id: "a" }).position).toBeNull()
  })
})
