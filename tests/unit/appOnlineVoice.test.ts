// @vitest-environment jsdom
// In an app that can play the online voice, the pieces go to the app with that voice's name; if it fails, the phone's
// own voice goes on.
import { act, renderHook } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

const spoken = vi.hoisted(() => {
  const jobs: any[] = []
  localStorage.setItem("bc_tts_voice_name", "gemini")
  Object.assign(window, { BookChiveApp: {
    speak: (_key: string, json: string) => jobs.push(JSON.parse(json)), halt() {}, notice() {}, stop() {}, art() {},
    pause() {}, resume() {}, voices: () => "[]", online: () => "gemini",
  } })
  return jobs
})

import { useReaderAudio } from "../../design/hooks/useReaderAudio"

describe("the online voice in the app", () => {
  it("is played by the app, and falls back to the phone's voice", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {})
    const hook = renderHook(() => useReaderAudio({ chapterBody: "첫 문단.\n둘째 문단.", bookId: "a", idx: 0, total: 1, onAdvanceChapter: vi.fn() }))
    await act(async () => { hook.result.current.playAudio() })
    expect(spoken[0].voice).toBe("gemini")
    expect(spoken[0].texts).toEqual(["첫 문단.", "둘째 문단."])
    await act(async () => { (window as any).__bcSpeech("error", spoken[0].id, 0, 0) })
    expect(spoken[1].voice).toBe("")
    expect(hook.result.current.voiceNote).toContain("Online voice unavailable")
    hook.unmount()
  })
})
