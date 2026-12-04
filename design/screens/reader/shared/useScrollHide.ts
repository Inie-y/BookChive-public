// The reader's footer (and with it the Android app's navigation bar) steps aside while reading down and comes back on
// the way up.
import React from "react"

const MOVE_PX = 8
const AFTER_RESIZE_MS = 350

// Showing or hiding the phone's navigation bar resizes the page, which scrolls it by itself: those scrolls are not the
// reader's, and answering them would show and hide the bar for ever.
let resizedAt = -Infinity
if (typeof window !== "undefined") window.addEventListener("resize", () => { resizedAt = performance.now() })
export const justResized = (): boolean => performance.now() - resizedAt < AFTER_RESIZE_MS

export function useScrollHide(): boolean {
  const [hidden, setHidden] = React.useState(false)
  React.useEffect(() => {
    let last = window.scrollY
    const onScroll = () => {
      const top = window.scrollY
      const delta = top - last
      last = top
      if (top <= 0) setHidden(false)
      else if (Math.abs(delta) >= MOVE_PX && !justResized()) setHidden(delta > 0)
    }
    window.addEventListener("scroll", onScroll, { passive: true })
    return () => window.removeEventListener("scroll", onScroll)
  }, [])
  return hidden
}
