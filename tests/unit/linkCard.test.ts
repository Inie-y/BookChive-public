import { parseBodyBlocks } from "../../design/reader-utils"
import { libraryBookForCard } from "../../design/screens/reader/shared/LinkCard"

test("a marker line is one card that finds its library book", () => {
  const [block] = parseBodyBlocks('[링크카드: {"url": "https://posty.pe/a", "title": "하트 \u005b1\u005d", "author": "가명열"}]') as any[]
  expect(block).toMatchObject({ type: "link-card", title: "하트 [1]" })
  const books = [{ id: "x", title: "하트 [1]", author: "가명열" }, { id: "y", title: "다른 글", author: "가명열" }]
  expect(libraryBookForCard(books, block)?.id).toBe("x")
  expect(libraryBookForCard([{ id: "z", source_url: "https://www.postype.com/@a/post/7" }], { ...block, url: "https://www.postype.com/post/7" })?.id).toBe("z")
})
