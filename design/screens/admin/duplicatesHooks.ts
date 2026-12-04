import React from "react"
import type { Book } from "../../types"
import { isPcOffline } from "../../data/pcOffline"
import { findUncertainPairs } from "./duplicates"
import type { DuplicatePair, DuplicateUnit } from "./duplicates"

// The behavior of the Admin Dupes tab that is not drawing: loading its own list, asking the server about pairs the list cannot decide,
// and the two "Keep" actions. Split out of tabs/DuplicatesTab.tsx (2026-10-21) when the component passed the ESLint complexity budget.

type AdoptMetadata = (fromId: string, toId: string, options?: { facts?: boolean }) => Promise<{ adopted: string[]; queued?: boolean }>
type CompareTexts = (pairs: [string, string][]) => Promise<{ same: string[]; unreadable: number }>

/** The tab's own, fresh list (see DuplicatesTab's `loadBooks`) and the list to compare: while it loads nothing is compared. */
export function useDupesSource(loadBooks: (() => Promise<Book[]>) | undefined, books: Book[]) {
  const [loaded, setLoaded] = React.useState<Book[] | null>(null)
  const [loading, setLoading] = React.useState(!!loadBooks)
  const [loadError, setLoadError] = React.useState("")
  const load = React.useCallback(async () => {
    if (!loadBooks) return
    setLoading(true); setLoadError("")
    try { setLoaded(await loadBooks()) }
    catch (e: any) { setLoadError(String(e?.message || e)) }
    finally { setLoading(false) }
  }, [loadBooks])
  const loadRef = React.useRef(load)
  loadRef.current = load
  React.useEffect(() => { void loadRef.current() }, [])
  // While the tab's own list is loading nothing is compared: the app's list (`books`) may differ from it, and showing pairs
  // from it only to replace them a moment later looked like cards that "appear and disappear". `books` is the fallback only
  // when there is no own list to load, or loading failed.
  const source = loaded ?? (loadBooks && loading ? [] : books)
  return { source, loaded, loading, loadError }
}

/** Same title + author + comparable size but a different opening (a whole-work file with a site banner next to the same work split
 *  into chapters): the server reads both texts. A pair is listed once it confirmed "same text". */
export function useServerVerifiedPairs(visibleBooks: Book[], dismissed: ReadonlySet<string>, compareTexts: CompareTexts) {
  const uncertain = React.useMemo(() => findUncertainPairs(visibleBooks), [visibleBooks])
  const [verified, setVerified] = React.useState<Set<string>>(new Set())
  const [compareNote, setCompareNote] = React.useState("")
  const asked = React.useRef<Set<string>>(new Set())
  React.useEffect(() => {
    const todo = uncertain.filter(p => !dismissed.has(p.key) && !asked.current.has(p.key))
    if (todo.length === 0) return
    todo.forEach(p => asked.current.add(p.key))
    let alive = true
    compareTexts(todo.map(p => [p.a.rep.id, p.b.rep.id] as [string, string])).then(({ same, unreadable }) => {
      if (!alive) return
      if (same.length) setVerified(prev => new Set([...prev, ...same]))
      setCompareNote(unreadable ? `${unreadable} unreadable` : "")
    }).catch((e: any) => {
      todo.forEach(p => asked.current.delete(p.key))            // a failed check is retried the next time the tab opens
      if (alive && !isPcOffline(e)) setCompareNote("Unavailable")
    })
    return () => { alive = false }
  }, [uncertain, dismissed, compareTexts])
  const confirmedByText = React.useMemo(() => uncertain.filter((p: DuplicatePair) => verified.has(p.key)), [uncertain, verified])
  return { verified, compareNote, confirmedByText }
}

// The server's list of what it moved ("adopted") in the user's words; the facts (date, views ...) keep their own names.
const USER_DATA_LABEL: Record<string, string> = {
  highlights: "highlights", notes: "notes", bookmarks: "bookmarks", rating: "rating", comments: "comment", bookmarked: "star",
}
const movedUserData = (adopted: string[]): string[] => adopted.filter(k => k in USER_DATA_LABEL).map(k => USER_DATA_LABEL[k])
const queuedNote = (queued?: boolean): string => (queued ? " (queued)" : "")
const reasonOf = (e: any): string => String(e?.message || e)

