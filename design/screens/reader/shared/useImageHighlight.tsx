import React from "react"
import { ActionBtn } from "../../../components/ActionBtn"
import { SelPanel, SelDivider } from "./SelPanel"
import { ImageTextSheet } from "./ImageTextSheet"

type Rect = { left: number; width: number; top: number; bottom?: number }

interface Input {
  bookId: string
  bookTitle: string
  bookAuthor: string
  storageIndex: number
  /** Highlights of the open chapter (an already saved image opens its note popup instead). */
  highlights: any[]
  addHighlight: (...args: any[]) => any
  /** Opens the note popup next to an image; `edit` opens it on the note editor. */
  openHighlightPopup: (highlight: any, rect: Rect, edit?: boolean) => void
}

/** Long-press on an image: save it as a highlight ("Note" also opens its note editor) or extract its text; a saved one
 *  opens its note popup. */
export function useImageHighlight({
  bookId, bookTitle, bookAuthor, storageIndex, highlights, addHighlight, openHighlightPopup,
}: Input) {
  const barRef = React.useRef<HTMLDivElement>(null)
  const [pending, setPending] = React.useState<{ src: string; video?: string; rect: Rect } | null>(null)

  const close = React.useCallback(() => setPending(null), [])
  const [textOf, setTextOf] = React.useState<string | null>(null)      // the picture whose text is being extracted

  // A tall image starts above the screen: keep the popup inside it.
  function popupRect(rect: DOMRect): Rect {
    const top = Math.min(Math.max(rect.top, 120), window.innerHeight - 40)
    return { left: rect.left, width: rect.width, top, bottom: Math.max(top, Math.min(rect.bottom, window.innerHeight)) }
  }

  /** `video`: the clip of a GIF whose still picture is `imgSrc`. */
  function onImageLongPress(imgSrc: string, rect: DOMRect, video?: string) {
    const saved = highlights.find(h => h.imageUrl === imgSrc)
    if (saved) { openHighlightPopup(saved, popupRect(rect)); return }
    setPending({ src: imgSrc, video, rect: popupRect(rect) })
  }

  function save(withNote = false) {
    if (!pending) return
    const clip = pending.video ? { videoUrl: pending.video } : {}
    const item = addHighlight(bookId, storageIndex, { imageUrl: pending.src, ...clip, selected_text: "", bookTitle, bookAuthor }, "")
    const { rect } = pending
    close()
    if (withNote && item) openHighlightPopup(item, rect, true)
  }

  function extractText() {
    if (!pending) return
    setTextOf(pending.src)
    close()
  }

  React.useEffect(() => {
    if (!pending) return
    const onDown = (e: PointerEvent) => { if (!barRef.current?.contains(e.target as Node)) close() }
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") close() }
    document.addEventListener("pointerdown", onDown)
    window.addEventListener("keydown", onKey)
    return () => {
      document.removeEventListener("pointerdown", onDown)
      window.removeEventListener("keydown", onKey)
    }
  }, [pending, close])

  return {
    open: pending !== null, barRef, onImageLongPress, save, extractText,
    clip: Boolean(pending?.video), textOf, closeText: () => setTextOf(null), hint: `${bookTitle} ${bookAuthor}`,
  }
}

export function ImageHighlightBar({ hl }: { hl: ReturnType<typeof useImageHighlight> }) {
  return (
    <>
      {hl.open && (
        <SelPanel ref={hl.barRef} layout="bottom">
          <ActionBtn onClick={() => hl.save()} aria-label="Highlight image">Highlight</ActionBtn>
          <SelDivider />
          <ActionBtn onClick={() => hl.save(true)} aria-label="Highlight image with a note">Note</ActionBtn>
          {!hl.clip && (
            <>
              <SelDivider />
              <ActionBtn onClick={hl.extractText} aria-label="Extract text from the image">Extract text</ActionBtn>
            </>
          )}
        </SelPanel>
      )}
      {hl.textOf && <ImageTextSheet key={hl.textOf} src={hl.textOf} hint={hl.hint} onClose={hl.closeText} />}
    </>
  )
}
