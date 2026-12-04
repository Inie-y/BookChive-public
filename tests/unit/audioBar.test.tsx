// @vitest-environment jsdom
import { cleanup, fireEvent, render } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { AudioBar } from "../../design/screens/reader/shared/AudioBar"

const audio = () => ({
  playAudio: vi.fn(), pauseAudio: vi.fn(), stopAudio: vi.fn(), skipParagraph: vi.fn(), changeRate: vi.fn(),
  changeVoice: vi.fn(), voiceNote: "",
})

describe("the reader's audio bar", () => {
  beforeEach(() => {
    // a phone: the voice row opens as a sheet
    window.matchMedia = ((query: string) => ({
      matches: query.includes("max-width"), addEventListener() {}, removeEventListener() {},
    })) as any
  })
  afterEach(cleanup)

  it("starts small and opens speed, voice and stop when its title is pressed", () => {
    const player = audio()
    const view = render(<AudioBar audio={player} audioState="playing" rate={1} title="아니고" author="미작" />)
    expect(view.getByText("미작")).toBeTruthy()
    expect(view.queryByLabelText("Speed")).toBeNull()
    expect(view.queryByText("Stop reading")).toBeNull()
    fireEvent.click(view.getByLabelText("Pause"))
    fireEvent.click(view.getByLabelText("Next paragraph"))
    expect(player.pauseAudio).toHaveBeenCalled()
    expect(player.skipParagraph).toHaveBeenCalledWith(1)
    fireEvent.click(view.getByLabelText("Show reading settings"))
    expect(view.getByLabelText("Speed")).toBeTruthy()
    expect(view.getByText("Voice")).toBeTruthy()
    fireEvent.click(view.getByText("Stop reading"))
    expect(player.stopAudio).toHaveBeenCalled()
  })
})
