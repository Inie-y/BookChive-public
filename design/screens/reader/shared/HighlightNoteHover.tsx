import React from "react"
import { setCssVars } from "../../../dom-vars"
import { useNoteMarkers } from "./noteMarkers"

const HOVER_DELAY_MS = 200
const MARK_SELECTOR = "mark.reader-mark[data-note]"
const GAP = 6
const EDGE = 8

interface Shown { text: string; left: number; top: number; bottom: number }

/**
 * A mouse (not a touch screen) pointing at a saved highlight that has a memo shows the memo in a small card beside it.
 * Every screen shows a note icon after a highlight that has a note (reader.css); a touch screen has no hover, so there a tap opens the
 * note popup instead.
 * One instance listens on the whole document, so both readers share it (mounted in ReaderOverlays).
 */
export function HighlightNoteHover() {
  useNoteMarkers()                                          // one note marker per highlight, on its last mark (noteMarkers.ts)
  const cardRef = React.useRef<HTMLDivElement>(null)
  const [shown, setShown] = React.useState<Shown | null>(null)

  React.useEffect(() => {
    if (!window.matchMedia("(hover: hover)").matches) return
    let timer = 0
    const hide = () => { window.clearTimeout(timer); setShown(null) }
    const markOf = (target: EventTarget | null) => (target instanceof Element ? target.closest<HTMLElement>(MARK_SELECTOR) : null)

    const over = (e: MouseEvent) => {
      window.clearTimeout(timer)
      const mark = markOf(e.target)
      if (!mark) { setShown(null); return }
      // A highlight that wraps over several lines is several boxes: the card sits at the one under the pointer.
      const boxes = Array.from(mark.getClientRects())
      const box = boxes.find(r => e.clientY >= r.top && e.clientY <= r.bottom && e.clientX >= r.left && e.clientX <= r.right) ?? boxes[0]
      if (!box) return
      timer = window.setTimeout(() => setShown({ text: mark.dataset.note || "", left: box.left, top: box.top, bottom: box.bottom }), HOVER_DELAY_MS)
    }

    document.addEventListener("mouseover", over)
    document.addEventListener("mousedown", hide)         // a click opens the note popup instead
    document.addEventListener("keydown", hide)
    document.addEventListener("scroll", hide, true)      // capture: the reader's own scroller does not bubble
    document.documentElement.addEventListener("mouseleave", hide)
    return () => {
      window.clearTimeout(timer)
      document.removeEventListener("mouseover", over)
      document.removeEventListener("mousedown", hide)
      document.removeEventListener("keydown", hide)
      document.removeEventListener("scroll", hide, true)
      document.documentElement.removeEventListener("mouseleave", hide)
    }
  }, [])

  // Under the highlight, inside the window; above it when there is no room below.
  React.useLayoutEffect(() => {
    const card = cardRef.current
    if (!shown || !card) return
    const left = Math.max(EDGE, Math.min(shown.left, window.innerWidth - card.offsetWidth - EDGE))
    const below = shown.bottom + GAP
    const top = below + card.offsetHeight > window.innerHeight - EDGE ? Math.max(EDGE, shown.top - card.offsetHeight - GAP) : below
    setCssVars(card, { "--note-left": `${left}px`, "--note-top": `${top}px` })
  }, [shown])

  if (!shown) return null
  return <div ref={cardRef} className="reader-note-card" role="tooltip">{shown.text}</div>
}
