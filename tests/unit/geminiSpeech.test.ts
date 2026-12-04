// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest"
import { createGeminiSpeech, groupClips } from "../../design/data/geminiSpeech"
import { NativeUtterance } from "../../design/data/nativeSpeech"
import { handleTts } from "../../server/cloudflare/src/tts.js"

const flush = () => new Promise(done => setTimeout(done, 5))

describe("the online voice", () => {
  afterEach(() => vi.unstubAllGlobals())

  it("asks for short pieces together", () => {
    const clips = groupClips(["가".repeat(300), "나".repeat(250), "다".repeat(100)].map(t => new NativeUtterance(t)), 600)
    expect(clips.map(c => c.members.length)).toEqual([2, 1])
    expect(clips[0].members[1].at).toBe(301)
  })

  it("moves from piece to piece as the clip plays, and reports a failed request", async () => {
    URL.createObjectURL = () => "blob:x"
    let ok = true
    vi.stubGlobal("fetch", vi.fn(async () => ok ? new Response("wav") : new Response('{"error":"quota"}', { status: 429 })))
    const audio: any = { play: () => Promise.resolve(), pause() {}, duration: 10, currentTime: 0 }
    const speech = createGeminiSpeech(() => audio)
    const seen: string[] = []
    const make = (text: string) => Object.assign(new NativeUtterance(text), {
      onstart: () => seen.push(`start ${text}`), onend: () => seen.push(`end ${text}`),
      onerror: (e: any) => seen.push(`error ${e.error}`),
    })
    speech.speak(make("하나")); speech.speak(make("둘")); await flush()
    expect(seen).toEqual(["start 하나"])
    audio.currentTime = 9; audio.ontimeupdate(); audio.onended()
    expect(seen).toEqual(["start 하나", "end 하나", "start 둘", "end 둘"])
    ok = false; seen.length = 0
    speech.speak(make("셋")); await flush()
    expect(seen).toEqual(["error quota"])
  })

  it("makes a passage once on the server and keeps it", async () => {
    const stored = new Map<string, Uint8Array>()
    const env = { GEMINI_API_KEY: "k", R2: {
      get: async (key: string) => stored.has(key) ? { body: stored.get(key) } : null,
      put: async (key: string, value: Uint8Array) => { stored.set(key, value) },
    } }
    const gemini = vi.fn(async () => new Response(JSON.stringify({ candidates: [{ content: { parts: [{
      inlineData: { mimeType: "audio/l16; rate=24000", data: btoa("1234") } }] } }] })))
    const ask = () => handleTts(new Request("https://x/api/tts", { method: "POST", body: JSON.stringify({ text: "안녕" }) }),
      env, { waitUntil: () => {} }, gemini as any)
    const first = new Uint8Array(await (await ask()).arrayBuffer())
    expect(String.fromCharCode(...first.slice(0, 4))).toBe("RIFF")
    await ask()
    expect(gemini).toHaveBeenCalledTimes(1)
    expect((await handleTts(new Request("https://x", { method: "POST", body: "{}" }), env, {})).status).toBe(400)
  })
})
