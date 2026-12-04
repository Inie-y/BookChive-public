import { renderHook, act } from "@testing-library/react"
import { beforeEach, describe, expect, it } from "vitest"
import { useLibraryPage } from "../../design/hooks/useLibraryPage"

// The header's Library button bumps a tick that is part of the reset key: page 5 must fall back to page 1 and the URL
// must lose ?page=5, while an unchanged key (a plain re-render) must not touch the restored page.
describe("useLibraryPage home reset", () => {
  beforeEach(() => window.history.replaceState({}, "", "/library?page=5"))

  it("restores page 5 from the URL and keeps it across a re-render with the same key", () => {
    const { result, rerender } = renderHook(({ key }) => useLibraryPage(key), { initialProps: { key: "All|recent|all|0" } })
    expect(result.current.page).toBe(5)
    rerender({ key: "All|recent|all|0" })
    expect(result.current.page).toBe(5)
  })

  it("goes to page 1 and drops ?page when the home tick changes", () => {
    const { result, rerender } = renderHook(({ key }) => useLibraryPage(key), { initialProps: { key: "All|recent|all|0" } })
    act(() => rerender({ key: "All|recent|all|1" }))
    expect(result.current.page).toBe(1)
    expect(window.location.pathname + window.location.search).toBe("/library")
  })
})
