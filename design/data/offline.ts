// Whether the app can reach its server, and which books this device can still open when it cannot.
// The service worker says so (web/service-worker.js posts "bc-net" when a data request fails or answers again); the
// browser's own online / offline events cover a device with no network at all.
import React from "react"

const DATA_CACHE = "bookchive-data-v1"       // same name as in web/service-worker.js
const RETRY_MS = 15 * 1000

export interface OfflineState {
  offline: boolean
  saved: ReadonlySet<string> | null          // ids whose text is on this device; null = not known (yet)
}

let state: OfflineState = { offline: false, saved: null }
let retry: ReturnType<typeof setInterval> | undefined
const listeners = new Set<() => void>()

function publish(next: OfflineState) {
  state = next
  listeners.forEach(listener => listener())
}

export async function savedBookIds(): Promise<Set<string> | null> {
  if (typeof caches === "undefined") return null
  try {
    const requests = await (await caches.open(DATA_CACHE)).keys()
    const ids = requests.map(r => new URL(r.url)).filter(u => u.pathname === "/reader/api/book")
    return new Set(ids.map(u => u.searchParams.get("id") || "").filter(Boolean))
  } catch {
    return null
  }
}

export function setOffline(offline: boolean) {
  if (offline === state.offline) return
  clearInterval(retry)
  publish({ offline, saved: null })
  if (!offline) return
  // Nothing else may be asking: a small request finds out when the server answers again.
  retry = setInterval(() => { fetch("/api/library/version").catch(() => {}) }, RETRY_MS)
  void savedBookIds().then(saved => { if (state.offline) publish({ offline: true, saved }) })
}

export const getOfflineState = (): OfflineState => state

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function watchNetwork(): () => void {
  const down = () => setOffline(true)
  const up = () => setOffline(false)
  const told = (event: MessageEvent) => { if (event.data?.type === "bc-net") setOffline(!!event.data.offline) }
  const worker = typeof navigator !== "undefined" ? navigator.serviceWorker : undefined
  window.addEventListener("offline", down)
  window.addEventListener("online", up)
  worker?.addEventListener("message", told)
  worker?.startMessages?.()
  if (navigator.onLine === false) down()
  return () => {
    window.removeEventListener("offline", down)
    window.removeEventListener("online", up)
    worker?.removeEventListener("message", told)
  }
}

export const useOffline = (): OfflineState => React.useSyncExternalStore(subscribe, getOfflineState)

/** True for a book that cannot be opened right now: no connection, and its text was never fetched on this device. */
export function useUnsaved(bookId: string): boolean {
  const { offline, saved } = useOffline()
  return offline && !!saved && !saved.has(bookId)
}
