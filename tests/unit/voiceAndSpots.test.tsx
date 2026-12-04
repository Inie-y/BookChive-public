// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, renderHook } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { pickVoice, speechLang } from "../../design/data/ttsVoice"
import { importSpots, readSpot, saveSpot } from "../../design/data/readPosition"
import { SPOT_PUSH_MS, useRecentReads } from "../../design/hooks/useRecentReads"
import { CommentList } from "../../design/components/CommentList"

describe("the voice that reads", () => {
  it("follows the text's language and prefers the natural voice", () => {
    expect(speechLang("오늘은 AI 이야기를 합니다")).toBe("ko-KR")
    expect(speechLang("The Department for Work and Pensions")).toBe("en-US")
    const voices = [
      { name: "Microsoft Heami", lang: "ko-KR" }, { name: "Microsoft SunHi Online (Natural)", lang: "ko-KR" },
      { name: "Samantha", lang: "en-US" },
    ]
    expect(pickVoice(voices, "ko-KR")!.name).toContain("SunHi")
    expect(pickVoice(voices, "ko-KR", "Microsoft Heami")!.name).toBe("Microsoft Heami")
    expect(pickVoice(voices, "en-US", "Microsoft Heami")!.name).toBe("Samantha")
  })
})

describe("where a book was left", () => {
  it("keeps reading and listening apart", () => {
    localStorage.clear()
    saveSpot("b", "read", { chapter: 1, block: 4 })
    saveSpot("b", "audio", { chapter: 0, block: 2 })
    saveSpot("b", "audio", null)
    expect(readSpot("b", "read")).toMatchObject({ chapter: 1, block: 4 })
    expect(readSpot("b", "audio")).toMatchObject({ chapter: 0, block: 0 })
  })

  it("takes another device's later place and keeps its own newer one", () => {
    localStorage.clear()
    saveSpot("b", "read", { chapter: 0, block: 3 })
    const own = readSpot("b", "read")!.at!
    importSpots([{ book_id: "b", spots: { read: { chapter: 0, block: 1, at: own - 1 }, audio: { chapter: 2, block: 5, at: 9 } } }])
    expect(readSpot("b", "read")!.block).toBe(3)
    expect(readSpot("b", "audio")).toMatchObject({ chapter: 2, block: 5 })
    importSpots([{ book_id: "b", spots: { read: { chapter: 1, block: 8, at: own + 1 } } }])
    expect(readSpot("b", "read")).toMatchObject({ chapter: 1, block: 8 })
  })

  it("sends a moved place to the account's reading history", () => {
    localStorage.clear()
    vi.useFakeTimers()
    const post = vi.fn(() => Promise.resolve(new Response("{}")))
    vi.stubGlobal("fetch", post)
    localStorage.setItem("bc_recent_reads", "[]")
    const hook = renderHook(() => useRecentReads())
    act(() => { hook.result.current.setRecentReads([{ book_id: "b", last_read_at: "2026-01-01T00:00:00Z" } as any]) })
    act(() => { saveSpot("b", "read", { chapter: 0, block: 7 }); vi.advanceTimersByTime(SPOT_PUSH_MS) })
    const sent = JSON.parse((post.mock.calls[0] as any)[1].body).recentReads[0]
    expect(sent.spots.read.block).toBe(7)
    expect(sent.last_read_at > "2026-01-01").toBe(true)
    hook.unmount()
    vi.useRealTimers(); vi.unstubAllGlobals()
  })
})

describe("a comment on the notes page", () => {
  afterEach(cleanup)
  const comments = [{ id: "1", text: "좋았다" }] as any

  it("opens its actions in a sheet, and a left swipe asks to delete", () => {
    const onChange = vi.fn()
    const view = render(<CommentList comments={comments} onChange={onChange} sheetActions hideAdd />)
    const comment = view.getByLabelText("Comment: 좋았다")
    expect(view.queryByLabelText("Delete comment")).toBeNull()
    fireEvent.touchStart(comment, { touches: [{ clientX: 200, clientY: 10 }] })
    fireEvent.touchEnd(comment, { changedTouches: [{ clientX: 80, clientY: 14 }] })
    expect(document.body.textContent).toContain("Delete this comment?")
    expect(onChange).not.toHaveBeenCalled()
  })
})
