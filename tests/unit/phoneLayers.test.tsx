import { act, cleanup, fireEvent, render } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { Popover } from "../../design/components/Popover"
import { SettingRow } from "../../design/components/SettingRow"
import { Modal } from "../../design/components/Modal"
import { closeTopLayer } from "../../design/data/backLayers"

function screen(phone: boolean) {
  window.matchMedia = ((query: string) => ({
    matches: query.includes("max-width") ? phone : !phone, addEventListener() {}, removeEventListener() {},
  })) as any
}

describe("menus, settings and the back button on a phone", () => {
  afterEach(cleanup)

  it("shows a popover as a titled bottom sheet that the back button closes", () => {
    screen(true)
    const rowClick = vi.fn()
    const view = render(
      <div onClick={rowClick}>
        <Popover label="Sort" renderTrigger={p => <button {...p}>open</button>}>
          {() => <button className="dropdown__item">Recent</button>}
        </Popover>
      </div>,
    )
    fireEvent.click(view.getByText("open"))
    expect(document.querySelector(".sheet-card--panel .sheet-title")?.textContent).toBe("Sort")
    expect(document.querySelector(".popover")).toBeNull()
    rowClick.mockClear()
    fireEvent.mouseDown(view.getByText("Recent"))
    fireEvent.click(view.getByText("Recent"))
    expect(view.getByText("Recent")).toBeTruthy()                 // a press inside keeps the sheet
    expect(rowClick).not.toHaveBeenCalled()                       // and does not reach the row around the trigger
    act(() => { expect(closeTopLayer()).toBe(true) })
    expect(view.queryByText("Recent")).toBeNull()
    expect(closeTopLayer()).toBe(false)
  })

  it("keeps the anchored popover on a wide screen", () => {
    screen(false)
    const view = render(<Popover label="Sort" renderTrigger={p => <button {...p}>open</button>}>x</Popover>)
    fireEvent.click(view.getByText("open"))
    expect(document.querySelector(".popover")).toBeTruthy()
    expect(document.querySelector(".sheet")).toBeNull()
  })

  it("closes the newest layer first", () => {
    screen(true)
    const first = vi.fn(), second = vi.fn()
    render(<Modal onClose={first} label="a">a</Modal>)
    render(<Modal onClose={second} label="b">b</Modal>)
    act(() => { closeTopLayer() })
    expect(second).toHaveBeenCalledTimes(1)
    expect(first).not.toHaveBeenCalled()
  })

  it("shows every setting as a value row that opens its list, two-value ones included", () => {
    screen(true)
    const change = vi.fn()
    const view = render(<>
      <SettingRow label="Autoplay GIFs" value="on" options={[["on", "On"], ["off", "Off"]]} onChange={change} />
      <SettingRow label="Theme" value="light" options={[["light", "Light"], ["dark", "Dark"]]} onChange={change} />
    </>)
    expect(view.queryByRole("switch")).toBeNull()
    expect(view.queryByRole("radio")).toBeNull()
    fireEvent.click(view.getByRole("button", { name: /Theme/ }))
    fireEvent.click(view.getByRole("option", { name: "Dark" }))
    expect(change).toHaveBeenLastCalledWith("dark")
  })

  it("unfolds a longer list inside a dialog instead of stacking a sheet", () => {
    screen(true)
    const view = render(<Modal onClose={() => {}} title="Reading">
      <SettingRow label="Font" value="a" options={[["a", "A"], ["b", "B"], ["c", "C"]]} onChange={() => {}} />
    </Modal>)
    fireEvent.click(view.getByText("Font"))
    expect(document.querySelector(".setting-row__inline")).toBeTruthy()
    expect(document.querySelector(".sheet")).toBeNull()
  })
})
