// The page itself scrolls; "overscroll-behavior: contain" on a screen wrapper froze the Library in the installed app.
import { readFileSync } from "node:fs"
import { describe, expect, it } from "vitest"

describe("installed-app styles", () => {
  it("never traps touch scrolling inside a page wrapper", () => {
    const css = readFileSync("design/css/6-platforms.css", "utf8").replace(/\/\*[\s\S]*?\*\//g, "")
    const trapping = [...css.matchAll(/([^{}]+)\{[^{}]*overscroll-behavior[^;}]*contain[^{}]*\}/g)].map(m => m[1].trim())
    expect(trapping.filter(sel => /col-scroll|screen-scroll|det-body/.test(sel))).toEqual([])
  })
})
