import { render, screen, fireEvent, cleanup, act } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { createPortal } from "react-dom"
import { useHoldForMenu } from "../../design/hooks/useHoldForMenu"

let touch = true
beforeEach(() => {
  vi.useFakeTimers()
  window.matchMedia = ((q: string) => ({ matches: q === "(hover: none)" && touch, addEventListener() {}, removeEventListener() {} })) as any
})
afterEach(() => { cleanup(); vi.useRealTimers(); touch = true })

function Row({ onMenu, onOpen }: { onMenu: () => void; onOpen: () => void }) {
  const hold = useHoldForMenu(":scope > .more")
  return (
    <div data-testid="row" onClick={onOpen} {...hold}>
      <span>title</span>
      <button className="more" onClick={e => { e.stopPropagation(); onMenu() }}>more</button>
      {createPortal(<span>in the menu</span>, document.body)}
    </div>
  )
}

const press = (target: Element, ms: number) => {
  fireEvent.pointerDown(target, { pointerType: "touch", clientX: 5, clientY: 5 })
  act(() => { vi.advanceTimersByTime(ms) })
  fireEvent.pointerUp(target)
}
const show = () => {
  const onMenu = vi.fn(), onOpen = vi.fn()
  render(<Row onMenu={onMenu} onOpen={onOpen} />)
  return { onMenu, onOpen }
}

describe("holding a list row on a touch screen", () => {
  it("opens its menu, and the click that ends the hold does not open the book", () => {
    const { onMenu, onOpen } = show()
    press(screen.getByText("title"), 600)
    fireEvent.click(screen.getByText("title"))
    expect(onMenu).toHaveBeenCalledTimes(1)
    expect(onOpen).not.toHaveBeenCalled()
  })

  it("drops the release click that lands outside the row, and only that one", () => {
    show()
    const outside = vi.fn()
    document.body.addEventListener("click", outside)
    press(screen.getByText("title"), 600)
    outside.mockClear()                         // the hold's own click on the button
    fireEvent.click(screen.getByText("in the menu"))
    expect(outside).not.toHaveBeenCalled()
    fireEvent.click(screen.getByText("in the menu"))
    expect(outside).toHaveBeenCalledTimes(1)
    document.body.removeEventListener("click", outside)
  })

  it("leaves a short press to open the book", () => {
    const { onMenu, onOpen } = show()
    press(screen.getByText("title"), 120)
    fireEvent.click(screen.getByText("title"))
    expect(onOpen).toHaveBeenCalledTimes(1)
    expect(onMenu).not.toHaveBeenCalled()
  })

  it("ignores presses inside the open menu", () => {
    const { onMenu } = show()
    press(screen.getByText("in the menu"), 900)
    expect(onMenu).not.toHaveBeenCalled()
  })

  it("does nothing where a pointer can hover", () => {
    touch = false
    const { onMenu } = show()
    press(screen.getByText("title"), 900)
    expect(onMenu).not.toHaveBeenCalled()
  })
})
