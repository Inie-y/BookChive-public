import React from "react"
import { setCssVars } from "../../../dom-vars"
import { placeNear, visibleBox } from "../../../popupPlacement"
import { ActionBtn } from "../../../components/ActionBtn"
import { SelPanel, SelDivider, SelActions, SelNoteEditor } from "./SelPanel"

// Selection → highlight toolbar, shared by ArticleReader.tsx and
// ThreadReader.tsx ([Cleaning] TODO — this was ~70 lines of byte-identical
// state/effects/JSX copy-pasted in both files). `handleSelection()` itself
// stays in each reader (the scope-detection logic genuinely differs:
// ArticleReader checks `readBodyRef` containment, ThreadReader walks up to
// the nearest `[data-tweet-idx]` card) -- this hook only owns what was
// actually identical: the toolbar's own state, positioning, commit/fix/
// dismiss actions, and Escape handling.
//
// `storageIndex` is the chapter/tweet index highlights get saved under.
// ArticleReader passes its own `idx` (which always equals
// `highlight.chapter` there); ThreadReader intentionally passes `activeIdx`
// (always 0) rather than `highlight.chapter` (the real tweetIdx) -- every
// read path for thread highlights only ever looks up the single
// `${book.id}::${activeIdx}` key, so storing under tweetIdx would make the
// highlight silently unreadable (see ThreadReader's own commitHighlight
// history). Passing storageIndex as a plain parameter preserves both
// readers' existing behavior exactly.
// On a touch screen the browser (Chrome, Samsung Internet) draws its OWN selection
// menu -- copy / share ... -- as an OS-level overlay just above the selection, the
// exact spot this bar used to take, and no page element can sit on top of it
// (user report 2026-10-13: "the BookChive highlight does not react at all").
// So on touch the bar sits at a fixed spot near the bottom of the screen instead.
export function isTouchSelection(): boolean {
  if (typeof window === "undefined") return false
  const coarse = typeof window.matchMedia === "function" && window.matchMedia("(pointer: coarse)").matches
  return coarse || window.innerWidth < 768
}

export type SelectionBarSpot = { x: number; y: number; placement: "above" | "bottom" }

export function selectionBarSpot(
  rect: { left: number; width: number; top: number },
  touch: boolean = isTouchSelection(),
): SelectionBarSpot {
  if (touch) return { x: 0, y: 0, placement: "bottom" }
  return { x: rect.left + rect.width / 2, y: rect.top - 8, placement: "above" }
}

// Selection listeners shared by both readers (they were two copies of this code).
// Mouse: pointer-up is the signal. Touch: a long-press selection and every drag of
// the native handles fire `selectionchange` ONLY -- the OS owns the gesture, there
// is no touchend/mouseup afterwards -- so that path must always work. The old copy
// skipped selectionchange whenever a pointer-up timer existed and never cleared that
// timer after it fired, so after ANY earlier tap the selectionchange path was dead
// for good and the highlight bar never appeared on the phone.
export function useSelectionEvents(handleSelection: () => void, enabled: boolean) {
  const handlerRef = React.useRef(handleSelection)
  handlerRef.current = handleSelection
  React.useEffect(() => {
    if (!enabled) return
    let pTimer: ReturnType<typeof setTimeout> | null = null
    let cTimer: ReturnType<typeof setTimeout> | null = null
    const run = () => handlerRef.current()
    function onPointerUp() {
      if (cTimer) { clearTimeout(cTimer); cTimer = null }
      if (pTimer) clearTimeout(pTimer)
      pTimer = setTimeout(() => { pTimer = null; run() }, 100)
    }
    function onSelChange() {
      if (pTimer) return                 // a pointer-up handler is about to run anyway
      if (cTimer) clearTimeout(cTimer)
      cTimer = setTimeout(() => { cTimer = null; run() }, 350)
    }
    document.addEventListener("mouseup", onPointerUp)
    document.addEventListener("touchend", onPointerUp)
    document.addEventListener("selectionchange", onSelChange)
    return () => {
      if (pTimer) clearTimeout(pTimer)
      if (cTimer) clearTimeout(cTimer)
      document.removeEventListener("mouseup", onPointerUp)
      document.removeEventListener("touchend", onPointerUp)
      document.removeEventListener("selectionchange", onSelChange)
    }
  }, [enabled])
}

