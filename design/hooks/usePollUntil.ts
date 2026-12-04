import React from "react"

interface PollOptions {
  intervalMs?: number
  timeoutMs?: number
  onTimeout?: () => void
}

// Polls `fetcher()` every `intervalMs` until `stopWhen(result)` returns true,
// then calls `onSettled(result)` and stops. `timeoutMs`/`onTimeout` give up
// after a fixed window if the expected outcome never shows up, instead of
// polling forever. One caller = one independent poll loop; call `start()`
// again from a different component for a second, unrelated poll.
//
// [Cleaning] Was two hand-rolled, near-identical setInterval/setTimeout/ref
// implementations in PlatformSection.tsx (`startPolling`/`stopPolling` for
// /api/platform/status, `pollDiagResult`/`stopDiagPolling` for
// /api/jobs/<id>/result) that had to be kept in sync by hand every time
// either grew a new case.
export function usePollUntil<T>() {
  const intervalRef = React.useRef<ReturnType<typeof setInterval> | null>(null)
  const timeoutRef = React.useRef<ReturnType<typeof setTimeout> | null>(null)

  const stop = React.useCallback(() => {
    if (intervalRef.current) { clearInterval(intervalRef.current); intervalRef.current = null }
    if (timeoutRef.current) { clearTimeout(timeoutRef.current); timeoutRef.current = null }
  }, [])

  const start = React.useCallback((
    fetcher: () => Promise<T>,
    stopWhen: (result: T) => boolean,
    onSettled: (result: T) => void,
    opts: PollOptions = {},
  ) => {
    if (intervalRef.current) return
    const { intervalMs = 500, timeoutMs, onTimeout } = opts
    intervalRef.current = setInterval(() => {
      fetcher().then(result => {
        if (stopWhen(result)) {
          stop()
          onSettled(result)
        }
      }).catch(() => {})
    }, intervalMs)
    if (timeoutMs != null) {
      timeoutRef.current = setTimeout(() => {
        if (intervalRef.current) {
          stop()
          onTimeout?.()
        }
      }, timeoutMs)
    }
  }, [stop])

  // Unmount cleanup -- callers that also want cleanup on some other
  // condition (e.g. a prop change) still call stop() explicitly themselves.
  React.useEffect(() => () => stop(), [stop])

  return { start, stop }
}
