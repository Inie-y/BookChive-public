// @vitest-environment node
import { describe, expect, it } from "vitest"
import { pointerOnlyHover } from "../../scripts/hover-gate.mjs"

const flat = (css: string) => pointerOnlyHover(css).replace(/\s+/g, " ").trim()

describe("hover styles", () => {
  it("apply only where something can point", () => {
    expect(flat(".a:hover { color: red }")).toMatch(/^@media \(hover: hover\) \{\s*\.a:hover \{ color: red \}\s*\}$/)
  })

  it("leave the rule's other selectors working everywhere", () => {
    const css = flat(".a:hover .b, .b:focus-visible { opacity: 1 }")
    expect(css).toMatch(/^\.b:focus-visible \{ opacity: 1 \}/)
    expect(css).toMatch(/@media \(hover: hover\) \{\s*\.a:hover \.b \{ opacity: 1/)
  })

  it("are not wrapped twice, and a not-hovered selector is not a hover style", () => {
    const gated = "@media (hover: hover) { .a:hover { color: red } }"
    expect(flat(gated)).toBe(gated)
    expect(flat(".a:not(:hover) { color: red }")).toBe(".a:not(:hover) { color: red }")
  })
})
