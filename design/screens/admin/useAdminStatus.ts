import React from "react"
import { backoffDelay } from "../../data/pcOffline"
import { apiFetch } from "./adminApi"

const RUNNING_MS = 1000    // a job is running: keep the status feeling live
const IDLE_MS = 3000       // idle: save requests
const MAX_BACKOFF_MS = 30000
const HIDDEN_MS = 5000     // background tab: no request, just look again later

/** GET /api/status for the Management screen. While the PC is unreachable (your-domain.example answers 503 offline) it
 *  backs off 3 s -> 6 s -> ... -> 30 s instead of failing every 2-3 s, and a hidden tab makes no request at all. */
export function useAdminStatus() {
  const [status, setStatus] = React.useState<any>(null)
  React.useEffect(() => {
    let alive = true
    let timer: ReturnType<typeof setTimeout> | undefined
    let failures = 0
    async function poll() {
      let nextMs: number
      if (typeof document !== "undefined" && document.hidden) {
        nextMs = HIDDEN_MS
      } else {
        try {
          const sd = await apiFetch("/api/status")
          if (!alive) return
          failures = 0
          setStatus(sd)
          nextMs = sd?.running ? RUNNING_MS : IDLE_MS
        } catch {
          if (!alive) return
          failures += 1
          nextMs = backoffDelay(failures, IDLE_MS, MAX_BACKOFF_MS)
        }
      }
      if (alive) timer = setTimeout(poll, nextMs)
    }
    void poll()
    return () => { alive = false; if (timer) clearTimeout(timer) }
  }, [])
  return { status, setStatus }
}
