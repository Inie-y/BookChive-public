import React from "react"
import { OP_QUEUED_EVENT } from "../data/queuedOps"

// Shows the "queued" message whenever any fetch helper announces a queued write -- except while `quiet` (the Management screen:
// the queue is shown once, in Settings > Queued operations, and only when it exists).
export function useOpQueuedToast(setToast: (msg: string) => void, quiet = false) {
  React.useEffect(() => {
    if (quiet) return
    const onQueued = (e: Event) => setToast(String((e as CustomEvent).detail || ""))
    window.addEventListener(OP_QUEUED_EVENT, onQueued)
    return () => window.removeEventListener(OP_QUEUED_EVENT, onQueued)
  }, [setToast, quiet])
}
