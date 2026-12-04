import { describe, expect, it } from "vitest"
import { silentWav } from "../../design/data/mediaNotice"

describe("silentWav", () => {
  it("is a silent 8-bit mono WAV of the asked length", () => {
    const wav = silentWav(10, 8000)
    const view = new DataView(wav.buffer)
    expect(String.fromCharCode(...wav.slice(0, 4), ...wav.slice(8, 12))).toBe("RIFFWAVE")
    expect(view.getUint32(40, true)).toBe(80000)
    expect(wav.length).toBe(80044)
    expect(wav.slice(44).every(v => v === 128)).toBe(true)
  })
})
