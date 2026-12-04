// The rating and the comments belong to the SERIES: saving one for a book updates every loaded file of its series at once
// (a thread is the exception: it is its own).

type SeriesBook = { id: string; seriesId?: string; contentKind?: string }

/** The ids of every loaded file in `bookId`'s series (itself included); just [bookId] for a one-shot. */
export function seriesIdsOf(books: SeriesBook[], bookId: string): string[] {
  const book = books.find(b => b.id === bookId)
  if (book?.contentKind === "thread") return [bookId]   // the threads of a series differ: each keeps its own rating and comments
  const seriesId = book?.seriesId
  return seriesId ? books.filter(b => b.seriesId === seriesId).map(b => b.id) : [bookId]
}
