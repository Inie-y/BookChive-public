import { describe, expect, it } from "vitest"
import { loadDisplayScale, viewportContent } from "../../design/data/displayScale"

describe("display size", () => {
  it("narrows or widens the viewport by the scale", () => {
    expect(viewportContent(1, 412)).toBe("width=device-width, initial-scale=1, viewport-fit=cover")
    expect(viewportContent(1.1, 412)).toBe("width=375, initial-scale=1.1, minimum-scale=1.1, viewport-fit=cover")
    expect(viewportContent(0.8, 412)).toContain("width=515, initial-scale=0.8")
  })
  it("ignores a saved value that is not a choice", () => {
    localStorage.setItem("bc_display_scale", "7")
    expect(loadDisplayScale()).toBe(1)
    localStorage.setItem("bc_display_scale", "0.9")
    expect(loadDisplayScale()).toBe(0.9)
  })
})
