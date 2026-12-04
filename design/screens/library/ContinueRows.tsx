import { useUnsaved } from "../../data/offline"
import React from "react"
import { cleanAdultLabel } from "../../components/LibraryCommon"
import { sortBooks } from "../../components/bookSort"
import { lastReadMs } from "../../components/seriesDedupe"
import { horizontalSwipe } from "../../data/swipe"
import { IconChevron } from "../../icons"
import { resolveImageUrl } from "../../reader-utils"

// The "Continue reading" rows: the books the reader was last in, newest first, one per series
// (the volume read last). Item #1 is #1 of the recent sort by construction, so rows and list never disagree.
const CONTINUE_ROWS_MAX = 3

export function pickContinueBooks(books: any[], max = CONTINUE_ROWS_MAX): any[] {
  const seenSeries = new Set<string>()
  const picked: any[] = []
  for (const b of sortBooks(books, "recent")) {
    if (!lastReadMs(b)) break
    if (b.seriesId) {
      if (seenSeries.has(b.seriesId)) continue
      seenSeries.add(b.seriesId)
    }
    picked.push(b)
    if (picked.length >= max) break
  }
  return picked
}

const TONE_COUNT = 6   // matches the .continue-pager__bg--tone[data-tone] rules in library.css

// The same title always gets the same tone, so a book keeps its colour from one visit to the next.
function toneOf(title: string): number {
  let sum = 0
  for (const ch of title) sum = (sum * 31 + ch.codePointAt(0)!) >>> 0
  return sum % TONE_COUNT
}

// A swipe must be this far (px) and mostly sideways: the native scroller version turned every touch into a page change.
const SWIPE_MIN_PX = 72

export function ContinueRows({ books, allBooks = [], openBook }: { books: any[]; allBooks?: any[]; openBook: (b: any, resume?: boolean) => void }) {
  if (!books.length) return null
  return (
    <div className="library-hero">
      <div className="lib-section-head">
        <span className="h3">Continue</span>
      </div>
      <ContinuePager books={books} allBooks={allBooks} openBook={openBook} />
    </div>
  )
}

// One banner row per series, so it stands for the series. What it shows, first that exists: the cover the user set for the
// series, this volume's own cover, a cover of another volume (reading order), a picture inside this volume, a picture inside
// another volume. The same chain for text, image and thread: a thread has no cover, the pictures of its tweets are its "inside".
export function continueCoverOf(book: any, allBooks: any[] = []): string {
  const own = (b: any) => String(b.cover || b.coverImage || b.cover_url || "")
  const inside = (b: any) => String(b.bodyImage || "") || (b.previewImages?.[0] ? resolveImageUrl(b.previewImages[0], b.id, b.imageBase || "") : "")
  if (book.seriesCover) return String(book.seriesCover)
  if (own(book)) return own(book)
  const rank = (b: any) => (typeof b.seriesOrder === "number" && b.seriesOrder >= 0 ? b.seriesOrder : Infinity)
  const members = book.seriesId ? allBooks.filter(b => b.seriesId === book.seriesId).sort((x, y) => rank(x) - rank(y)) : []
  return members.map(own).find(Boolean) || inside(book) || members.map(inside).find(Boolean) || ""
}