/** The two Keep actions. Nothing is trashed unless the copy being replaced handed over what it carries first. */
export function useDuplicateKeep(onDelete: (ids: string[]) => void, adoptMetadata: AdoptMetadata) {
  const [notice, setNotice] = React.useState("")
  // Ids the user chose to remove. Their pairs leave the screen at the click, not when the server has answered (moving the user's
  // data takes seconds on a big library). It also covers a queued delete: the book stays in the list until the PC applies it, and
  // a second click would queue a delete that fails with "book not found".
  const [removed, setRemoved] = React.useState<Set<string>>(new Set())
  const idsOf = (unit: DuplicateUnit) => unit.books.map(b => b.id)
  const hide = (unit: DuplicateUnit) => setRemoved(prev => new Set([...prev, ...idsOf(unit)]))
  const unhide = (unit: DuplicateUnit) => setRemoved(prev => new Set([...prev].filter(id => !idsOf(unit).includes(id))))
  const drop = (unit: DuplicateUnit) => { hide(unit); onDelete(idsOf(unit)) }
  // A failed action brings its pair back and names the copy: several can be in flight at once.
  const fail = (unit: DuplicateUnit, e: unknown) => { unhide(unit); setNotice(`Failed: ${unit.rep.title}: ${reasonOf(e)}`) }
  // Keep `keep`, copy its missing info from `other`, then trash `other` (all its members). If copying the info fails nothing is
  // trashed: losing the other copy's facts is the one thing this button must not do. The user's own data (highlights, notes,
  // bookmarks, rating, comment) moves along on the server.
  const keepAndFill = async (keep: DuplicateUnit, other: DuplicateUnit) => {
    hide(other)
    try {
      const { adopted, queued } = await adoptMetadata(other.rep.id, keep.rep.id)
      setNotice(adopted.length ? `Took ${adopted.join(", ")}${queuedNote(queued)}` : "")
      drop(other)
    } catch (e: any) {
      fail(other, e)
    }
  }
  // "Keep this one": the copy about to be replaced may carry highlights, notes, bookmarks, a rating or a comment: they move to the
  // kept copy FIRST, automatically (single files; a series has no one record to receive them). If that fails nothing is trashed.
  const keepOnly = async (keep: DuplicateUnit, other: DuplicateUnit) => {
    if (keep.kind !== "file" || other.kind !== "file") { drop(other); return }
    hide(other)
    try {
      const { adopted, queued } = await adoptMetadata(other.rep.id, keep.rep.id, { facts: false })
      const moved = movedUserData(adopted)
      if (moved.length) setNotice(`Moved ${moved.join(", ")}${queuedNote(queued)}`)
      drop(other)
    } catch (e: any) {
      fail(other, e)
    }
  }
  return { notice, removed, keepAndFill, keepOnly }
}

const DISMISSED_KEY = "bc_dup_dismissed"

function loadDismissed(): Set<string> {
  try { return new Set(JSON.parse(localStorage.getItem(DISMISSED_KEY) || "[]")) } catch { return new Set() }
}
function saveDismissed(keys: Set<string>) {
  try { localStorage.setItem(DISMISSED_KEY, JSON.stringify([...keys])) } catch { /* private mode: dismissal lasts this session */ }
}

/** The pairs the user marked "Not duplicates" (remembered in this browser); "Not duplicates" can be a slip, so they can be restored. */
export function useDismissedPairs() {
  const [dismissed, setDismissed] = React.useState<Set<string>>(loadDismissed)
  const change = (update: (next: Set<string>) => void) => {
    const next = new Set(dismissed)
    update(next)
    saveDismissed(next)
    setDismissed(next)
  }
  return { dismissed, dismiss: (key: string) => change(n => n.add(key)), restore: (key: string) => change(n => n.delete(key)) }
}