export function useSelectionHighlight({
  storageIndex,
  bookId,
  bookTitle,
  bookAuthor,
  addHighlight,
  onEscapeExtra,
  onSaved,
}: {
  storageIndex: number
  bookId: string
  bookTitle: string
  bookAuthor: string
  addHighlight: (...args: any[]) => any
  onEscapeExtra?: () => void
  /** After a highlight is saved: where it sits, so the caller can open its note editor there. */
  onSaved?: (highlight: any, rect: { left: number; width: number; top: number; bottom: number }) => void
}) {
  const selBarRef = React.useRef<HTMLDivElement>(null)
  const selBarStateRef = React.useRef<any>(null)
  const [selBar, setSelBar] = React.useState<any>(null)
  selBarStateRef.current = selBar

  React.useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setSelBar(null)
        onEscapeExtra?.()
        window.getSelection()?.removeAllRanges()
      }
    }
    window.addEventListener("keydown", onKey, false)
    return () => window.removeEventListener("keydown", onKey, false)
  }, [onEscapeExtra])

  React.useEffect(() => {
    if (!selBar || !selBarRef.current) return
    setCssVars(selBarRef.current, { "--sel-x": `${selBar.x}px`, "--sel-y": `${selBar.y}px` })
  }, [selBar])

  // A finger landing on the bar can make the browser collapse the selection before
  // the click arrives; that must not remove the bar (and the highlight) under the
  // user's finger. Remember when the bar was last touched.
  const barTouchedAt = React.useRef(0)
  React.useEffect(() => {
    const bar = selBarRef.current
    if (!selBar || !bar) return
    const mark = () => { barTouchedAt.current = Date.now() }
    bar.addEventListener("pointerdown", mark, true)
    bar.addEventListener("touchstart", mark, { capture: true, passive: true })
    return () => {
      bar.removeEventListener("pointerdown", mark, true)
      bar.removeEventListener("touchstart", mark, true)
    }
  }, [!!selBar])

  // Called when the selection is gone/invalid: hide the bar unless it is being tapped.
  function dismissIfIdle() {
    if (Date.now() - barTouchedAt.current < 800) return
    if (selBarStateRef.current) setSelBar(null)
  }

  // `withNote`: also open the note editor on the new highlight (the "Note" button); the plain Highlight only saves it.
  function commitHighlight(withNote = false) {
    if (!selBar) return
    const { highlight } = selBar
    const sel = window.getSelection()
    const rect = sel && sel.rangeCount ? sel.getRangeAt(0).getBoundingClientRect() : null
    setSelBar(null); sel?.removeAllRanges()
    const saved = addHighlight(bookId, storageIndex, { ...highlight, bookTitle, bookAuthor }, "")
    if (withNote && saved && rect) onSaved?.(saved, { left: rect.left, width: rect.width, top: rect.top, bottom: rect.bottom })
  }

  return {
    selBarRef, selBarStateRef, selBar, setSelBar,
    commitHighlight, dismissIfIdle,
  }
}

export function SelectionToolbar({
  selBarRef, onHighlight, onNote, placement = "above",
}: {
  selBarRef: React.RefObject<HTMLDivElement | null>
  onHighlight: () => void
  onNote: () => void
  placement?: "above" | "bottom"
}) {
  return (
    <SelPanel ref={selBarRef} layout={placement === "bottom" ? "bottom" : "pill"}
      // Keep focus and the text selection where they are while the bar is pressed.
      onMouseDown={e => e.preventDefault()}>
      <ActionBtn onClick={onHighlight} aria-label="Highlight">Highlight</ActionBtn>
      <SelDivider />
      <ActionBtn onClick={onNote} aria-label="Highlight with a note">Note</ActionBtn>
    </SelPanel>
  )
}

// ── Click an existing highlight → note preview/edit + delete popup ─────────
// [UX][대형] devlogs/DEVLOG-2026-08.md: was a byte-identical ~35 line block
// duplicated in ArticleReader.tsx/ThreadReader.tsx ([Highlight Click P1]/
// [P2]) that only offered delete + "open the full NoteSheet modal" -- reading
// or editing a note required opening a heavy full-viewport sheet every time,
// even to just re-read a note you wrote seconds ago. This hook now also
// carries the note preview/inline-edit state so both readers show it without
// an extra click, and edit short notes without leaving the popup.
//
// `storageIndex` mirrors useSelectionHighlight's own param (see its comment):
// ArticleReader passes `idx`, ThreadReader intentionally passes `activeIdx`.
const NOTE_POPUP_PREVIEW_LIMIT = 120

