import React from "react"
import type { LinkCardBlock } from "../../../reader-utils"

/** The loaded library, so a card for a post that is already here opens it in the app (provided by ReaderScreen). */
export const LinkCardLibraryContext = React.createContext<{ books: any[]; openBook?: (book: any, read?: boolean) => void }>({ books: [] })

const postId = (url: unknown) => String(url ?? "").match(/postype\.com\/(?:.*\/)?post\/(\d+)/)?.[1] ?? ""

/** The library entry the card links to: by post id, else (a short posty.pe link) by the same title and author. */
export function libraryBookForCard(books: any[], card: LinkCardBlock): any | null {
  const id = postId(card.url)
  if (id) return books.find(b => postId(b.source_url || b.sourceUrl) === id) ?? null
  const same = books.filter(b => b.title === card.title && !!card.author && b.author === card.author)
  return same.length === 1 ? same[0] : null
}

// A post linked inside a post. Built from the series rows' picture + text layout (.thread-row__*) on the flat .memo-box.
export function LinkCard({ card }: { card: LinkCardBlock }) {
  const { books, openBook } = React.useContext(LinkCardLibraryContext)
  const book = openBook ? libraryBookForCard(books, card) : null
  const picture = card.image ? `/api/proxy/image?url=${encodeURIComponent(card.image)}` : book?.cover || ""
  const meta = [card.subtitle, card.author].filter(Boolean).join(" · ")
  const face = (
    <>
      {picture && (
        <span className="thread-row__media">
          <span className="feed-card__image-strip"><img src={picture} alt="" loading="lazy" referrerPolicy="no-referrer" /></span>
        </span>
      )}
      <span className="thread-row__body">
        <strong className="p p--sm">{card.title}</strong>
        {meta && <span className="p p--faint p--sm">{meta}</span>}
        {card.description && <span className="p p--soft p--sm thread-row__text">{card.description}</span>}
      </span>
    </>
  )
  return (
    <div className="memo-box">
      {book ? (
        <div className="thread-row__open" role="button" tabIndex={0}
          onClick={() => openBook?.(book, true)}
          onKeyDown={e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openBook?.(book, true) } }}>
          {face}
        </div>
      ) : (
        <a className="thread-row__open" href={card.url} target="_blank" rel="noreferrer">{face}</a>
      )}
    </div>
  )
}
