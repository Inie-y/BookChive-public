import React from "react"

// Click-to-edit text. Enter or leaving the field saves, Escape cancels. A blank or unchanged value is never
// reported, so a stray click cannot rename a series to nothing.

export function InlineText({ value, onCommit, label, editLabel, placeholder = "", disabled = false, className = "" }: {
  value: string
  onCommit: (next: string) => void
  /** aria-label of the input while editing */
  label: string
  /** aria-label of the button that starts editing */
  editLabel: string
  placeholder?: string
  disabled?: boolean
  className?: string
}) {
  const [editing, setEditing] = React.useState(false)
  const [draft, setDraft]     = React.useState(value)

  function finish(save: boolean) {
    setEditing(false)
    const next = draft.trim()
    if (save && next && next !== value) onCommit(next)
  }

  if (!editing) {
    return (
      <button
        type="button"
        className={`series-inline ${className}`.trim()}
        aria-label={editLabel}
        title="Click to edit"
        disabled={disabled}
        onClick={() => { setDraft(value); setEditing(true) }}
      >
        {value || <span className="series-inline__empty">{placeholder}</span>}
      </button>
    )
  }
  return (
    <input
      className={`field-input series-inline-input ${className}`.trim()}
      aria-label={label}
      value={draft}
      autoFocus
      onChange={e => setDraft(e.target.value)}
      onBlur={() => finish(true)}
      onKeyDown={e => {
        if (e.key === "Enter") { e.preventDefault(); finish(true) }
        else if (e.key === "Escape") { e.preventDefault(); finish(false) }
      }}
    />
  )
}
