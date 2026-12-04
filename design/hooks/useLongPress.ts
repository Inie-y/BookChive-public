import React from "react"

const LONG_PRESS_MS = 500
const MOVE_TOLERANCE_PX = 10

/** Pointer handlers that fire `onLongPress(rect)` after a still hold; a scroll or drag cancels it. */
export function useLongPress(onLongPress?: (rect: DOMRect) => void) {
  const timer = React.useRef<ReturnType<typeof setTimeout> | null>(null)
  const start = React.useRef({ x: 0, y: 0 })
  const fired = React.useRef(false)
  const byTouch = React.useRef(false)

  const cancel = () => {
    if (timer.current !== null) clearTimeout(timer.current)
    timer.current = null
  }
  React.useEffect(() => cancel, [])

  if (!onLongPress) return {}
  return {
    onPointerDown: (e: React.PointerEvent<HTMLElement>) => {
      fired.current = false
      byTouch.current = e.pointerType !== "mouse"
      start.current = { x: e.clientX, y: e.clientY }
      const el = e.currentTarget
      cancel()
      timer.current = setTimeout(() => {
        timer.current = null
        fired.current = true
        onLongPress(el.getBoundingClientRect())
      }, LONG_PRESS_MS)
    },
    onPointerMove: (e: React.PointerEvent<HTMLElement>) => {
      if (Math.hypot(e.clientX - start.current.x, e.clientY - start.current.y) > MOVE_TOLERANCE_PX) cancel()
    },
    onPointerUp: cancel,
    onPointerCancel: cancel,
    onPointerLeave: cancel,
    // A touch hold would open the browser's image menu; a mouse right-click keeps it.
    onContextMenu: (e: React.MouseEvent) => { if (byTouch.current || fired.current) e.preventDefault() },
    // The click that ends a long press must not also turn the page.
    onClickCapture: (e: React.MouseEvent) => {
      if (!fired.current) return
      fired.current = false
      e.preventDefault()
      e.stopPropagation()
    },
  }
}
