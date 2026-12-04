import React from "react"

const MIN_GAP_MS = 15_000

// Calls `onResume` when the app comes back to the screen (switching apps / tabs), at most once per MIN_GAP_MS.
export function useResumeRefresh(onResume: () => void): void {
  const latest = React.useRef(onResume)
  React.useEffect(() => { latest.current = onResume })

  React.useEffect(() => {
    let last = Date.now()                       // the app has just loaded
    const check = () => {
      if (document.visibilityState !== "visible" || Date.now() - last < MIN_GAP_MS) return
      last = Date.now()
      latest.current()
    }
    document.addEventListener("visibilitychange", check)
    window.addEventListener("online", check)
    return () => {
      document.removeEventListener("visibilitychange", check)
      window.removeEventListener("online", check)
    }
  }, [])
}
