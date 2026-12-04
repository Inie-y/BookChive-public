import { describe, expect, it } from "vitest"
import { spokenRanges, spokenSpans } from "../../design/data/spokenSpot"

const text = "첫 문장이다. 둘째 문장은 조금 길다! “셋째.” 끝"
const cut = (r: [number, number]) => text.slice(...r)

describe("what the voice is reading", () => {
  it("finds the sentence and the word around a place", () => {
    const at = text.indexOf("조금") + 1
    expect(cut(spokenSpans(text, at).sentence)).toBe("둘째 문장은 조금 길다!")
    expect(cut(spokenSpans(text, at).word)).toBe("조금")
    expect(cut(spokenSpans(text, 0).sentence)).toBe("첫 문장이다.")
    expect(cut(spokenSpans(text, text.indexOf("셋")).sentence)).toBe("“셋째.”")
    expect(cut(spokenSpans(text, text.length - 1).word)).toBe("끝")
  })

  it("marks the same words on a page that breaks lines and nests elements", () => {
    const p = document.createElement("p")
    p.innerHTML = "첫 문장이다.<br>둘째 <mark>문장은</mark>\n조금 길다! “셋째.” 끝"
    const found = spokenRanges(p, text, text.indexOf("문장은"))
    expect(found.sentence?.toString().replace(/\s+/g, "")).toBe("둘째문장은조금길다!")
    expect(found.word?.toString()).toBe("문장은")
  })

  it("marks nothing where the page shows something else", () => {
    const p = document.createElement("p")
    p.textContent = "전혀 다른 글"
    expect(spokenRanges(p, text, 3)).toEqual({ sentence: null, word: null })
  })
})
