import React from "react"
import { OP_QUEUED_EVENT, clearDoneOps, fetchQueuedOps, isWaitingOp } from "../data/queuedOps"
import type { QueuedOp } from "../data/queuedOps"

const POLL_MS = 15_000   // the PC's sync-watch checks the queue about every 20s

// Loads the Worker's op queue once, then refreshes it every 15s ONLY while
// something is still waiting and the tab is visible -- an idle Settings page makes
// no repeat requests. `error` with `items` set means "could not refresh, showing the
// last list"; `error` with `items === null` means the queue is not served here
// (the local Flask app has no /api/ops).
export function useQueuedOps(pollMs: number = POLL_MS) {
  const [items, setItems] = React.useState<QueuedOp[] | null>(null)
  const [error, setError] = React.useState(false)
  const [clearError, setClearError] = React.useState(false)
  const alive = React.useRef(true)

  const load = React.useCallback(async () => {
    try {
      const list = await fetchQueuedOps()
      if (alive.current) { setItems(list); setError(false) }
    } catch {
      if (alive.current) setError(true)
    }
  }, [])

  React.useEffect(() => {
    alive.current = true
    load()
    // an op queued while this page is open: the section appears now, not at the next visit
    const onQueued = () => { void load() }
    window.addEventListener(OP_QUEUED_EVENT, onQueued)
    return () => { alive.current = false; window.removeEventListener(OP_QUEUED_EVENT, onQueued) }
  }, [load])

  const waiting = !!items && items.some(isWaitingOp)
  React.useEffect(() => {
    if (!waiting) return
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") load()
    }, pollMs)
    return () => window.clearInterval(timer)
  }, [waiting, pollMs, load])

  // The refresh icon: delete the finished rows it is showing (Done and Failed; only when there are some), then reload. A failed
  // delete still reloads and is reported through `clearError`; nothing is hidden behind the user's back.
  const refreshAndClear = React.useCallback(async () => {
    let failed = false
    const finished = (items ?? []).filter(op => op.status === "done" || op.status === "failed")
    if (finished.length > 0) {
      try { await clearDoneOps(finished.map(op => op.id)) } catch { failed = true }
    }
    if (alive.current) setClearError(failed)
    await load()
  }, [items, load])

  return { items, error, clearError, refresh: load, refreshAndClear }
}
