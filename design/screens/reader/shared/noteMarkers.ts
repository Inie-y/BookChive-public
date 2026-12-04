import React from "react"

const NOTE_MARKS = "mark.reader-mark[data-note]"

/**
 * One note marker per highlight that has a note. A highlight over several lines / paragraphs is drawn as several <mark>s (one per
 * block), all carrying the note; only the LAST of them, in reading order, gets `data-note-marker` (reader.css draws the icon there)
 * and the others lose it. Idempotent: run it after any change to the marks.
 */
export function markNoteMarkers(root: ParentNode): void {
  const marks = Array.from(root.querySelectorAll<HTMLElement>(NOTE_MARKS))
  const lastOf = new Map<string, HTMLElement>()
  for (const mark of marks) {
    const id = mark.getAttribute("data-id")
    if (id) lastOf.set(id, mark)                                  // a later mark of the same highlight replaces the earlier
  }
  for (const mark of marks) {
    const wanted = lastOf.get(mark.getAttribute("data-id") ?? "") === mark
    if (wanted !== mark.hasAttribute("data-note-marker")) mark.toggleAttribute("data-note-marker", wanted)
  }
  // a mark whose note was removed keeps no marker
  root.querySelectorAll<HTMLElement>("mark.reader-mark[data-note-marker]:not([data-note])").forEach(m => m.removeAttribute("data-note-marker"))
}

/** Keeps the markers right while the reader re-renders (a chapter opens, a note is added / edited / deleted). */
export function useNoteMarkers(): void {
  React.useEffect(() => {
    let frame = 0
    const run = () => { frame = 0; markNoteMarkers(document) }
    const schedule = () => { if (!frame) frame = requestAnimationFrame(run) }
    // Only structure and the note attribute: the marker attribute this writes is not observed, so it cannot trigger itself.
    const observer = new MutationObserver(schedule)
    observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["data-note"] })
    schedule()
    return () => { observer.disconnect(); if (frame) cancelAnimationFrame(frame) }
  }, [])
}
