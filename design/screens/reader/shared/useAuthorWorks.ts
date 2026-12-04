import React from "react"
import { normalizeBook } from "../../../data/libraryClient"

interface UseAuthorWorksResult {
  authorWorks: any[]
}

// authorWorksOpen/setAuthorWorksOpen (a toggle-sidebar visibility flag)
// removed 2026-09-04 -- the reader no longer has a collapsible "author's
// other works" sidebar to toggle; the section now always renders inline
// at the end of the work (see ArticleReader.tsx/ThreadReader.tsx), same
// as BookDetailScreen's DetOtherWorksSection never needed a show/hide
// state either. User-flagged fragmentation cleanup, see devlogs/TODO.md.
export function useAuthorWorks(book: any): UseAuthorWorksResult {
  const [authorWorks, setAuthorWorks] = React.useState<any[]>([])

  React.useEffect(() => {
    if (!book.author) return
    setAuthorWorks([])
    fetch(`/api/author/${encodeURIComponent(book.author)}/works?exclude=${encodeURIComponent(book.id)}&limit=60`)
      .then(r => r.ok ? r.json() : { items: [] })
      // Run each result through the SAME normalizeBook() the main library
      // list uses (design/data/libraryClient.ts), not the raw API record --
      // without this, FeedCard's excerpt/views fields read undefined even
      // though the backend now sends them (same fix DetSimilarSection got
      // in BookDetailScreen.tsx, 2026-09-04).
      .then(d => setAuthorWorks(
        (d.items || []).map((it: any) => normalizeBook(it))
          // the other volumes of the series being read are not "more from this author"
          .filter((w: any) => !(book.seriesId && w.seriesId === book.seriesId)),
      ))
      .catch(() => {})
  }, [book.id, book.author, book.seriesId])

  return { authorWorks }
}
