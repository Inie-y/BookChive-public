import { render, screen, waitFor, fireEvent } from "@testing-library/react"
import { SeriesImages } from "../../design/screens/series/SeriesImages"

const base = {
  id: "manual:s1", display_title: "Title", display_author: "Author", author_key: "name:author",
  cover: "", has_custom_cover: false, author_avatar: "", has_custom_avatar: false,
}
const png = () => new File([new Uint8Array([137, 80, 78, 71])], "c.png", { type: "image/png" })

function reply(status: number, body: object) {
  return vi.fn(async () => new Response(JSON.stringify(body), { status }))
}
function slotInput(index: number): HTMLInputElement {
  return document.querySelectorAll<HTMLInputElement>('input[type="file"]')[index]
}

afterEach(() => vi.unstubAllGlobals())

describe("SeriesImages", () => {
  it("uploads the picked file as the series cover, then re-reads the series", async () => {
    const fetchMock = reply(200, { ok: true })
    vi.stubGlobal("fetch", fetchMock)
    const onChanged = vi.fn()
    const toast = vi.fn()
    render(<SeriesImages series={base} onChanged={onChanged} setToast={toast} />)
    fireEvent.change(slotInput(0), { target: { files: [png()] } })
    await waitFor(() => expect(onChanged).toHaveBeenCalled())
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe("/api/series/cover")
    const form = init.body as FormData
    expect(form.get("id")).toBe("manual:s1")
    expect((form.get("image") as File).name).toBe("c.png")
    expect(toast).toHaveBeenCalledWith("Cover saved")
  })

  it("uploads the author picture under the author key", async () => {
    const fetchMock = reply(200, { ok: true })
    vi.stubGlobal("fetch", fetchMock)
    render(<SeriesImages series={base} onChanged={vi.fn()} />)
    fireEvent.change(slotInput(1), { target: { files: [png()] } })
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe("/api/author/avatar")
    expect((init.body as FormData).get("author_key")).toBe("name:author")
  })

  it("offers Remove only for a picture the user set, and asks before deleting it", async () => {
    const fetchMock = reply(200, { ok: true })
    vi.stubGlobal("fetch", fetchMock)
    const { rerender } = render(<SeriesImages series={base} onChanged={vi.fn()} />)
    expect(screen.queryByText("Remove")).toBeNull()
    rerender(<SeriesImages series={{ ...base, has_custom_cover: true }} onChanged={vi.fn()} />)
    fireEvent.click(screen.getByText("Remove"))
    expect(fetchMock).not.toHaveBeenCalled()                      // confirmation first
    fireEvent.click(screen.getByText("Delete"))
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe("/api/series/cover/delete")
    expect(JSON.parse(String(init.body))).toEqual({ id: "manual:s1" })
  })

  it("shows the server's reason and does not re-read when the upload is refused", async () => {
    vi.stubGlobal("fetch", reply(400, { error: "not a readable image" }))
    const onChanged = vi.fn()
    const toast = vi.fn()
    render(<SeriesImages series={base} onChanged={onChanged} setToast={toast} />)
    fireEvent.change(slotInput(0), { target: { files: [png()] } })
    await waitFor(() => expect(toast).toHaveBeenCalledWith("Cover failed: not a readable image"))
    expect(onChanged).not.toHaveBeenCalled()
  })

  it("says the PC is off instead of a bare 'offline'", async () => {
    vi.stubGlobal("fetch", reply(503, { error: "offline" }))
    const toast = vi.fn()
    render(<SeriesImages series={base} onChanged={vi.fn()} setToast={toast} />)
    fireEvent.change(slotInput(0), { target: { files: [png()] } })
    await waitFor(() => expect(toast).toHaveBeenCalled())
    expect(String(toast.mock.calls[0][0])).toContain("the PC is off")
  })

  it("refuses an oversized file before sending anything, and disables the author slot without an author", async () => {
    const fetchMock = reply(200, {})
    vi.stubGlobal("fetch", fetchMock)
    const toast = vi.fn()
    render(<SeriesImages series={{ ...base, author_key: "" }} onChanged={vi.fn()} setToast={toast} />)
    const big = new File([new Uint8Array(13 * 1024 * 1024)], "big.png", { type: "image/png" })
    fireEvent.change(slotInput(0), { target: { files: [big] } })
    await waitFor(() => expect(toast).toHaveBeenCalledWith("Cover failed: image is larger than 12 MB"))
    expect(fetchMock).not.toHaveBeenCalled()
    expect((screen.getAllByText("Set")[1] as HTMLButtonElement).disabled).toBe(true)
  })
})
