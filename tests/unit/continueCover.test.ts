import { describe, expect, it } from "vitest"
import { continueCoverOf } from "../../design/screens/library/ContinueRows"

// The Continue banner shows ONE row per series, so it stands for the series. Order of what it shows:
// the cover the user set for the series -> this volume's own cover -> a cover of another volume of the series ->
// a picture inside this volume -> a picture inside another volume -> nothing.
describe("Continue banner cover", () => {
  const rep = { id: "v2", seriesId: "S", seriesOrder: 1 }
  const member = (id: string, order: number, extra: object = {}) => ({ id, seriesId: "S", seriesOrder: order, ...extra })

  it("prefers the series cover the user set", () => {
    expect(continueCoverOf({ ...rep, cover: "/own.jpg", seriesCover: "/api/custom-image/series/a.webp" }, [])).toBe("/api/custom-image/series/a.webp")
  })

  it("then the volume's own cover (and the alternative field names)", () => {
    expect(continueCoverOf({ ...rep, cover: "/own.jpg", bodyImage: "/in.jpg" }, [])).toBe("/own.jpg")
    expect(continueCoverOf({ coverImage: "/c.jpg" }, [])).toBe("/c.jpg")
  })

  it("then the first volume of the series (reading order) that has a cover", () => {
    const members = [member("v3", 2, { cover: "/v3.jpg" }), member("v2", 1), member("v1", 0, { cover: "/v1.jpg" })]
    expect(continueCoverOf(rep, members)).toBe("/v1.jpg")
  })

  it("then a picture inside this volume, then inside another volume of the series", () => {
    const members = [member("v1", 0, { bodyImage: "/in-v1.jpg" }), member("v2", 1)]
    expect(continueCoverOf({ ...rep, bodyImage: "/in-v2.jpg" }, members)).toBe("/in-v2.jpg")
    expect(continueCoverOf(rep, members)).toBe("/in-v1.jpg")
  })

  it("a cover anywhere in the series beats a picture inside this volume", () => {
    expect(continueCoverOf({ ...rep, bodyImage: "/in.jpg" }, [member("v1", 0, { cover: "/v1.jpg" })])).toBe("/v1.jpg")
  })

  // A thread has no cover: the pictures of its tweets (previewImages) are what is "inside the file", same role as bodyImage for text.
  it("a thread without a cover shows the first picture of its tweets", () => {
    const thread = { id: "threads:a:1", contentKind: "thread", previewImages: ["https://pbs.twimg.com/media/x.jpg", "https://pbs.twimg.com/media/y.jpg"] }
    expect(continueCoverOf(thread, [])).toBe("/api/proxy/image?url=" + encodeURIComponent("https://pbs.twimg.com/media/x.jpg"))
    expect(continueCoverOf({ ...thread, previewImages: [] }, [])).toBe("")
  })

  it("a picture inside a text book beats the tweet pictures, and a cover of another volume beats both", () => {
    const both = { ...rep, bodyImage: "/in.jpg", previewImages: ["https://x.test/a.jpg"] }
    expect(continueCoverOf(both, [])).toBe("/in.jpg")
    expect(continueCoverOf({ ...both, bodyImage: "" }, [member("v1", 0, { cover: "/v1.jpg" })])).toBe("/v1.jpg")
  })

  it("an image work keeps its own cover", () => {
    expect(continueCoverOf({ id: "i", contentKind: "image", cover: "/first.jpg", previewImages: ["https://x.test/a.jpg"] }, [])).toBe("/first.jpg")
  })

  it("a thread of the series that has pictures stands in for a thread that has none", () => {
    const a = { id: "t1", seriesId: "T", seriesOrder: 0, contentKind: "thread", previewImages: [] as string[] }
    const b = { id: "t2", seriesId: "T", seriesOrder: 1, contentKind: "thread", previewImages: ["https://x.test/b.jpg"] }
    expect(continueCoverOf(a, [a, b])).toBe("/api/proxy/image?url=" + encodeURIComponent("https://x.test/b.jpg"))
  })

  it("only looks at its own series, and is empty when nothing exists", () => {
    expect(continueCoverOf(rep, [{ id: "z", seriesId: "OTHER", cover: "/z.jpg" }])).toBe("")
    expect(continueCoverOf({ id: "solo" }, [])).toBe("")
  })
})
