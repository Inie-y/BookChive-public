import React from "react"
import { Modal, ModalBody, ModalFoot } from "../../../components/Modal"
import { apiGroupSeries } from "../../../data/seriesGroupClient"
import { BookPicker } from "../../series/BookPicker"
import type { BookItem } from "../adminApi"

// "New series" from the Edit page: the open file plus the other files that belong with it. The server only counts a
// series with 2+ members (core.series_registry.MIN_SERIES_SOURCES), so a one-file series would be a stub nobody can
// see or pick later -- the dialog therefore asks for at least one more file. One /api/series/group request (create +
// add must not be able to half-apply when the Worker queues it).

export interface NewSeriesResult { seriesId: string; seriesTitle: string; fileIds: string[] }

export function NewSeriesModal({ book, onClose, onDone }: {
  book: BookItem
  onClose: () => void
  /** `result` is undefined when the Worker only queued the write (nothing to show yet) */
  onDone: (queued: boolean, result?: NewSeriesResult) => void
}) {
  const [title, setTitle] = React.useState(book.title || "")
  const [author, setAuthor] = React.useState(book.author || "")
  const [picked, setPicked] = React.useState<Set<string>>(new Set())
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState("")

  function toggle(id: string) {
    setPicked(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id); else next.add(id)
      return next
    })
  }

  const canSubmit = title.trim() !== "" && picked.size > 0 && !busy

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (!canSubmit) return
    setBusy(true)
    setError("")
    const fileIds = [book.id, ...picked]
    try {
      const { queued, result } = await apiGroupSeries({ fileIds, title: title.trim(), author: author.trim() })
      onDone(queued, queued ? undefined : { seriesId: String(result?.series_id || ""), seriesTitle: title.trim(), fileIds })
    } catch (err: any) {
      setError(err?.message || "Could not create the series")
      setBusy(false)
    }
  }

  return (
    <Modal onClose={onClose} title="New series" size="tall" onSubmit={submit}>
      <ModalBody>
        <label className="field">
          <span className="field__label">Series title</span>
          <input className="field-input" value={title} autoFocus onChange={e => setTitle(e.target.value)} />
        </label>
        <label className="field">
          <span className="field__label">Author</span>
          <input className="field-input" value={author} onChange={e => setAuthor(e.target.value)} />
        </label>
        <div className="field series-pick-field">
          <span className="field__label">
            {"Files in this series"}
            <span className="series-pick-badge">{`${picked.size + 1} selected`}</span>
          </span>
          <p className="p p--faint p--sm new-series__hint">
            {`“${book.title}” is in. A series needs at least 2 files — pick the others that belong with it.`}
          </p>
          <BookPicker selected={picked} onToggle={toggle} pageSize={50} memberIds={[book.id]} autoFocus={false} />
        </div>
        {error && <p className="group-series__error" role="alert">{error}</p>}
      </ModalBody>
      <ModalFoot>
        <button type="button" className="btn" onClick={onClose}>Cancel</button>
        <button type="submit" className="btn btn--strong" disabled={!canSubmit}>
          {busy ? "Creating…" : "Create series"}
        </button>
      </ModalFoot>
    </Modal>
  )
}
