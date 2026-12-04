import { FeedCard } from "./components/LibraryCards"
import { dedupeSeriesForList } from "./components/seriesDedupe"
import { SeriesMembersContext } from "./components/seriesMembers"

// How many works (a series counts once) the end of a work shows.
const MAX_WORKS = 8

// End-of-work "More from this author": the Library list's own <FeedCard> rows, ONE row per series (a 12-volume series is one
// card with "+11 more", not twelve rows), each with the same "..." popup (rating, star, comments, Edit, Delete). Rows come from the
// live library list when it holds them, so a star or rating just set shows at once.
export function AuthorWorksSection({ works, libraryBooks, onOpenBook, onAuthor, toggleStarred, setRating, setComments, onDeleteBook }: {
  works: any[]
  libraryBooks?: any[]
  onOpenBook: (w: any, jumpToReader?: boolean) => void
  onAuthor?: (author: string, book?: any) => void
  toggleStarred?: (id: string) => void
  setRating?: (id: string, value: number) => void
  setComments?: (id: string, next: any[]) => void
  onDeleteBook?: (book: any) => void
}) {
  if (!works || works.length === 0) return null
  const live = works.map(w => libraryBooks?.find(b => b.id === w.id) ?? w)
  const rows = dedupeSeriesForList(live).slice(0, MAX_WORKS)
  return (
    <section className="reader-author-works">
      <div className="h2">More from this author</div>
      <SeriesMembersContext.Provider value={live}>
        <div>
          {rows.map(w => (
            <FeedCard
              key={w.id}
              book={w}
              onOpen={() => onOpenBook(w, true)}
              onOpenBook={(id: string) => onOpenBook({ id }, false)}
              onFix={(b: any) => onOpenBook(b, false)}
              onDeleteBook={onDeleteBook}
              onAuthor={onAuthor}
              toggleStarred={toggleStarred}
              setRating={setRating}
              setComments={setComments}
            />
          ))}
        </div>
      </SeriesMembersContext.Provider>
    </section>
  )
}
