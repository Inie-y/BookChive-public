import React from "react"
import { formatViewCount } from "../../utils"

// The members of one series as an editable checklist: tick to select, drag a row (or type a position number)
// to reorder. Title, subtitle, size and date are on the row itself.

export interface SeriesMember {
  file_id: string
  title: string
  subtitle?: string
  charCount?: number
  published_at?: string
  source_label?: string
}

function PositionInput({ position, title, onMove }: {
  position: number
  title: string
  onMove: (to: number) => void
}) {
  const [draft, setDraft] = React.useState(String(position))
  React.useEffect(() => { setDraft(String(position)) }, [position])
  function commit() {
    const n = parseInt(draft, 10)
    if (Number.isFinite(n) && n !== position) onMove(n)
    else setDraft(String(position))
  }
  return (
    <input
      className="series-member__pos tnum"
      inputMode="numeric"
      aria-label={`Position of ${title}`}
      value={draft}
      onChange={e => setDraft(e.target.value.replace(/[^0-9]/g, ""))}
      onBlur={commit}
      onKeyDown={e => { if (e.key === "Enter") { e.preventDefault(); commit() } }}
    />
  )
}

export function SeriesMemberList({ books, selected, onToggle, onToggleAll, onMove }: {
  books: SeriesMember[]
  selected: ReadonlySet<string>
  onToggle: (fileId: string) => void
  onToggleAll: () => void
  /** move `fileId` to a 1-based position */
  onMove: (fileId: string, position: number) => void
}) {
  const [dragId, setDragId] = React.useState<string | null>(null)
  const [overId, setOverId] = React.useState<string | null>(null)
  const allTicked = books.length > 0 && books.every(b => selected.has(b.file_id))

  return (
    <div className="series-members-wrap">
      <label className="series-members-all">
        <input type="checkbox" aria-label="Select all" checked={allTicked} onChange={onToggleAll} />
        <span className="p p--faint p--sm">{books.length} entries</span>
      </label>
      <ul className="series-members">
        {books.map((book, i) => {
          const title = book.title || book.file_id
          const meta = [
            book.charCount ? `${formatViewCount(book.charCount)} chars` : "",
            book.source_label, book.published_at,
          ].filter(Boolean).join(" · ")
          return (
            <li
              key={book.file_id}
              className={`series-member${overId === book.file_id && dragId !== book.file_id ? " series-member--over" : ""}`}
              draggable
              onDragStart={() => setDragId(book.file_id)}
              onDragOver={e => { e.preventDefault(); setOverId(book.file_id) }}
              onDragEnd={() => { setDragId(null); setOverId(null) }}
              onDrop={e => {
                e.preventDefault()
                if (dragId && dragId !== book.file_id) onMove(dragId, i + 1)
                setDragId(null); setOverId(null)
              }}
            >
              <span className="series-member__grip" aria-hidden="true">⋮⋮</span>
              <label className="series-member__check">
                <input
                  type="checkbox"
                  aria-label={`Select ${title}`}
                  checked={selected.has(book.file_id)}
                  onChange={() => onToggle(book.file_id)}
                />
              </label>
              <PositionInput position={i + 1} title={title} onMove={to => onMove(book.file_id, to)} />
              <div className="series-member__body">
                <span className="series-member__title">{title}</span>
                {book.subtitle ? <span className="series-member__sub">{book.subtitle}</span> : null}
                {meta ? <span className="series-member__meta p p--faint">{meta}</span> : null}
              </div>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
