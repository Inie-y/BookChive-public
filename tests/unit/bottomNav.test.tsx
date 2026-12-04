import { render, screen, fireEvent, cleanup } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { BottomNav, hasBottomNav } from "../../design/components/BottomNav"

afterEach(cleanup)

describe("the app's bottom bar", () => {
  it("goes to a section in one tap and marks the one shown", () => {
    const onNav = vi.fn()
    render(<BottomNav section="library" onNav={onNav} />)
    expect(screen.getByRole("button", { name: "Library" }).getAttribute("aria-current")).toBe("page")
    fireEvent.click(screen.getByRole("button", { name: "Notes" }))
    expect(onNav.mock.calls).toEqual([["notes"]])
  })

  it("is for the Android app only, and leaves the reader, the editor and the search page alone", () => {
    expect(hasBottomNav("library")).toBe(false)                 // a browser, on a phone too
    ;(window as any).BookChiveApp = {}
    for (const shown of ["library", "notes", "management", "detail", "author"]) expect(hasBottomNav(shown)).toBe(true)
    for (const hidden of ["reader", "edit", "search"]) expect(hasBottomNav(hidden)).toBe(false)
    delete (window as any).BookChiveApp
  })
})
