import { expect, it } from "vitest"
import { parseBodyBlocks } from "../../design/reader-utils"

it("reads a quoted post marker as one block with its pictures", () => {
  const line = '[quote-tweet: {"url": "https://x.com/o/status/9", "handle": "o", "text": "a \u005b1\u005d", "images": "images/a.webp||images/b.webp"}]'
  const [block] = parseBodyBlocks(line, "book") as any[]
  expect(block.type).toBe("quote-tweet")
  expect(block.text).toBe("a [1]")
  expect(block.images).toHaveLength(2)
})
