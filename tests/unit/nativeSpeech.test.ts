// The Android app's bridge behaves like speechSynthesis for the reader.
import { describe, expect, it, vi } from "vitest"
import { NativeUtterance, appVoices, createNativeSpeech, onAppState } from "../../design/data/nativeSpeech"

describe("app speech bridge", () => {
  const bridge = { speak: vi.fn(), halt: vi.fn(), notice: vi.fn(), stop: vi.fn() }
  const fire = (...args: [string, string, number, number]) => (window as any).__bcSpeech(...args)

  it("sends all pieces as one list with the page's key, and routes events back", async () => {
    ;(window as any).__bcAppKey = "k1"
    const speech = createNativeSpeech(bridge)
    const pieces = ["하나", "둘"].map(t => Object.assign(new NativeUtterance(t), { rate: 1.5, onstart: vi.fn(), onend: vi.fn() }))
    pieces.forEach(p => speech.speak(p))
    await Promise.resolve()
    expect(bridge.speak).toHaveBeenCalledTimes(1)
    const [key, json] = bridge.speak.mock.calls[0]
    const sent = JSON.parse(json)
    expect([key, sent.texts, sent.rate]).toEqual(["k1", ["하나", "둘"], 1.5])
    fire("start", sent.id, 1, 0); fire("end", sent.id, 1, 0); fire("start", "old", 0, 0)
    expect(pieces[1].onstart).toHaveBeenCalled()
    expect(pieces[1].onend).toHaveBeenCalled()
    expect(pieces[0].onstart).not.toHaveBeenCalled()
    const heard = vi.fn()
    const off = onAppState(heard)
    fire("paused", sent.id, 1, 0); off()
    expect(heard).toHaveBeenCalledWith("paused")
    speech.cancel()
    expect(bridge.halt).toHaveBeenCalledWith("k1")
  })

  it("lists the phone's voices and sends the chosen one", async () => {
    expect(appVoices()).toBeNull()                       // no app
    const app = { ...bridge, speak: vi.fn(), voices: () => JSON.stringify([{ name: "ko-a", network: false }, { name: "ko-b", network: true }]) }
    ;(window as any).BookChiveApp = app
    expect(appVoices()!.map(v => v.label)).toEqual(["Voice 1 · ko-a", "Voice 2 (online) · ko-b"])
    const speech = createNativeSpeech(app)
    speech.speak(Object.assign(new NativeUtterance("하나"), { voice: speech.getVoices()[1] }))
    await Promise.resolve()
    expect(JSON.parse(app.speak.mock.calls[0][1]).voice).toBe("ko-b")
    delete (window as any).BookChiveApp
  })
})