export function useHighlightNotePopup({
  storageIndex,
  bookId,
  deleteHighlight,
  updateHighlightNote,
}: {
  storageIndex: number
  bookId: string
  deleteHighlight: (...args: any[]) => void
  updateHighlightNote: (...args: any[]) => void
}) {
  const hlBarRef = React.useRef<HTMLDivElement>(null)
  const [hlTarget, setHlTarget] = React.useState<{ x: number; top: number; bottom: number; highlight: any } | null>(null)
  // null = not editing; otherwise the in-progress draft text.
  const [editingNote, setEditingNote] = React.useState<string | null>(null)
  const [noteSheet, setNoteSheet] = React.useState<{ highlight: any } | null>(null)

  // `edit`: open straight on the note editor (a highlight just made).
  function openHighlightPopup(highlight: any, rect: { left: number; width: number; top: number; bottom?: number }, edit = false) {
    setHlTarget({ x: rect.left + rect.width / 2, top: rect.top, bottom: rect.bottom ?? rect.top, highlight })
    setEditingNote(edit ? (highlight.note || "") : null)
  }

  function dismissHighlightPopup() {
    setHlTarget(null)
    setEditingNote(null)
  }

  // Next to the highlight but inside the visible area; re-placed when the popup changes size or the keyboard opens.
  const isEditing = editingNote !== null
  React.useLayoutEffect(() => {
    const el = hlBarRef.current
    if (!hlTarget || !el) return
    const place = () => {
      const { left, top } = placeNear(hlTarget, { width: el.offsetWidth, height: el.offsetHeight }, visibleBox())
      setCssVars(el, { "--hl-left": `${left}px`, "--hl-top": `${top}px` })
    }
    place()
    const vv = window.visualViewport
    vv?.addEventListener("resize", place)
    vv?.addEventListener("scroll", place)
    window.addEventListener("resize", place)
    return () => {
      vv?.removeEventListener("resize", place)
      vv?.removeEventListener("scroll", place)
      window.removeEventListener("resize", place)
    }
  }, [hlTarget, isEditing])

  function deleteActiveHighlight() {
    if (!hlTarget) return
    deleteHighlight(bookId, storageIndex, hlTarget.highlight.id)
    dismissHighlightPopup()
  }

  function startEditingNote() {
    if (!hlTarget) return
    setEditingNote(hlTarget.highlight.note || "")
  }

  function cancelEditingNote() {
    setEditingNote(null)
  }

  function saveEditingNote() {
    if (!hlTarget || editingNote === null) return
    const trimmed = editingNote.trim()
    updateHighlightNote(bookId, storageIndex, hlTarget.highlight.id, trimmed)
    // Keep the popup open, now showing the saved text as the preview again --
    // this is an inline edit, not a detour, so there's nothing to "return" to.
    setHlTarget({ ...hlTarget, highlight: { ...hlTarget.highlight, note: trimmed } })
    setEditingNote(null)
  }

  function openFullNoteSheet() {
    if (!hlTarget) return
    setNoteSheet({ highlight: hlTarget.highlight })
    dismissHighlightPopup()
  }

  return {
    hlBarRef, hlTarget, openHighlightPopup, dismissHighlightPopup,
    editingNote, setEditingNote, startEditingNote, cancelEditingNote, saveEditingNote,
    deleteActiveHighlight,
    noteSheet, setNoteSheet, openFullNoteSheet,
  }
}

export function HighlightNotePopup({
  hlBarRef, highlight,
  editingNote, onChangeEdit, onStartEdit, onCancelEdit, onSaveEdit,
  onDelete, onOpenFull,
}: {
  hlBarRef: React.RefObject<HTMLDivElement | null>
  highlight: any
  editingNote: string | null
  onChangeEdit: (value: string) => void
  onStartEdit: () => void
  onCancelEdit: () => void
  onSaveEdit: () => void
  onDelete: () => void
  onOpenFull: () => void
}) {
  const note: string = highlight.note || ""
  const isEditing = editingNote !== null
  const isLong = note.length > NOTE_POPUP_PREVIEW_LIMIT

  if (isEditing) {
    return (
      <SelPanel ref={hlBarRef} layout="card">
        <SelNoteEditor
          value={editingNote} onChange={onChangeEdit} placeholder="Add your thoughts on this highlight"
          onCancel={onCancelEdit} onSave={onSaveEdit}
        />
      </SelPanel>
    )
  }

  return (
    <SelPanel ref={hlBarRef} layout="card">
      {note && (
        <div className="p p--soft p--compact sel-panel__preview">
          {isLong ? note.slice(0, NOTE_POPUP_PREVIEW_LIMIT) + "…" : note}
        </div>
      )}
      <SelActions>
        <ActionBtn onClick={onStartEdit} aria-label={note ? "Edit note" : "Add note"}>{note ? "Edit" : "Note"}</ActionBtn>
        {isLong && <ActionBtn onClick={onOpenFull}>View all</ActionBtn>}
        <SelDivider />
        <ActionBtn tone="danger" onClick={onDelete} aria-label="Delete highlight">Delete</ActionBtn>
      </SelActions>
    </SelPanel>
  )
}
