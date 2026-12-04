import React from "react"
import { IconClose, IconSearch, IconCheck, IconPlus } from "../../icons"
import { useBookPicker } from "../../hooks/useBookPicker"
import { LoadingPrimitive } from "../../components/LoadingPrimitive"

// The book list shared by the series pickers (New series, Add entry): search box + keyword completions, a
// "hide files already in a series" toggle, the rows, and "Show more". One file belongs to ONE series, so a book
// that is in a series (row.seriesId from the library response) is not pickable: shown locked, looking selected.

// Keyword completions under a picker's search box (authors / tags that contain what was typed).
function PickerSuggestions({ items, onPick }: { items: string[]; onPick: (word: string) => void }) {
  if (items.length === 0) return null
  return (
    <div className="series-suggest" role="listbox" aria-label="Suggestions">
      {items.map(word => (
        <button key={word} type="button" role="option" className="series-suggest__chip" onClick={() => onPick(word)}>
          {word}
        </button>
      ))}
    </div>
  )
}

// One result row: title + author, a quiet "+" on the right, and a darker background with a check once it is
// picked (or locked because it is already in a series).
function PickRow({ book, picked, locked, onToggle }: { book: any; picked: boolean; locked: boolean; onToggle: () => void }) {
  const state = locked ? " series-pick-row--added" : picked ? " series-pick-row--selected" : ""
  return (
    <button type="button" className={`series-pick-row${state}`} onClick={onToggle} disabled={locked} aria-pressed={picked || locked}>
      <div className="series-pick-info">
        <span className="series-pick-title">{book.title}</span>
        {book.author && <span className="series-pick-author">{book.author}</span>}
      </div>
      {picked || locked
        ? <IconCheck size={14} className="series-check-icon" />
        : <IconPlus size={14} className="series-plus-icon" />}
    </button>
  )
}

interface BookPickerProps {
  selected: ReadonlySet<string>
  onToggle: (id: string, book?: any) => void
  pageSize: number
  /** Members of the series being edited: locked even when the library row does not say so (a 1-member series is no series yet). */
  memberIds?: readonly string[]
  autoFocus?: boolean
}

export function BookPicker({ selected, onToggle, pageSize, memberIds = [], autoFocus = false }: BookPickerProps) {
  const [q, setQ] = React.useState("")
  const [pages, setPages] = React.useState(1)
  // Default ON: for an "add" picker a book that is already in a series is noise. The SERVER filters (a browser
  // cannot over-fetch past them: nearly every book is in some series).
  const [hideTaken, setHideTaken] = React.useState(true)
  const inputRef = React.useRef<HTMLInputElement>(null)

  React.useEffect(() => { if (autoFocus) inputRef.current?.focus() }, [autoFocus])

  const { shown, totalFiltered, loading, suggestions } = useBookPicker(q, pageSize * pages, { unassignedOnly: hideTaken })
  const isLocked = (book: any) => !!book.seriesId || memberIds.includes(book.id || book.file_id)
  const listed = hideTaken ? shown.filter(book => !isLocked(book)) : shown
  const hasMore = totalFiltered > shown.length

  function changeQuery(next: string) { setQ(next); setPages(1) }

  return (
    <>
      <div className="series-search-wrap">
        <IconSearch size={15} />
        <input
          ref={inputRef}
          className="field-input"
          placeholder="Search"
          value={q}
          onChange={e => changeQuery(e.target.value)}
        />
        {q && <button type="button" onClick={() => changeQuery("")} aria-label="Clear"><IconClose size={14} /></button>}
      </div>
      <PickerSuggestions items={suggestions} onPick={changeQuery} />
      <label className="series-hide-added">
        <input type="checkbox" checked={hideTaken} onChange={e => setHideTaken(e.target.checked)} />
        <span>Hide files already in a series</span>
      </label>

      <div className="series-pick-list">
        {loading && shown.length === 0 && <LoadingPrimitive />}
        {!loading && listed.length === 0 && !hasMore && <div className="p p--faint series-status">No results</div>}
        {listed.map(book => {
          const fid = book.id || book.file_id
          if (!fid) return null // malformed entry, no stable id to select/key by
          return <PickRow key={fid} book={book} picked={selected.has(fid)} locked={isLocked(book)} onToggle={() => onToggle(fid, book)} />
        })}
        {hasMore && (
          <button type="button" className="btn series-show-more" disabled={loading} onClick={() => setPages(p => p + 1)}>
            Show more
          </button>
        )}
      </div>
    </>
  )
}
