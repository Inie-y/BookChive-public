import React from "react"

// Subscribes to the "bc_refresh" BroadcastChannel and calls `onRefresh()`
// whenever another tab posts {type: "refresh"} -- the publish side
// (adminApi.notifyRefresh()) was already a shared helper; the subscribe side
// was hand-rolled separately in app.tsx and series/index.tsx with the same
// 4-step new/try-catch/onmessage/close(cleanup) pattern (devlogs/TODO.md
// [Dup]). Keeps `onRefresh` in a ref so the subscription never needs to be
// torn down and rebuilt just because the callback identity changed on
// re-render (app.tsx already did this by hand; series/index.tsx didn't --
// this closes that gap too).
export function useBroadcastRefresh(onRefresh: () => void): void {
  const onRefreshRef = React.useRef(onRefresh)
  React.useEffect(() => { onRefreshRef.current = onRefresh })

  React.useEffect(() => {
    let ch: BroadcastChannel | undefined
    try {
      ch = new BroadcastChannel("bc_refresh")
      ch.onmessage = (e) => { if (e.data?.type === "refresh") onRefreshRef.current() }
    } catch {}
    return () => { try { ch?.close() } catch {} }
  }, [])
}
