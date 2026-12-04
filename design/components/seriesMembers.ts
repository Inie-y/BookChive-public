import React from "react"

// The loaded library list, shared with every series "+N more" badge so the
// episode popup can be built from data the app already holds. The old popup
// asked Flask (/api/series/detail), which the Worker answers 503 whenever the PC
// is off -- so on the phone the popup was empty (user bug, 2026-10-13).
export const SeriesMembersContext = React.createContext<any[]>([])

// The Library's active sort key: a thread series card shows the first thread by this sort as its big first tweet.
export const SeriesSortContext = React.createContext<string>("recent")

export interface SeriesEpisode {
  file_id: string
  title: string
  views: number
  published_at: string
  /** A thread's first tweet (shown instead of the title in the list). */
  excerpt?: string
}

// Members of one series in reading order. Rows without a numeric seriesOrder go
// last (stable), mirroring seriesNeighborsFor in the reader.
export function seriesEpisodesFromList(books: any[], seriesId: string): SeriesEpisode[] {
  if (!seriesId) return []
  const rank = (b: any) => (typeof b.seriesOrder === "number" && b.seriesOrder >= 0 ? b.seriesOrder : Infinity)
  const members = (books || []).filter(b => b.seriesId === seriesId)
  // Threads have no reading order: newest first, like the card's digest.
  const threads = members.length > 0 && members.every(b => b.contentKind === "thread")
  return members
    .map((b, i) => ({ b, i }))
    .sort((x, y) => threads ? (y.b.modified || 0) - (x.b.modified || 0) : rank(x.b) - rank(y.b) || x.i - y.i)
    .map(({ b }) => ({
      file_id: b.id,
      title: String(b.title || ""),
      views: Number(b.views) || 0,
      published_at: String(b.publishedAt || ""),
      ...(b.contentKind === "thread" ? { excerpt: String(b.excerpt || "") } : {}),
    }))
}
