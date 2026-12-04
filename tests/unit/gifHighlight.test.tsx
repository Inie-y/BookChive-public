import { act, cleanup, fireEvent, render } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { GifVideo } from "../../design/reader-media"

describe("holding a GIF in the reader", () => {
  beforeEach(() => {
    vi.useFakeTimers()
    ;(globalThis as any).IntersectionObserver = class { observe() {} disconnect() {} }
  })
  afterEach(() => { cleanup(); vi.useRealTimers() })

  const hold = (el: Element) => { fireEvent.pointerDown(el, { pointerType: "touch" }); act(() => { vi.advanceTimersByTime(600) }) }

  it("offers to save a clip under its still picture", () => {
    const onLongPress = vi.fn()
    const view = render(<GifVideo src="/a/gif_001.mp4" poster="/a/gif_001_poster.webp" onLongPress={onLongPress} />)
    hold(view.container.querySelector("video")!)
    expect(onLongPress).toHaveBeenCalledWith("/a/gif_001_poster.webp", expect.anything(), "/a/gif_001.mp4")
  })

  it("saves a raw .gif as a picture and marks a saved one", () => {
    const onLongPress = vi.fn()
    const view = render(<GifVideo src="/a/x.gif" onLongPress={onLongPress} highlights={[{ imageUrl: "/a/x.gif" }]} />)
    const img = view.container.querySelector("img")!
    expect(img.className).toContain("is-saved")
    hold(img)
    expect(onLongPress).toHaveBeenCalledWith("/a/x.gif", expect.anything())
  })

  it("marks a saved clip", () => {
    const view = render(<GifVideo src="/a/b.mp4" highlights={[{ imageUrl: "/a/b.mp4" }]} />)
    expect(view.container.querySelector("video")!.className).toContain("is-saved")
  })
})