// What one book looks like in the banner. Background: its cover, sharp; an adult book's cover is blurred (never shown plainly at the
// top of Home); with no cover the author's picture, blurred (a small picture stretched sharp would be pixelated); with neither, a
// tone taken from the title. The author's picture is the small round on the left (the title's first letter when there is none).
function ContinueFace({ book, allBooks, dir, onOpen }: { book: any; allBooks: any[]; dir: "" | "next" | "prev"; onOpen: () => void }) {
  const cover = continueCoverOf(book, allBooks)
  const avatar = String(book.authorAvatar || "")
  const [coverFailed, setCoverFailed] = React.useState(false)
  const [avatarFailed, setAvatarFailed] = React.useState(false)
  const hasCover = !!cover && !coverFailed
  const hasAvatar = !!avatar && !avatarFailed
  const bgSrc = hasCover ? cover : hasAvatar ? avatar : ""
  const blurred = !!book.adult || !hasCover
  const letter = String(book.title || "").match(/[\p{L}\p{N}]/u)?.[0]?.toUpperCase() || ""
  const bgError = hasCover ? () => setCoverFailed(true) : () => setAvatarFailed(true)
  const unsaved = useUnsaved(book.id)
  return (
    <>
      {bgSrc
        ? <img className={`continue-pager__bg${blurred ? " continue-pager__bg--blur" : ""}`} src={bgSrc} alt="" aria-hidden="true" referrerPolicy="no-referrer" onError={bgError} />
        : <span className="continue-pager__bg continue-pager__bg--tone" data-tone={toneOf(String(book.title || ""))} aria-hidden="true" />}
      <span className="continue-pager__scrim" aria-hidden="true" />
      <button type="button" className={`continue-pager__item${dir ? ` continue-pager__item--${dir}` : ""}${unsaved ? " is-unsaved" : ""}`} onClick={onOpen}>
        <span className="continue-pager__avatar" aria-hidden="true">
          {hasAvatar
            ? <img src={avatar} alt="" referrerPolicy="no-referrer" onError={() => setAvatarFailed(true)} />
            : letter}
        </span>
        <span className="continue-pager__text">
          <span className="continue-pager__title">{cleanAdultLabel(book.title)}</span>
          {book.author && <span className="continue-pager__author">{book.author}</span>}
        </span>
      </button>
    </>
  )
}

function ContinuePager({ books, allBooks, openBook }: { books: any[]; allBooks: any[]; openBook: (b: any, resume?: boolean) => void }) {
  const [index, setIndex] = React.useState(0)
  const [dir, setDir] = React.useState<"" | "next" | "prev">("")
  const start = React.useRef<{ x: number; y: number } | null>(null)
  const swiped = React.useRef(false)
  const at = Math.min(index, books.length - 1)
  const current = books[at]

  function go(move: -1 | 1): boolean {
    const next = Math.min(Math.max(at + move, 0), books.length - 1)
    if (next === at) return false
    setDir(move > 0 ? "next" : "prev")
    setIndex(next)
    return true
  }

  function onTouchEnd(e: React.TouchEvent) {
    const from = start.current
    start.current = null
    if (!from) return
    const t = e.changedTouches[0]
    const move = horizontalSwipe(from, { x: t.clientX, y: t.clientY }, SWIPE_MIN_PX)
    if (!move || Math.abs(t.clientY - from.y) * 1.5 > Math.abs(t.clientX - from.x)) return   // sideways, not a diagonal scroll
    if (!go(move)) return
    swiped.current = true                                      // the click that may follow this touch is not a tap
    window.setTimeout(() => { swiped.current = false }, 400)
  }

  return (
    <div
      className="continue-pager"
      role="group"
      aria-label="Continue reading"
      onTouchStart={e => { start.current = { x: e.touches[0].clientX, y: e.touches[0].clientY }; swiped.current = false }}
      onTouchEnd={onTouchEnd}
      onTouchCancel={() => { start.current = null }}
    >
      <ContinueFace
        key={current.id}
        book={current}
        allBooks={allBooks}
        dir={dir}
        onOpen={() => { if (swiped.current) { swiped.current = false; return } openBook(current, true) }}
      />
      {books.length > 1 && (
        <div className="continue-pager__nav">
          <button type="button" className="continue-pager__arrow continue-pager__arrow--prev" aria-label="Previous book" disabled={at === 0} onClick={() => go(-1)}>
            <IconChevron size={14} />
          </button>
          <span className="continue-pager__count">{at + 1}/{books.length}</span>
          <button type="button" className="continue-pager__arrow" aria-label="Next book" disabled={at === books.length - 1} onClick={() => go(1)}>
            <IconChevron size={14} />
          </button>
        </div>
      )}
    </div>
  )
}
