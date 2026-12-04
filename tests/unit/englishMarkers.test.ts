import { parseBodyBlocks } from "../../design/reader-utils"
import { MARKER_LINE_RE } from "../../design/components/chapterEditorImages"

const ENGLISH = ["[image: images/a.webp]", "[gif: images/p.webp|images/v.mp4]", "[gallery: images/a.webp||images/b.webp]",
  "[box]", "x", "[/box]", "[callout]", "y", "[/callout]", "[quote]", "z", "[/quote]", "[more: T]", "w", "[/more]",
  "[bubble:left]hi"].join("\n")
const KOREAN = ENGLISH.replace("[image:", "[삽화:").replace("[gif:", "[움짤:").replace("[gallery:", "[갤러리:")
  .replace(/box\]/g, "박스]").replace(/callout\]/g, "콜아웃]").replace(/quote\]/g, "인용구]").replace("[more:", "[더보기:")
  .replace("[/more]", "[/더보기]").replace("[bubble:", "[말풍선:")

test("English and older Korean markers draw the same blocks", () => {
  const blocks = parseBodyBlocks(ENGLISH, "b")
  expect(blocks.map(b => b.type)).toEqual(["image", "video", "gallery", "box", "callout", "pullquote", "spoiler", "bubble"])
  expect(parseBodyBlocks(KOREAN, "b")).toEqual(blocks)
  expect(ENGLISH.match(MARKER_LINE_RE)).toHaveLength(3)
})
