import React from "react"
import { readSpot, saveSpot } from "../../../data/readPosition"

const SAVE_DELAY_MS = 400
const SETTLE_MS = 200              // after the reader's own scroll-to-top of a newly opened chapter
const TOP_EDGE_PX = 90             // below the header bar

/** The index of the first paragraph on screen, null when none is. */
export function firstBlockOnScreen(root: HTMLElement): number | null {
  for (const el of root.querySelectorAll<HTMLElement>("[data-block-index]")) {
    const box = el.getBoundingClientRect()
    if (box.bottom > TOP_EDGE_PX && box.top < window.innerHeight && box.right > 0 && box.left < window.innerWidth) {
      return Number(el.dataset.blockIndex)
    }
  }
  return null
}

/** Remembers the paragraph on screen and goes back to it the next time the book is opened. */
export function useReadingPosition({ bookId, chapter, bodyRef, ready, suppress = false, setToast }: {
  bookId: string
  chapter: number
  bodyRef: React.RefObject<HTMLElement | null>
  ready: boolean
  /** Opened at a specific spot (a saved highlight): stay there. */
  suppress?: boolean
  setToast?: (message: string) => void
}) {
  // what was saved when the book was opened, until it is applied: scrolling on the way must not replace it first
  const pending = React.useRef<{ bookId: string; spot: ReturnType<typeof readSpot> } | null>(null)
  if (pending.current?.bookId !== bookId) {
    pending.current = { bookId, spot: suppress ? null : readSpot(bookId, "read") }
  }

  React.useEffect(() => {
    const spot = pending.current?.spot
    if (!ready || !spot || spot.chapter !== chapter) return
    const timer = setTimeout(() => {
      if (pending.current) pending.current.spot = null
      if (spot.block <= 0) return
      const el = bodyRef.current?.querySelector<HTMLElement>(`[data-block-index="${spot.block}"]`)
      if (!el) return
      el.scrollIntoView({ block: "center" })
      setToast?.("Back to where you stopped")
    }, SETTLE_MS)
    return () => clearTimeout(timer)
  }, [bookId, chapter, ready]) // eslint-disable-line react-hooks/exhaustive-deps

  React.useEffect(() => {
    if (!ready) return
    let timer: ReturnType<typeof setTimeout> | null = null
    function onScroll() {
      if (timer) return
      timer = setTimeout(() => {
        timer = null
        if (pending.current?.spot?.chapter === chapter) return
        const block = bodyRef.current ? firstBlockOnScreen(bodyRef.current) : null
        if (block !== null) saveSpot(bookId, "read", { chapter, block })
      }, SAVE_DELAY_MS)
    }
    document.addEventListener("scroll", onScroll, { capture: true, passive: true })
    return () => {
      document.removeEventListener("scroll", onScroll, { capture: true })
      if (timer) clearTimeout(timer)
    }
  }, [bookId, chapter, ready, bodyRef])
}
