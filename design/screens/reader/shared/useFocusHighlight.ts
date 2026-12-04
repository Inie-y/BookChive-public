import React from "react"
import { findFocusMarks, type HighlightFocus } from "../../../data/highlightFocus"

const FLASH_CLASS = "reader-mark--focus"
const FLASH_MS = 2400

interface Input {
  /** Highlight to bring into view (set by Notes > Open in reader); null = open normally. */
  focus: HighlightFocus | null | undefined
  /** Called once the jump was tried (found or not), so a later chapter change does not jump again. */
  onDone: () => void
  /** Wraps the rendered chapter text (where the <mark>s live). */
  bodyRef: React.RefObject<HTMLElement | null>
  /** The scroll container; only read in page mode, where it scrolls sideways by whole pages. */
  scrollRef: React.RefObject<HTMLElement | null>
  pageMode: string
  /** False until the chapter text is in the DOM. */
  ready: boolean
}

/**
 * Scrolls the reader to a saved highlight and flashes it. Runs one frame after the chapter is
 * painted: useReaderNavigation's chapter-change layout effect resets scroll to the top first, and
 * this must land after it, not before.
 */
export function useFocusHighlight({ focus, onDone, bodyRef, scrollRef, pageMode, ready }: Input) {
  const doneRef = React.useRef(onDone)
  doneRef.current = onDone

  React.useEffect(() => {
    if (!focus || !ready) return
    const raf = requestAnimationFrame(() => {
      const root = bodyRef.current
      const targets = root ? findFocusMarks(root, focus) : []
      const first = targets[0]
      if (first) {
        const sc = scrollRef.current
        // Page mode lays text out in columns only when the container really overflows sideways; otherwise it
        // scrolls vertically like scroll mode, so decide from the layout, not from the setting alone.
        if (pageMode === "page" && sc && sc.clientWidth > 0 && sc.scrollWidth > sc.clientWidth + 1) {
          // Columns snap to whole pages (scrollLeft = n * width): land on the page that holds the mark.
          const x = first.getBoundingClientRect().left - sc.getBoundingClientRect().left + sc.scrollLeft
          sc.scrollLeft = Math.floor(x / sc.clientWidth) * sc.clientWidth
        } else {
          first.scrollIntoView({ block: "center" })
        }
        targets.forEach(el => el.classList.add(FLASH_CLASS))
        setTimeout(() => targets.forEach(el => el.classList.remove(FLASH_CLASS)), FLASH_MS)
      }
      doneRef.current()
    })
    return () => cancelAnimationFrame(raf)
  }, [focus, ready]) // eslint-disable-line react-hooks/exhaustive-deps
}
