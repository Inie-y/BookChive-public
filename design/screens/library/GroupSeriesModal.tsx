import React from "react"
import { Modal, ModalBody, ModalFoot } from "../../components/Modal"
import { apiGroupSeries, type GroupPlan } from "../../data/seriesGroupClient"

// Dialog behind the select bar's "Group" button: name a new series, or confirm adding the
// selected loose books to the series that is also selected. `onDone(queued)` tells the
// screen whether the change is already applied (refresh) or only queued for the PC. `grouped` names the series the
// books ended up in, for a caller that patches its own list instead of refetching (the Edit page).
export function GroupSeriesModal({ plan, onClose, onDone }: {
  plan: Exclude<GroupPlan, { mode: "blocked" }>
  onClose: () => void
  onDone: (queued: boolean, grouped?: { seriesId: string; seriesTitle: string }) => void
}) {
  const [title, setTitle] = React.useState(plan.mode === "new" ? plan.title : "")
  const [author, setAuthor] = React.useState(plan.mode === "new" ? plan.author : "")
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState("")
  const n = plan.fileIds.length

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (plan.mode === "new" && !title.trim()) { setError("Enter a title"); return }
    setBusy(true)
    setError("")
    try {
      const { queued, result } = await apiGroupSeries(
        plan.mode === "new"
          ? { fileIds: plan.fileIds, title: title.trim(), author: author.trim() }
          : { fileIds: plan.fileIds, seriesId: plan.seriesId },
      )
      // Adding to a known series: its id is already in the plan. Only a NEW series gets its id from the server.
      onDone(queued, {
        seriesId: plan.mode === "add" ? plan.seriesId : String(result?.series_id || ""),
        seriesTitle: plan.mode === "new" ? title.trim() : plan.seriesTitle,
      })
    } catch (err: any) {
      setError(err?.message || "Could not group these books")
      setBusy(false)
    }
  }

  return (
    <Modal onClose={onClose} title="Group as series" onSubmit={submit}>
      <ModalBody>
        {plan.mode === "new" ? (
          <>
            <p className="p p--soft">{`Put ${n} book${n === 1 ? "" : "s"} into a new series.`}</p>
            <label className="field">
              <span className="field__label">Series title</span>
              <input className="field-input" value={title} autoFocus onChange={e => setTitle(e.target.value)} />
            </label>
            <label className="field">
              <span className="field__label">Author</span>
              <input className="field-input" value={author} onChange={e => setAuthor(e.target.value)} />
            </label>
          </>
        ) : (
          <p className="p p--soft">
            {`Add ${n} book${n === 1 ? "" : "s"} to `}
            <strong className="group-series__target">{plan.seriesTitle}</strong>
            {` (${plan.seriesCount} books now).`}
          </p>
        )}
        {error && <p className="group-series__error" role="alert">{error}</p>}
      </ModalBody>
      <ModalFoot>
        <button type="button" className="btn" onClick={onClose}>Cancel</button>
        <button type="submit" className="btn btn--strong" disabled={busy}>
          {plan.mode === "new" ? "Create series" : "Add to series"}
        </button>
      </ModalFoot>
    </Modal>
  )
}
