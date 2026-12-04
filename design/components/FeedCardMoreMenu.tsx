import { IconMore } from "../icons"
import { StarredButton } from "./StarredButton"
import React from "react"
import { displayTitle } from "../utils"
import { StarRating } from "../star-rating"
import { useBookActionState } from "../hooks/useBookActionState"
import { useIsDesktop } from "../hooks/useIsDesktop"
import { useTouchOnly } from "../hooks/useHoldForMenu"
import { Popover } from "./Popover"
import { BottomSheet } from "./BottomSheet"
import { CommentEditor, CommentList } from "./CommentList"
import { addComment } from "../data/comments"

// The ONE "..." popup of a book row (library card, search result, detail-page lists): rating, star,
// comments, Edit, Delete. (2026-11-17: the detail page's own file popup was folded into this one.)
//
// 2026-08-29 it was an inline panel expanded under the row. 2026-10-13 (user):
// "not an inline panel that pushes the page down -- use the popup from the
// primitives". So it is the same pair of shared primitives the series "+N more"
// badge uses: an anchored <Popover> on desktop, a <BottomSheet> on a phone, swapped
// by useIsDesktop(). The card row never reflows.
function FeedCardActionPanel({ book, onFix, onDeleteBook, setRating, setComments, toggleStarred, onDone }: any) {
  const { localRating, handleRatingChange } = useBookActionState(book, { setRating })
  const [writing, setWriting] = React.useState(false)

  // Every action closes the popup first-class: the user acted, the menu is done.
  const run = (action?: (b: any) => void) => () => { onDone(); action?.(book) }

  // The comment item swaps the menu: for the editor when there is no comment yet, else for the list, where each one is
  // edited or deleted and more are added.
  const comments = book.comments || []
  if (writing) {
    return (
      <div className="feed-card__action-panel feed-card__action-panel--write" onClick={e => e.stopPropagation()}>
        {comments.length ? (
          <CommentList comments={comments} onChange={next => setComments(book.id, next)} />
        ) : (
          <CommentEditor
            initial=""
            placeholder="Write a comment…"
            onSave={text => { setComments(book.id, addComment(comments, text)); onDone() }}
            onCancel={() => setWriting(false)}
          />
        )}
      </div>
    )
  }

  return (
    <div className="feed-card__action-panel" onClick={e => e.stopPropagation()}>
      {/* the basics: rating + star, Add comment, Edit, Delete. */}
      <div className="feed-card__action-line feed-card__action-line--rating">
        <StarRating value={localRating} onChange={handleRatingChange} size={18} />
        {toggleStarred && (
          // The popup stays open so the star's fill transition is visible; the book prop re-renders with the new `starred`.
          <StarredButton
            icon
            starred={!!book.starred}
            ariaLabel={book.starred ? "Unmark" : "Mark"}
            onToggle={() => toggleStarred(book.id)}
          />
        )}
      </div>
      {setComments && (
        <button type="button" className="dropdown__item feed-card__action-line" onClick={() => setWriting(true)}>
          {book.comments?.length ? "Edit comments" : "Add comment"}
        </button>
      )}
      <button type="button" className="dropdown__item feed-card__action-line" onClick={run(onFix)}>Edit</button>
      {book.sourceUrl && (
        <a className="dropdown__item feed-card__action-line" href={book.sourceUrl} target="_blank" rel="noopener noreferrer" onClick={() => onDone()}>View original</a>
      )}
      {book.contentKind !== "thread" && (
        <a className="dropdown__item feed-card__action-line" href={`/api/download/epub?name=${encodeURIComponent(book.id)}`} download onClick={() => onDone()}>Download</a>
      )}
      <button type="button" className="dropdown__item dropdown__item--danger feed-card__action-line" onClick={run(onDeleteBook)}>Delete</button>
    </div>
  )
}

// `asSheet`: always the bottom sheet (a Portal), never the anchored popup -- for a host that scrolls or clips its content
// (the header search dropdown), where a popup hanging below the last row would be cut off.
export function FeedCardMoreMenu({ book, onFix, onDeleteBook, setRating, setComments, toggleStarred, asSheet = false }: any) {
  // a touch screen gets the sheet however wide it is: its list rows have no "..." to anchor a popup to
  const touch = useTouchOnly()
  const isDesktop = useIsDesktop() && !touch && !asSheet
  const [sheetOpen, setSheetOpen] = React.useState(false)
  const label = displayTitle(book)
  const triggerClass = "feed-card__more icon-btn icon-btn--sm"

  const panel = (done: () => void) => (
    <FeedCardActionPanel
      book={book} onFix={onFix} onDeleteBook={onDeleteBook}
      setRating={setRating} setComments={setComments} toggleStarred={toggleStarred} onDone={done}
    />
  )

  // The card row opens the book on click and React bubbles events through portals
  // too, so anything inside the popup (or the sheet's backdrop) must stop at this
  // wrapper or a press in the menu would also open the book.
  return (
    <span className="feed-card__more-wrap" onClick={e => e.stopPropagation()}>
      {isDesktop ? (
        <Popover
          label={label}
          align="end"
          className="feed-card__more-popover"
          renderTrigger={p => (
            <button type="button" className={triggerClass} aria-label="Book actions" {...p}>
              <IconMore size={16} />
            </button>
          )}
        >
          {close => panel(close)}
        </Popover>
      ) : (
        <>
          <button
            type="button"
            className={triggerClass}
            aria-label="Book actions"
            aria-haspopup="dialog"
            aria-expanded={sheetOpen}
            onClick={() => setSheetOpen(true)}
          >
            <IconMore size={16} />
          </button>
          {sheetOpen && (
            <BottomSheet label={label} onClose={() => setSheetOpen(false)}>
              {panel(() => setSheetOpen(false))}
            </BottomSheet>
          )}
        </>
      )}
    </span>
  )
}
