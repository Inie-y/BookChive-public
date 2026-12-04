// @vitest-environment jsdom
import { describe, expect, it } from "vitest"
import { paragraphKind } from "../../design/data/paragraphKind"
import { compactSpacing, setCompactSpacing } from "../../design/data/compactSpacing"

describe("lines that belong together", () => {
  it("knows a comment's author, replies, lists and quoted lines", () => {
    const kinds = (lines: string[]) => lines.map(paragraphKind)
    expect(kinds(["1. 무명의 더쿠", "익명", "무명의 덕후 | 24-12-14 | 조회 수 2008", "ㅇㅇ (472.183)", "하람 @ramram_04"]))
      .toEqual(Array(5).fill("author"))
    expect(kinds(["ㄴ 언니 너무 예뻐요", "☞ 43덬 ㅋㅋㅋ", "ㄴ ** 익명 ** 아 제발"])).toEqual(Array(3).fill("reply"))
    expect(kinds(["지민: 뭐해?", " 지우 |  첫인상이 기억나요.", "** 하람 | ** 저는요."])).toEqual(Array(3).fill("chat"))
    expect(kinds(["3시간 전 | 조회 수 11,211"])).toEqual([""])
    expect(kinds([" 익명  섭외를 얼마나 열심히 했는지", "** 익명 ** 방을 같이 써?"])).toEqual(["comment", "comment"])
    expect(kinds(["** 55. 무명의 더쿠 ** = 43덬", "XX @xxxx · 1시 ︙"])).toEqual(["author", "author"])
    expect(kinds(["• 첫째", "- 둘째", "2) 셋째"])).toEqual(Array(3).fill("bullet"))
    expect(kinds(["“뭐?”", "\"그래.\" 지민이 말했다."])).toEqual(["quote", "quote"])
  })

  it("leaves prose alone", () => {
    for (const line of ["지민은 천천히 고개를 들었다.", "익명의 독자님이 만들어 보내주신 사이트입니다.", "ㅇㅇ언니가 해줄 말이 있다고 했다.",
      "메일은 someone@example.com 으로 보내 주세요.", "그날의 기억은 오래 남아서 지민은 계정 @ramram_04 를 몇 번이고 다시 들여다보았다 그리고 또 보았다."]) {
      expect(paragraphKind(line)).toBe("")
    }
  })

  it("is on until turned off", () => {
    localStorage.clear()
    expect(compactSpacing()).toBe("on")
    setCompactSpacing("off")
    expect([compactSpacing(), document.documentElement.dataset.compactSpacing]).toEqual(["off", "off"])
  })
})
