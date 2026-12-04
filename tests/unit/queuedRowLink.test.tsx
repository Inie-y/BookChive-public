import { render, screen, cleanup } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { QueuedOpsSection } from "../../design/screens/panels/QueuedOpsSection"
import { useQueuedOps } from "../../design/hooks/useQueuedOps"

vi.mock("../../design/hooks/useQueuedOps", () => ({ useQueuedOps: vi.fn() }))

afterEach(cleanup)

const URL_SENT = "https://www.postype.com/@someone/post/123"

function show(result: string) {
  const op = { id: "1", method: "POST", path: "/api/run/add-link", status: "done", result, attempts: 1,
    created_at: 0, updated_at: 0, body: JSON.stringify({ url: URL_SENT, scope: "single" }) }
  vi.mocked(useQueuedOps).mockReturnValue({ items: [op], error: false, clearError: false, refresh: vi.fn(),
    refreshAndClear: vi.fn() } as any)
  render(<QueuedOpsSection />)
}

describe("the original page of a queued link", () => {
  it("is a link on the title", () => {
    show('200 {"status": "saved", "book": {"title": "A saved title"}}')
    const link = screen.getByRole("link", { name: "A saved title" })
    expect(link.getAttribute("href")).toBe(URL_SENT)
    expect(screen.getAllByRole("link")).toHaveLength(1)
  })

  it("is a link on the facts while nothing names the page", () => {
    show("")
    const link = screen.getByRole("link")
    expect(link.getAttribute("href")).toBe(URL_SENT)
    expect(link.textContent).not.toBe("")
    expect(screen.queryByText("Open original")).toBeNull()
  })
})
