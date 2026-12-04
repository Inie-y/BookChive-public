import { act, cleanup, render } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { PullToRefresh } from "../../design/components/PullToRefresh"

function touch(type: string, x: number, y: number, target: EventTarget = document.body) {
  const event = new Event(type, { bubbles: true })
  Object.defineProperty(event, "touches", { value: type === "touchend" ? [] : [{ clientX: x, clientY: y }] })
  act(() => { target.dispatchEvent(event) })
}

function drag(toX: number, toY: number, target?: EventTarget) {
  touch("touchstart", 100, 100, target)
  touch("touchmove", toX, toY, target)
  touch("touchend", toX, toY, target)
  act(() => { vi.advanceTimersByTime(200) })
}

describe("pull to refresh in the installed app", () => {
  beforeEach(() => { vi.useFakeTimers(); (window as any).BookChiveApp = {}; (window as any).scrollY = 0 })
  afterEach(() => { cleanup(); vi.useRealTimers(); delete (window as any).BookChiveApp; document.body.innerHTML = "" })

  it("reloads after a long pull from the top, showing the spinner", () => {
    const onRefresh = vi.fn()
    const view = render(<PullToRefresh onRefresh={onRefresh} />)
    drag(100, 300)
    expect(onRefresh).toHaveBeenCalledTimes(1)
    expect(view.getByRole("status").getAttribute("aria-label")).toBe("Refreshing")
  })

  it("does nothing for a short pull, a sideways swipe or a scrolled page", () => {
    const onRefresh = vi.fn()
    render(<PullToRefresh onRefresh={onRefresh} />)
    drag(100, 180)
    drag(400, 300)
    ;(window as any).scrollY = 50
    drag(100, 400)
    expect(onRefresh).not.toHaveBeenCalled()
  })

  it("leaves an open sheet alone", () => {
    const onRefresh = vi.fn()
    render(<PullToRefresh onRefresh={onRefresh} />)
    const sheet = document.createElement("div")
    sheet.setAttribute("role", "dialog")
    document.body.appendChild(sheet)
    drag(100, 400, sheet)
    expect(onRefresh).not.toHaveBeenCalled()
  })

  it("is off in a browser tab, which has its own", () => {
    delete (window as any).BookChiveApp
    const onRefresh = vi.fn()
    render(<PullToRefresh onRefresh={onRefresh} />)
    drag(100, 400)
    expect(onRefresh).not.toHaveBeenCalled()
  })
})
