import React from "react"
import { useOffline, watchNetwork } from "../data/offline"

// Says that the app is showing what this device saved, and what the dimmed rows mean.
// Always mounted, so the network is watched on every screen; `hidden` in the reader, where its footer sits.
export function OfflineBar({ hidden = false }: { hidden?: boolean }) {
  const { offline } = useOffline()
  React.useEffect(() => watchNetwork(), [])
  if (!offline || hidden) return null
  return <div className="offline-bar" role="status">Offline · dimmed books are not saved on this device</div>
}
