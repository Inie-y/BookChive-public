// The service worker must not hide an expired Cloudflare Access login behind saved data.
import { readFileSync } from "node:fs"
import { describe, expect, it, vi } from "vitest"

const SOURCE = readFileSync("web/service-worker.js", "utf8")

function load(network: () => Promise<any>, postMessage = vi.fn()) {
  const listeners: Record<string, (e: any) => void> = {}
  const navigate = vi.fn(() => Promise.resolve())
  const self = {
    addEventListener: (type: string, fn: (e: any) => void) => { listeners[type] = fn },
    skipWaiting: () => {},
    clients: { claim: () => {}, matchAll: () => Promise.resolve([{ url: "https://x.test/library", navigate, postMessage }]) },
  }
  const saved = { saved: true }
  const caches = { match: vi.fn(() => Promise.resolve(saved)), open: () => Promise.resolve({ put: () => {} }), keys: () => Promise.resolve([]) }
  class FakeRequest { constructor(public from: any, public init?: any) {} }
  new Function("self", "caches", "fetch", "location", "Request", SOURCE)(self, caches, network, { origin: "https://x.test" }, FakeRequest)
  const request = async (path: string, mode = "cors") => {
    const waits: Promise<unknown>[] = []
    let answer: Promise<any> | undefined
    listeners.fetch({
      request: { url: `https://x.test${path}`, method: "GET", mode },
      respondWith: (p: Promise<any>) => { answer = p },
      waitUntil: (p: Promise<unknown>) => { waits.push(p) },
    })
    const response = await answer
    await Promise.all(waits)
    return response
  }
  return { request, navigate, saved }
}

describe("service worker with an expired login", () => {
  const redirect = () => Promise.resolve({ type: "opaqueredirect", ok: false, status: 0 })

  it("answers data requests with 401 and reopens the window", async () => {
    const sw = load(redirect)
    const res = await sw.request("/api/library/version")
    expect(res.status).toBe(401)
    expect(sw.navigate).toHaveBeenCalledWith("https://x.test/library")
    await sw.request("/api/files/output")
    expect(sw.navigate).toHaveBeenCalledTimes(1)          // one reload for a burst of requests
  })
  it("lets a page opening follow the redirect", async () => {
    const sw = load(redirect)
    expect((await sw.request("/library", "navigate")).type).toBe("opaqueredirect")
  })
  it("keeps the saved data when a new build takes over", async () => {
    const listeners: Record<string, (e: any) => void> = {}
    const self = { addEventListener: (t: string, fn: (e: any) => void) => { listeners[t] = fn }, clients: { claim: () => {} } }
    const removed: string[] = []
    const caches = { keys: () => Promise.resolve(["bookchive-vold", "bookchive-data-v1"]), delete: (k: string) => { removed.push(k) } }
    new Function("self", "caches", SOURCE)(self, caches)
    let done: Promise<unknown> | undefined
    listeners.activate!({ waitUntil: (p: Promise<unknown>) => { done = p } })
    await done
    expect(removed).toEqual(["bookchive-vold"])
  })
  it("tells the app when data requests stop being answered", async () => {
    const posted = vi.fn()
    const sw = load(() => Promise.reject(new TypeError("offline")), posted)
    await sw.request("/api/library/version"); await sw.request("/api/files/output")
    expect(posted.mock.calls).toEqual([[{ type: "bc-net", offline: true }]])          // only the change
  })
  it("still uses the saved copy offline", async () => {
    const sw = load(() => Promise.reject(new TypeError("offline")))
    expect(await sw.request("/api/library/version")).toBe(sw.saved)
    expect(await sw.request("/library", "navigate")).toBe(sw.saved)
    expect(sw.navigate).not.toHaveBeenCalled()
  })
})
