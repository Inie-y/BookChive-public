import React from "react"
import { Modal, ModalBody } from "../../../components/Modal"
import { CommentList } from "../../../components/CommentList"
import { StarRating } from "../../../star-rating"
import { IconPlus } from "../../../icons"

// The reader menu's rating and comments: both belong to the book, so they are given without leaving the page.
export function BookOpinionItems({ book, setRating, onComment, onDone }: {
  book: any
  setRating?: (id: string, value: number) => void
  onComment?: () => void
  onDone: () => void
}) {
  const count = book?.comments?.length || 0
  return (
    <>
      {setRating && (
        <div className="reader-menu__rating">
          <StarRating value={book.rating || 0} size={22} onChange={(value: number) => setRating(book.id, value)} />
        </div>
      )}
      {onComment && (
        <button className="dropdown__item" role="menuitem" onClick={() => { onDone(); onComment() }}>
          <IconPlus size={18} />
          <span>{count ? `Comments (${count})` : "Write a comment"}</span>
        </button>
      )}
    </>
  )
}

export function BookCommentDialog({ book, setComments, onClose }: {
  book: any
  setComments: (id: string, comments: any[]) => void
  onClose: () => void
}) {
  const [adding, setAdding] = React.useState(!book.comments?.length)
  return (
    <Modal title="Comments" size="md" onClose={onClose}>
      <ModalBody>
        <CommentList comments={book.comments ?? []} onChange={next => setComments(book.id, next)}
          adding={adding} onAddingChange={setAdding} sheetActions />
      </ModalBody>
    </Modal>
  )
}
