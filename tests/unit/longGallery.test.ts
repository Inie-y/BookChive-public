import { expect, it } from "vitest"
import { parseBodyBlocks } from "../../design/reader-utils"

it("keeps every picture of a gallery longer than four", () => {
  const urls = Array.from({ length: 10 }, (_, i) => `images/${i}.webp`)
  const [block] = parseBodyBlocks(`[gallery: ${urls.join("||")}]`, "book") as any[]
  expect(block.urls).toHaveLength(10)
})
