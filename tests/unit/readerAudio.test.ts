// All text chunks are queued at once, so reading goes on without the page having to hand over the next one.
import { act, renderHook } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const synth = vi.hoisted(() => {
  const synth = { speak: vi.fn(), cancel: vi.fn(), pause: vi.fn(), resume: vi.fn(), getVoices: () => [] }
  Object.assign(window, {
    speechSynthesis: synth,
    SpeechSynthesisUtterance: class { constructor(public text: string) {} },
  })
  return synth
})

vi.mock("../../design/data/mediaNotice", () => ({ showMediaNotice: vi.fn(), hideMediaNotice: vi.fn(), setNoticePosition: vi.fn() }))

import { spokenPieces, useReaderAudio } from "../../design/hooks/useReaderAudio"
import { hideMediaNotice, setNoticePosition, showMediaNotice } from "../../design/data/mediaNotice"

const body = Array.from({ length: 12 }, (_, i) => `${i} ` + "가나다라 마바사. ".repeat(40)).join("\n\n")

describe("useReaderAudio", () => {
  beforeEach(() => { vi.useFakeTimers(); synth.speak.mockClear(); localStorage.clear() })
  afterEach(() => { vi.useRealTimers() })

  function start() {
    const advance = vi.fn()
    const hook = renderHook(() => useReaderAudio({ chapterBody: body, bookId: "b", idx: 0, total: 2, onAdvanceChapter: advance }))
    act(() => { hook.result.current.playAudio() })
    act(() => { vi.advanceTimersByTime(60) })
    return { hook, advance, queued: synth.speak.mock.calls.map(c => c[0] as any) }
  }

  it("queues every chunk before the first one ends", () => {
    const { hook, queued } = start()
    expect(queued.length).toBeGreaterThan(2)
    expect(hook.result.current.audioState).toBe("playing")
  })
  it("moves to the next chapter only after the last chunk", () => {
    const { advance, queued } = start()
    act(() => { queued.slice(0, -1).forEach(u => u.onend()) })
    expect(advance).not.toHaveBeenCalled()
    act(() => { queued[queued.length - 1].onend() })
    expect(advance).toHaveBeenCalledWith(1)
  })
  it("shows the notification while reading, and its buttons control the reading", () => {
    const { hook } = start()
    const [, actions, paused] = vi.mocked(showMediaNotice).mock.lastCall!
    expect(paused).toBe(false)
    act(() => { actions.pause() })
    expect(hook.result.current.audioState).toBe("paused")
    expect(vi.mocked(showMediaNotice).mock.lastCall![2]).toBe(true)
    vi.mocked(hideMediaNotice).mockClear()
    act(() => { actions.stop() })
    expect(hideMediaNotice).toHaveBeenCalled()
  })
  it("goes on from the piece it was reading after a pause, with new utterances", () => {
    const { hook, queued } = start()
    act(() => { queued[0].onstart(); queued[1].onstart() })
    act(() => { hook.result.current.pauseAudio() })
    expect(synth.pause).not.toHaveBeenCalled()
    synth.speak.mockClear()
    act(() => { hook.result.current.playAudio() })
    act(() => { vi.advanceTimersByTime(60) })
    expect(synth.resume).not.toHaveBeenCalled()
    expect((synth.speak.mock.calls[0][0] as any).text).toBe(queued[1].text)
  })
  it("tells the notification how far the chapter is", () => {
    const { queued } = start()
    act(() => { queued[2].onstart() })
    const [position, duration] = vi.mocked(setNoticePosition).mock.lastCall!
    expect(position).toBeGreaterThan(0)
    expect(duration).toBeGreaterThan(position)
  })
  it("keeps every piece inside one paragraph and knows where it starts", () => {
    const text = "첫 문단.\n\n" + "둘째 문단 문장. ".repeat(60) + "\n셋째."
    const { pieces, starts } = spokenPieces(text, 300)
    expect(pieces.every(p => text.slice(p.at, p.at + p.text.length) === p.text && !p.text.includes("\n"))).toBe(true)
    expect(starts.map(i => pieces[i].text.slice(0, 2))).toEqual(["첫 ", "둘째", "셋째"])
    expect(pieces.length).toBeGreaterThan(starts.length)
  })
  it("skips to the next and the previous paragraph from the notification", () => {
    const { queued } = start()
    const actions = vi.mocked(showMediaNotice).mock.lastCall![1]
    synth.speak.mockClear()
    act(() => { actions.next!() }); act(() => { vi.advanceTimersByTime(60) })
    const first = (synth.speak.mock.calls[0][0] as any).text
    expect(first.startsWith("1 ")).toBe(true)
    expect(queued[0].text.startsWith("0 ")).toBe(true)
    synth.speak.mockClear()
    act(() => { vi.mocked(showMediaNotice).mock.lastCall![1].previous!() }); act(() => { vi.advanceTimersByTime(60) })
    expect((synth.speak.mock.calls[0][0] as any).text.startsWith("0 ")).toBe(true)
  })
  it("goes on into the next file of the series, also when its reader is mounted anew", () => {
    const next = vi.fn(() => true)
    const first = renderHook(() => useReaderAudio({ chapterBody: "첫 파일.", bookId: "a", idx: 0, total: 1, onAdvanceChapter: vi.fn(), onNextBook: next }))
    act(() => { first.result.current.playAudio() }); act(() => { vi.advanceTimersByTime(60) })
    const last = synth.speak.mock.calls.at(-1)![0] as any
    vi.mocked(hideMediaNotice).mockClear()
    act(() => { last.onend() })
    expect(next).toHaveBeenCalled()
    act(() => { first.unmount() })
    expect(hideMediaNotice).not.toHaveBeenCalled()
    synth.speak.mockClear()
    const second = renderHook(({ body }) => useReaderAudio({ chapterBody: body, bookId: "b", idx: 0, total: 1, onAdvanceChapter: vi.fn() }),
      { initialProps: { body: "" } })
    act(() => { vi.advanceTimersByTime(60) })
    expect(synth.speak).not.toHaveBeenCalled()                 // its text is not here yet
    second.rerender({ body: "둘째 파일." }); act(() => { vi.advanceTimersByTime(60) })
    expect((synth.speak.mock.calls[0][0] as any).text).toBe("둘째 파일.")
    second.unmount()
  })
  it("asks before reading when listening stopped further down, and starts there", () => {
    const { hook, queued } = start()
    const later = queued.find(u => u.text.startsWith("2 "))!
    act(() => { later.onstart() })
    act(() => { hook.result.current.stopAudio() })
    synth.speak.mockClear()
    act(() => { hook.result.current.playAudio() })
    const heard = hook.result.current.resumeAsk!.heard!
    expect(synth.speak).not.toHaveBeenCalled()
    act(() => { hook.result.current.startFrom(heard) }); act(() => { vi.advanceTimersByTime(60) })
    expect((synth.speak.mock.calls[0][0] as any).text.startsWith("2 ")).toBe(true)
  })
  it("numbers the paragraphs like the blocks the screen draws", () => {
    const blocks = [{ type: "image", url: "a.png" }, { type: "para", inlines: ["첫 문단."] },
      { type: "box", blocks: [{ type: "para", inlines: ["상자 안."] }] }]
    const hook = renderHook(() => useReaderAudio({ chapterBody: "다른 본문", blocks, bookId: "c", idx: 0, total: 1, onAdvanceChapter: vi.fn() }))
    act(() => { hook.result.current.playAudio() }); act(() => { vi.advanceTimersByTime(60) })
    const spoken = synth.speak.mock.calls.map(c => c[0] as any)
    expect(spoken.map(u => u.text)).toEqual(["첫 문단.", "상자 안."])
    act(() => { spoken[1].onstart() })
    expect(hook.result.current.currentAudioPara).toBe(2)
    hook.unmount()
  })
  it("stops the whole queue when a chunk fails", () => {
    const { hook, queued } = start()
    synth.cancel.mockClear()
    vi.spyOn(console, "error").mockImplementation(() => {})
    act(() => { queued[0].onerror({ error: "synthesis-failed" }) })
    expect(synth.cancel).toHaveBeenCalled()
    expect(hook.result.current.audioState).toBe("idle")
  })
})

describe("reading by sentence", () => {
  it("makes one piece a sentence, still knowing where paragraphs start", () => {
    const spoken = "하나. 둘! 셋?\n넷."
    const { pieces, starts } = spokenPieces(spoken, 300, true)
    expect(pieces.map(p => p.text)).toEqual(["하나.", "둘!", "셋?", "넷."])
    expect(pieces.every(p => spoken.slice(p.at, p.at + p.text.length) === p.text)).toBe(true)
    expect(starts).toEqual([0, 3])
  })
})
