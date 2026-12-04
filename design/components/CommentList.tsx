import React from "react"
import type { BookComment } from "../types"
import { MAX_COMMENT_LEN, addComment, deleteComment, editComment } from "../data/comments"
import { IconEdit, IconPlus, IconTrash } from "../icons"
import { BottomSheet } from "./BottomSheet"
import { ConfirmSheet } from "./ConfirmSheet"
import { horizontalSwipe } from "../data/swipe"

// A series' comments (한줄평) as a list: each comment is added, edited and deleted on its own (user 2026-10-23), like the
// notes of a highlight. Owns only the UI state (which one is being edited, the draft); the list itself is the caller's
// (`comments`) and every change goes out as the WHOLE new list through `onChange`. Used wherever a comment is written:
// the detail page, the Notes page, the library card's "..." menu and the Edit page.
//
// The controls are icons without words (Notes page 2026-11-03, then every list 2026-11-05; user: "Add comment and Edit / Delete
// on every note get in the way, make them icons that show on hover; words are too descriptive"): a pencil, a trash and a plus,
// with the accessible names the words had (aria-label + a title tooltip). CommentList.css reveals them on hover / focus.

function IconButton({ label, icon, danger = false, onClick }: {
  label: string
  icon: React.ReactNode
  danger?: boolean
  onClick: () => void
}) {
  return (
    <button type="button" className={`comment-item__btn${danger ? " comment-item__btn--danger" : ""}`}
      aria-label={label} title={label} onClick={onClick}>
      {icon}
    </button>
  )
}

// A comment without buttons on it: a press opens its actions in a bottom sheet, a swipe to the left asks to delete it.
function PressableComment({ text, onPress, onSwipeDelete }: { text: string; onPress: () => void; onSwipeDelete: () => void }) {
  const start = React.useRef<{ x: number; y: number } | null>(null)
  const swiped = React.useRef(false)
  return (
    <button type="button" className="comment-item comment-item--press memo-box" aria-label={`Comment: ${text}`}
      onTouchStart={e => { swiped.current = false; start.current = { x: e.touches[0].clientX, y: e.touches[0].clientY } }}
      onTouchEnd={e => {
        if (!start.current) return
        const end = { x: e.changedTouches[0].clientX, y: e.changedTouches[0].clientY }
        if (horizontalSwipe(start.current, end) === 1) { swiped.current = true; onSwipeDelete() }
        start.current = null
      }}
      onClick={() => { if (!swiped.current) onPress() }}>
      <span className="p p--sm comment-item__text">{text}</span>
    </button>
  )
}

export function CommentEditor({ initial, placeholder, onSave, onCancel }: {
  initial: string
  placeholder: string
  onSave: (text: string) => void
  onCancel: () => void
}) {
  const [text, setText] = React.useState(initial)
  const blank = !text.trim()
  const save = () => { if (!blank) onSave(text) }
  return (
    <div className="comment-editor">
      <textarea
        className="form-textarea comment-editor__input"
        aria-label="Comment"
        value={text}
        rows={2}
        maxLength={MAX_COMMENT_LEN}
        placeholder={placeholder}
        autoFocus
        onChange={e => setText(e.target.value)}
        onKeyDown={e => {
          if (e.key === "Escape") { e.stopPropagation(); onCancel() }
          else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save() }
        }}
      />
      <div className="comment-editor__actions">
        <button type="button" className="btn btn--ghost btn--sm" onClick={onCancel}>Cancel</button>
        <button type="button" className="btn btn--ink btn--sm" onClick={save} disabled={blank}>Save</button>
      </div>
    </div>
  )
}

export function CommentList({ comments, onChange, placeholder = "Write a comment…", className = "", hideAdd = false, adding: addingProp, onAddingChange, sheetActions = false }: {
  comments: BookComment[]
  onChange: (next: BookComment[]) => void
  placeholder?: string
  className?: string
  /** No "+" of its own: the caller opens the add editor through `adding` (a menu item, e.g. the Notes page). */
  hideAdd?: boolean
  adding?: boolean
  onAddingChange?: (adding: boolean) => void
  /** Edit / delete from a bottom sheet (and swipe to delete) instead of icons on each comment. */
  sheetActions?: boolean
}) {
  const [actionsFor, setActionsFor] = React.useState<string | null>(null)
  const [deleting, setDeleting] = React.useState<string | null>(null)
  // Only one editor is open at a time: a comment being edited, or the "add" editor.
  const [editingId, setEditingId] = React.useState<string | null>(null)
  const [addingState, setAddingState] = React.useState(false)
  const adding = addingProp ?? addingState
  const setAdding = (v: boolean) => { onAddingChange?.(v); if (addingProp === undefined) setAddingState(v) }
  const addLabel = comments.length ? "Add another comment" : "Add a comment"

  return (
    <div className={`comment-list${comments.length ? "" : " comment-list--empty"}${className ? ` ${className}` : ""}`}>
      {comments.map(c => (
        editingId === c.id ? (
          <CommentEditor
            key={c.id}
            initial={c.text}
            placeholder={placeholder}
            onSave={text => { onChange(editComment(comments, c.id, text)); setEditingId(null) }}
            onCancel={() => setEditingId(null)}
          />
        ) : sheetActions ? (
          <PressableComment key={c.id} text={c.text} onPress={() => setActionsFor(c.id)} onSwipeDelete={() => setDeleting(c.id)} />
        ) : (
          <div key={c.id} className="comment-item memo-box">
            <p className="p p--sm comment-item__text">{c.text}</p>
            <div className="comment-item__actions">
              <IconButton label="Edit comment" icon={<IconEdit size={14} />}
                onClick={() => { setAdding(false); setEditingId(c.id) }} />
              <IconButton label="Delete comment" icon={<IconTrash size={14} />} danger
                onClick={() => onChange(deleteComment(comments, c.id))} />
            </div>
          </div>
        )
      ))}
      {actionsFor && (
        <BottomSheet label="Comment" onClose={() => setActionsFor(null)} overlayClassName="sheet--over-modal">
          <button type="button" className="dropdown__item"
            onClick={() => { setAdding(false); setEditingId(actionsFor); setActionsFor(null) }}>
            <IconEdit size={18} /><span>Edit</span>
          </button>
          <button type="button" className="dropdown__item dropdown__item--danger"
            onClick={() => { onChange(deleteComment(comments, actionsFor)); setActionsFor(null) }}>
            <IconTrash size={18} /><span>Delete</span>
          </button>
        </BottomSheet>
      )}
      <ConfirmSheet open={deleting !== null} title="Delete comment" message="Delete this comment?" confirmLabel="Delete"
        onCancel={() => setDeleting(null)}
        onConfirm={() => { if (deleting) onChange(deleteComment(comments, deleting)); setDeleting(null) }} />
      {adding ? (
        <CommentEditor
          initial=""
          placeholder={placeholder}
          onSave={text => { onChange(addComment(comments, text)); setAdding(false) }}
          onCancel={() => setAdding(false)}
        />
      ) : hideAdd ? null : (
        <button type="button" className="comment-add" aria-label={addLabel} title={addLabel}
          onClick={() => { setEditingId(null); setAdding(true) }}>
          <IconPlus size={14} />
        </button>
      )}
    </div>
  )
}
