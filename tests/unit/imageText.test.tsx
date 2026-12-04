// @vitest-environment jsdom
import { cleanup, fireEvent, render, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { guessOcrLanguage, tidyText } from "../../design/data/imageText"
import { ImageTextSheet } from "../../design/screens/reader/shared/ImageTextSheet"

const worker = {
  setParameters: vi.fn(async () => {}), terminate: vi.fn(),
  recognize: vi.fn(async () => ({ data: { text: "几 乎 所 有 强 者\n" } })),
}
const createWorker = vi.fn(async (..._args: unknown[]) => worker)
vi.mock("tesseract.js", () => ({ createWorker: (...args: unknown[]) => createWorker(...args) }))

describe("text extracted from a picture", () => {
  beforeEach(() => {
    window.matchMedia = ((query: string) => ({
      matches: query.includes("max-width"), addEventListener() {}, removeEventListener() {},
    })) as any
    globalThis.fetch = vi.fn(async () => ({ ok: true, blob: async () => new Blob() })) as any
  })
  afterEach(cleanup)

  it("starts with the language of the book", () => {
    expect(guessOcrLanguage("几乎所有强者 徐跑跑")).toBe("chi_sim+eng")
    expect(guessOcrLanguage("환승연애 No.33")).toBe("kor+eng")
    expect(guessOcrLanguage("The Strongest People")).toBe("eng")
  })

  it("drops the spaces between Chinese characters and joins wrapped lines, not short ones", () => {
    expect(tidyText("强 大 不 是 从 此 听 不 见 ， 而\n是 拥有 筛选 声音 的 能 力\n\n明白 :关注 别人")).toBe(
      "强大不是从此听不见，而是拥有筛选声音的能力\n\n明白:关注别人")
    expect(tidyText("Being strong does not mean tuning\nout all voices. It means the\n\n지우: 왜\n하람: 그냥 보고 싶어서 왔어")).toBe(
      "Being strong does not mean tuning out all voices. It means the\n\n지우: 왜\n하람: 그냥 보고 싶어서 왔어")
  })

  it("shows what was read and ends the engine", async () => {
    const view = render(<ImageTextSheet src="/a.webp" hint="几乎所有" onClose={() => {}} />)
    await waitFor(() => expect((view.baseElement.querySelector("textarea") as HTMLTextAreaElement)?.value).toBe("几乎所有强者"))
    expect(createWorker.mock.calls[0][0]).toBe("chi_sim+eng")
    expect(worker.terminate).toHaveBeenCalled()
    const written = vi.fn(async () => {})
    Object.assign(navigator, { clipboard: { writeText: written } })
    fireEvent.click(view.getByText("Copy"))
    await waitFor(() => expect(view.getByText("Copied")).toBeTruthy())
    expect(written).toHaveBeenCalledWith("几乎所有强者")
  })
})
