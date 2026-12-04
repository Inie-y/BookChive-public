import { describe, expect, it } from "vitest"
import { linkInfo } from "../../design/data/linkInfo"
import { queuedDetail } from "../../design/data/queuedDetail"

const op = (path: string, body: unknown, result = "") =>
  ({ id: "1", method: "POST", path, status: "pending", result, body: JSON.stringify(body), created_at: 0, updated_at: 0, attempts: 0 })

describe("what a queued operation is about", () => {
  it("reads the site, the scope and the author from a link", () => {
    expect(linkInfo("https://www.postype.com/@writer/series/12")).toEqual({ site: "Postype", scope: "Series: every post in it", handle: "@writer" })
    expect(linkInfo("https://www.postype.com/@writer")).toMatchObject({ scope: "Author page: every post" })
    expect(linkInfo("https://x.com/someone/status/5")).toEqual({ site: "X", scope: "A thread", handle: "@someone" })
    expect(linkInfo("https://gall.dcinside.com/mgallery/board/lists?id=lily")).toEqual({ site: "DCInside", scope: "Gallery: every post listed", handle: "lily" })
    expect(linkInfo("https://www.joara.com/book/77")).toMatchObject({ site: "Joara", scope: "Book: every chapter" })
    expect(linkInfo("https://news.example.org/a")).toEqual({ site: "news.example.org", scope: "One page", handle: "" })
  })

  it("uses what the PC reported, and what the sharing app sent", () => {
    const done = op("/api/run/add-link", { url: "https://x.com/someone/status/5", note: "shared words" },
      '200 {"status": "saved", "book": {"title": "first words", "author": "Writer", "posts": 12}}')
    expect(queuedDetail(done, [])).toEqual({ title: "first words", facts: ["Writer", "X", "A thread", "12 posts"],
      link: "https://x.com/someone/status/5", note: "shared words" })
  })

  it("names the saved books an operation touches", () => {
    const books = [{ id: "postype_1", title: "A title", author: "Ann", sourceUrl: "https://www.postype.com/@ann/post/1" }] as any
    expect(queuedDetail(op("/api/books/postype_1/trash", {}), books)).toMatchObject({ title: "A title", facts: ["Ann", "Postype"] })
    const grouped = queuedDetail(op("/api/series/group", { title: "New series", file_ids: ["postype_1"] }), books)
    expect(grouped.title).toBe("New series")
    expect(grouped.facts).toContain("A title")
  })
})
