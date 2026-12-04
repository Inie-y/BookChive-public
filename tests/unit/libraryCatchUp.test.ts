import { beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("../../design/data/libraryClient", () => ({ apiFetchLibraryVersion: vi.fn(), apiLoadLibraryDelta: vi.fn() }))
vi.mock("../../design/data/libraryCache", () => ({ loadLibraryCache: vi.fn(), saveLibraryCache: vi.fn() }))

import { catchUpLibrary } from "../../design/data/libraryCatchUp"
import { apiFetchLibraryVersion, apiLoadLibraryDelta } from "../../design/data/libraryClient"
import { loadLibraryCache } from "../../design/data/libraryCache"

const kept = { version: "2:100", complete: true, books: [], total: 2, chunks: 1, nextOffset: 2 }

describe("catchUpLibrary", () => {
  const apply = vi.fn(), reload = vi.fn()
  beforeEach(() => { vi.resetAllMocks(); vi.mocked(loadLibraryCache).mockResolvedValue(kept) })

  it("does nothing while the version is the same or unknown", async () => {
    for (const version of ["2:100", null]) {
      vi.mocked(apiFetchLibraryVersion).mockResolvedValue(version)
      expect(await catchUpLibrary(apply, reload)).toBe("current")
    }
    expect(apiLoadLibraryDelta).not.toHaveBeenCalled()
  })
  it("applies only the changed rows when the version moved", async () => {
    vi.mocked(apiFetchLibraryVersion).mockResolvedValue("3:200")
    vi.mocked(apiLoadLibraryDelta).mockResolvedValue({ books: [], total: 3, version: "3:200" })
    expect(await catchUpLibrary(apply, reload)).toBe("updated")
    expect(apply).toHaveBeenCalledWith([], 3)
    expect(reload).not.toHaveBeenCalled()
  })
  it("loads the whole list when a delta is not possible", async () => {
    vi.mocked(apiFetchLibraryVersion).mockResolvedValue("3:200")
    vi.mocked(apiLoadLibraryDelta).mockResolvedValue(null)
    expect(await catchUpLibrary(apply, reload)).toBe("reloaded")
    expect(reload).toHaveBeenCalled()
  })
  it("waits while the first walk is still filling the list", async () => {
    vi.mocked(apiFetchLibraryVersion).mockResolvedValue("3:200")
    vi.mocked(loadLibraryCache).mockResolvedValue({ ...kept, complete: false })
    expect(await catchUpLibrary(apply, reload)).toBe("current")
  })
})
