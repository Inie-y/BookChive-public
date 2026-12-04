import React from "react"
import { Modal, ModalBody, ModalFoot } from "../../../components/Modal"
import { GroupSeriesModal } from "../../library/GroupSeriesModal"
import { apiDeleteSeries, apiRemoveFromSeries, type GroupPlan } from "../../../data/seriesGroupClient"
import type { BookItem } from "../adminApi"
import { listSeries, membersOfSeries, realSeriesId, type SeriesChange } from "../seriesMembership"
import { SeriesPicker, type SeriesChoice } from "./SeriesPicker"
import { NewSeriesModal, type NewSeriesResult } from "./NewSeriesModal"

// The series the open file belongs to: the Edit page's MAIN side panel (user request 2026-10-31 -- the series
// comes first, the all-files list is only a switcher). Members in story order, the open one marked, plus the
// actions that were missing on this page: add to a series (existing or new), remove from it, delete it.
// Deleting a series only dissolves the grouping -- its files stay (api/series.py::series_delete_route).
//
// Everything is derived from the Edit tab's own file list (the series fields on each row), and a successful write
// is reported through onChange() so the list is patched in place; a write the Worker only queued is not applied
// yet, so nothing is patched for it.

type AddStep = Extract<GroupPlan, { mode: "add" }>
type Step = null | "pick" | "new" | "delete" | AddStep

const plural = (n: number) => `${n} file${n === 1 ? "" : "s"}`

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <section className="series-panel" aria-label="Series">
      <div className="series-panel__head"><span className="series-panel__label">Series</span></div>
      {children}
    </section>
  )
}

function MemberList({ members, currentId, onOpen }: { members: BookItem[]; currentId: string; onOpen: (id: string) => void }) {
  return (
    <ol className="series-panel__members">
      {members.map((m, i) => {
        const cur = m.id === currentId
        return (
          <li key={m.id}>
            <button
              type="button"
              className={`series-panel__member${cur ? " is-cur" : ""}`}
              aria-current={cur ? "true" : undefined}
              onClick={() => { if (!cur) onOpen(m.id) }}
            >
              <span className="series-panel__n">{String(i + 1).padStart(2, "0")}</span>
              <span className="series-panel__t">{m.title}</span>
              {m.subtitle ? <span className="series-panel__sub">{m.subtitle}</span> : null}
            </button>
          </li>
        )
      })}
    </ol>
  )
}

function DeleteSeriesModal({ title, count, busy, onConfirm, onClose }: {
  title: string; count: number; busy: boolean; onConfirm: () => void; onClose: () => void
}) {
  return (
    <Modal onClose={onClose} title="Delete series" size="sm">
      <ModalBody>
        <p className="p p--soft p--compact">
          {`“${title}” is only a grouping. Its ${plural(count)} stay in your library; they just stop being a series.`}
        </p>
      </ModalBody>
      <ModalFoot>
        <button type="button" className="btn" onClick={onClose} disabled={busy}>Cancel</button>
        <button type="button" className="btn btn--strong" onClick={onConfirm} disabled={busy}>Delete series</button>
      </ModalFoot>
    </Modal>
  )
}

export function SeriesPanel({ books, bookId, loading, onOpen, onChange, setToast }: {
  /** the Edit tab's whole file list (the series fields are on its rows) */
  books: BookItem[]
  bookId: string
  /** the list is still being fetched: do not claim "not in a series" yet */
  loading: boolean
  onOpen: (id: string) => void
  onChange: (change: SeriesChange) => void
  setToast: (message: string) => void
}) {
  const [step, setStep] = React.useState<Step>(null)
  const [busy, setBusy] = React.useState(false)
  const book = books.find(b => b.id === bookId)
  const seriesId = book ? realSeriesId(book) : ""
  const members = React.useMemo(() => membersOfSeries(books, seriesId), [books, seriesId])
  const choices = React.useMemo<SeriesChoice[]>(() => listSeries(books).filter(s => s.id !== seriesId), [books, seriesId])

  if (loading) return <Shell><p className="p p--faint p--sm">Loading…</p></Shell>
  if (!book) return <Shell><p className="p p--faint p--sm">Series info unavailable for this file.</p></Shell>

  // One write: not applied when the Worker only queued it (the change is not on the PC yet), shown when it fails.
  async function write(action: () => Promise<{ queued: boolean }>, change: SeriesChange, done: string) {
    if (busy) return
    setBusy(true)
    try {
      const { queued } = await action()
      if (!queued) { onChange(change); setToast(done) }
    } catch (e: any) {
      setToast(`Error: ${e?.message || "request failed"}`)
    } finally {
      setBusy(false)
      setStep(null)
    }
  }

  const title = book.seriesTitle || seriesId
  const inSeries = seriesId !== ""
  const grouped = (queued: boolean, g?: { seriesId: string; seriesTitle: string }) => {
    setStep(null)
    if (queued || !g?.seriesId) return
    onChange({ kind: "assign", fileIds: [book.id], seriesId: g.seriesId, seriesTitle: g.seriesTitle })
    setToast(`Added to “${g.seriesTitle}”`)
  }
  // A new series holds this file AND the ones picked with it.
  const created = (queued: boolean, r?: NewSeriesResult) => {
    setStep(null)
    if (queued || !r?.seriesId) return
    onChange({ kind: "assign", fileIds: r.fileIds, seriesId: r.seriesId, seriesTitle: r.seriesTitle })
    setToast(`Series “${r.seriesTitle}” created — ${plural(r.fileIds.length)}`)
  }

  return (
    <Shell>
      {inSeries ? (
        <>
          <div className="series-panel__title-row">
            <span className="series-panel__title">{title}</span>
            <span className="p p--faint p--sm series-panel__count">{plural(members.length)}</span>
          </div>
          <MemberList members={members} currentId={book.id} onOpen={onOpen} />
        </>
      ) : (
        <p className="p p--faint p--sm">This file is not in a series.</p>
      )}

      <div className="series-panel__actions">
        <button type="button" className="adm-btn adm-btn--sm" disabled={busy} onClick={() => setStep("pick")}>
          {inSeries ? "Move to another series…" : "Add to series…"}
        </button>
        {inSeries && (
          <button
            type="button" className="adm-btn adm-btn--sm adm-btn--ghost" disabled={busy}
            onClick={() => void write(() => apiRemoveFromSeries(seriesId, book.id), { kind: "remove", fileId: book.id }, "Removed from series")}
          >
            Remove from series
          </button>
        )}
        {inSeries && (
          <button type="button" className="adm-btn adm-btn--sm adm-btn--danger" disabled={busy} onClick={() => setStep("delete")}>
            Delete series
          </button>
        )}
      </div>

      {step === "pick" && (
        <SeriesPicker
          choices={choices}
          onClose={() => setStep(null)}
          onNew={() => setStep("new")}
          onPick={c => setStep({ mode: "add", fileIds: [book.id], seriesId: c.id, seriesTitle: c.title, seriesCount: c.count })}
        />
      )}
      {step === "new" && <NewSeriesModal book={book} onClose={() => setStep(null)} onDone={created} />}
      {step !== null && typeof step === "object" && (
        <GroupSeriesModal plan={step} onClose={() => setStep(null)} onDone={grouped} />
      )}
      {step === "delete" && (
        <DeleteSeriesModal
          title={title} count={members.length} busy={busy} onClose={() => setStep(null)}
          onConfirm={() => void write(
            () => apiDeleteSeries(seriesId), { kind: "dissolve", seriesId }, `Series deleted — ${plural(members.length)} kept`,
          )}
        />
      )}
    </Shell>
  )
}
