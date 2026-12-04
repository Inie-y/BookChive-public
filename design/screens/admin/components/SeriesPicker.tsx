import React from "react"
import { Modal, ModalBody, ModalFoot } from "../../../components/Modal"

// "Add to series" step 1: search the existing series, or start a new one. There can be hundreds of series, so
// only the first few matches are listed -- typing narrows them.
const PICKER_MAX = 30

export interface SeriesChoice { id: string; title: string; count: number }

export function SeriesPicker({ choices, onNew, onPick, onClose }: {
  choices: SeriesChoice[]
  onNew: () => void
  onPick: (choice: SeriesChoice) => void
  onClose: () => void
}) {
  const [query, setQuery] = React.useState("")
  const q = query.trim().toLowerCase()
  const matches = q ? choices.filter(s => s.title.toLowerCase().includes(q)) : choices
  const shown = matches.slice(0, PICKER_MAX)
  return (
    <Modal onClose={onClose} title="Add to series">
      <ModalBody>
        <input
          className="field-input series-picker__search"
          placeholder="Search series…"
          aria-label="Search series"
          value={query}
          autoFocus
          onChange={e => setQuery(e.target.value)}
        />
        <ul className="series-picker__list">
          <li>
            <button type="button" className="series-picker__row series-picker__row--new" onClick={onNew}>
              New series…
            </button>
          </li>
          {shown.map(s => (
            <li key={s.id}>
              <button type="button" className="series-picker__row" onClick={() => onPick(s)}>
                <span className="series-picker__title">{s.title}</span>
                <span className="p p--faint p--sm series-picker__count">{`${s.count} files`}</span>
              </button>
            </li>
          ))}
        </ul>
        {q && matches.length === 0 && <p className="p p--faint p--sm">{`No series match “${query.trim()}”.`}</p>}
        {matches.length > shown.length && (
          <p className="p p--faint p--sm">{`Showing ${shown.length} of ${matches.length} — type to narrow.`}</p>
        )}
      </ModalBody>
      <ModalFoot>
        <button type="button" className="btn" onClick={onClose}>Cancel</button>
      </ModalFoot>
    </Modal>
  )
}
