import { act, cleanup, render, screen } from "@testing-library/react"
import React from "react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { OfflineBar } from "../../design/components/OfflineBar"
import { savedBookIds, setOffline, useUnsaved } from "../../design/data/offline"

const cached = ["https://x.test/reader/api/book?id=postype_1", "https://x.test/api/files/output?offset=0"]
const stubCache = () => vi.stubGlobal("caches", { open: () => Promise.resolve({ keys: () => Promise.resolve(cached.map(url => ({ url }))) }) })
const Row = ({ id }: { id: string }) => <span>{`${id}:${useUnsaved(id) ? "unsaved" : "ok"}`}</span>

afterEach(() => { cleanup(); act(() => setOffline(false)); vi.unstubAllGlobals() })

describe("offline", () => {
  it("knows the books whose text is on the device", async () => {
    stubCache()
    expect([...(await savedBookIds())!]).toEqual(["postype_1"])
  })
  it("shows the line and marks the other books only while offline", async () => {
    stubCache()
    render(<><OfflineBar /><Row id="postype_1" /><Row id="postype_2" /></>)
    expect(screen.queryByRole("status")).toBeNull()
    await act(async () => { setOffline(true) })
    expect(screen.getByRole("status").textContent).toContain("Offline")
    expect(screen.getByText("postype_1:ok")).toBeTruthy()
    expect(screen.getByText("postype_2:unsaved")).toBeTruthy()
    act(() => setOffline(false))
    expect(screen.getByText("postype_2:ok")).toBeTruthy()
  })
})
