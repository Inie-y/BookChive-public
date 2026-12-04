// The Android app's back button closes what is open on top (a sheet, a dialog, a picture) before it leaves the screen:
// MainActivity.onBackPressed asks window.__bcBack() first. Each layer registers while it is open; the newest closes first.
import React from "react"

const layers: Array<() => void> = []

export function closeTopLayer(): boolean {
  const top = layers[layers.length - 1]
  if (!top) return false
  top()
  return true
}

if (typeof window !== "undefined") (window as any).__bcBack = closeTopLayer

export function useBackLayer(close: () => void, open = true): void {
  const latest = React.useRef(close)
  React.useEffect(() => { latest.current = close })
  React.useEffect(() => {
    if (!open) return
    const layer = () => latest.current()
    layers.push(layer)
    return () => {
      const at = layers.lastIndexOf(layer)
      if (at >= 0) layers.splice(at, 1)
    }
  }, [open])
}
