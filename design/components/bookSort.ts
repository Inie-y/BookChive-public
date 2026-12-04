import { displayedViewCount } from "../utils"
import { lastReadMs } from "./seriesDedupe"

// The Library's sort policy, one place: the list and the thread series card (first thread = first by the same sort).

// The sort menu, in menu order. Recent is first because it is the default.
export const SORT_OPTIONS = [
  { value: "recent",   en: "Recent" },
  { value: "added",    en: "Added" },
  { value: "released", en: "New release" },
  { value: "popular",  en: "Popular" },
  { value: "rating",   en: "Rating" },
]

/** A saved key that is no longer in the menu (the removed "title" / "progress") falls back to Recent. */
export function normalizeSortKey(key: unknown): string {
  return SORT_OPTIONS.some(o => o.value === key) ? String(key) : "recent"
}

// ms epoch the book was added here: `firstAddedAt` is ms, the fallback `modified` is SECONDS.
const addedMs = (b: any): number => b?.firstAddedAt || (b?.modified || 0) * 1000
// "New release" = when the work was first published (publishedAt); a file with no date (generic web pages) is ranked by
// the day it was added, which is the only date it has. That can overstate how new an old page is, never understate it.
const releaseMs = (b: any): number => Date.parse(b?.publishedAt || "") || addedMs(b)

/** Newest release date of every series in `books`: the list shows one row per series, so a series ranks by its newest member. */
export function latestReleaseBySeries(books: any[]): Map<string, number> {
  const latest = new Map<string, number>()
  for (const b of books) {
    if (b.seriesId) latest.set(b.seriesId, Math.max(latest.get(b.seriesId) || 0, releaseMs(b)))
  }
  return latest
}

export function ratingBucket(book: any) {
  const rating = Math.round(Number(book?.rating || 0) * 2) / 2
  return Math.max(0, Math.min(5, rating))
}

/** withinSeries: compare members of ONE series, so Popular uses each book's own views (the series total is the same on every member). */
export function sortBooks(books: any[], sortKey: any, opts: { withinSeries?: boolean; seriesRelease?: Map<string, number> } = {}) {
  const arr = [...books]
  const views = opts.withinSeries ? (b: any) => b.views || 0 : displayedViewCount
  switch (sortKey) {
    case "added":    return arr.sort((a, b) => addedMs(b) - addedMs(a))
    case "released": {
      const release = (b: any) => (b.seriesId && opts.seriesRelease?.get(b.seriesId)) || releaseMs(b)
      return arr.sort((a, b) => (release(b) - release(a)) || (addedMs(b) - addedMs(a)))
    }
    case "popular":  return arr.sort((a, b) => {
      // A series row is sorted by its aggregate seriesViewCount, like every card (raw views sank an 80k series below a 5k one-shot).
      const byViews = views(b) - views(a)
      if (byViews) return byViews
      const byModified = (b.modified || 0) - (a.modified || 0)
      if (byModified) return byModified
      return (a.title || "").localeCompare(b.title || "", "ko")
    })
    case "rating":   return arr.sort((a, b) => {
      const byRating = ratingBucket(b) - ratingBucket(a)
      if (byRating) return byRating
      const byModified = (b.modified || 0) - (a.modified || 0)
      if (byModified) return byModified
      return (a.title || "").localeCompare(b.title || "", "ko")
    })
    case "recent":
    default:
      // Strictly by when the reader was last opened (progress plays no part); never-opened books follow, newest file first.
      return arr.sort((a, b) => (lastReadMs(b) - lastReadMs(a)) || ((b.modified || 0) - (a.modified || 0)))
  }
}
