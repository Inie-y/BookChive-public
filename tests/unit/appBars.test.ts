import { cleanup, renderHook, waitFor } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { useAppBars } from "../../design/hooks/useAppBars"

describe("the Android app's system bars", () => {
  afterEach(() => {
    cleanup()
    delete (window as any).BookChiveApp
    delete (window as any).__bcAppKey
    document.documentElement.removeAttribute("style")
    document.documentElement.removeAttribute("data-theme")
    document.documentElement.removeAttribute("data-reader-chrome")
  })

  it("follow the page's background, and the reader's footer decides the navigation bar", async () => {
    const bars = vi.fn()
    ;(window as any).BookChiveApp = { bars }
    document.documentElement.style.setProperty("--bg", "#FFFFFF")
    const view = renderHook(({ reading }) => useAppBars(reading), { initialProps: { reading: false } })
    expect(bars).not.toHaveBeenCalled()                       // the key is not there yet
    ;(window as any).__bcAppKey = "k"
    await waitFor(() => expect(bars).toHaveBeenLastCalledWith("k", "#FFFFFF", false))

    view.rerender({ reading: true })
    expect(bars).toHaveBeenLastCalledWith("k", "#FFFFFF", false)          // shown until reading down
    document.documentElement.dataset.readerChrome = "hidden"
    await waitFor(() => expect(bars).toHaveBeenLastCalledWith("k", "#FFFFFF", true))

    document.documentElement.style.setProperty("--bg", "#141312")
    document.documentElement.dataset.theme = "dark"
    await waitFor(() => expect(bars).toHaveBeenLastCalledWith("k", "#141312", true))
  })

  it("does nothing with an older app or a browser", () => {
    ;(window as any).BookChiveApp = {}
    expect(() => renderHook(() => useAppBars(true))).not.toThrow()
  })
})
