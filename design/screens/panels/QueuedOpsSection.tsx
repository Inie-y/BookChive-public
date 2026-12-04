import React from "react"
import { Card } from "../../components/Card"
import { IconRefresh } from "../../icons"
import { cancelQueuedOps, clearDoneOps, describeQueuedOp, formatAge, isAlreadySaved, isWaitingOp, queuedLink, sendOverwrite, summarizeOpResult } from "../../data/queuedOps"
import { queuedDetail } from "../../data/queuedDetail"
import type { Book } from "../../types"
import type { QueuedOp } from "../../data/queuedOps"
import { useQueuedOps } from "../../hooks/useQueuedOps"
import { ConfirmSheet } from "../../components/ConfirmSheet"
import { OVERWRITE_DETAIL } from "../../data/overwriteText"

// Settings > "Queued operations": web writes (merge, delete, re-extract, chapter
// edits ...) that the Worker stored for the PC's sync-watch. Without this a delete
// that failed on the PC looks successful until the library fails to change.
const STATUS_LABEL: Record<string, string> = {
  pending: "Waiting", running: "Running", done: "Done", failed: "Failed",
}

function summaryText(items: QueuedOp[]): string {
  const waiting = items.filter(isWaitingOp).length
  const failed = items.filter(op => op.status === "failed").length
  const parts = [waiting && `${waiting} waiting`, failed && `${failed} failed`].filter(Boolean)
  return parts.length ? parts.join(" · ") : "All caught up"
}

type RowProps = { op: QueuedOp; books: Book[]; onOverwrite: (op: QueuedOp) => void; onCancel: (op: QueuedOp) => void }

function Row({ op, books, onOverwrite, onCancel }: RowProps) {
  const label = describeQueuedOp(op.method, op.path).label
  const detail = queuedDetail(op, books)
  const age = formatAge(Date.now() / 1000 - op.created_at)
  const why = op.status === "failed" ? summarizeOpResult(op.result) : ""
  const saved = isAlreadySaved(op)
  // The original page is a link on the row's own text, not a line of its own: the title, else the facts, else the label.
  const linked = detail.title ? "title" : detail.facts.length ? "facts" : "label"
  const text = (part: typeof linked, value: string) => detail.link && part === linked
    ? <a className="queue-row__link" href={detail.link} target="_blank" rel="noreferrer">{value}</a>
    : value
  return (
    <li className="queue-row">
      <div className="queue-row__main">
        <div className="queue-row__label">{text("label", label)}</div>
        {detail.title && <div className="queue-row__title">{text("title", detail.title)}</div>}
        {detail.facts.length > 0 && <div className="queue-row__target">{text("facts", detail.facts.join(" · "))}</div>}
        {detail.note && <div className="queue-row__target">{detail.note}</div>}
        {/* the age and the buttons share one line, so a button never drops onto a line of its own */}
        <div className="queue-row__foot">
          <span className="queue-row__meta">
            {age}{op.attempts > 1 ? ` · tried ${op.attempts}×` : ""}
          </span>
          {saved && (
            <button type="button" className="btn queue-row__action" onClick={() => onOverwrite(op)}>Overwrite</button>
          )}
        </div>
        {why && <div className="queue-row__result">{why}</div>}
      </div>
      {/* A waiting row needs no "Waiting" tag (the heading counts them): its place holds Cancel instead. */}
      {op.status === "pending" ? (
        <button type="button" className="btn queue-row__cancel" onClick={() => onCancel(op)}>Cancel</button>
      ) : (
        <span className={`queue-chip queue-chip--${op.status}`}>{saved ? "Already saved" : STATUS_LABEL[op.status] ?? op.status}</span>
      )}
    </li>
  )
}

// Shown only while a queue exists (2026-11-19, user): an empty queue, or a queue that cannot be read here (the local app has
// none), draws nothing. The section rises in when the first op appears and fades out for LEAVE_MS after the last one is cleared.
const LEAVE_MS = 220

export function QueuedOpsSection({ books = [] }: { books?: Book[] }) {
  const { items, error, clearError, refresh, refreshAndClear } = useQueuedOps()
  const [asking, setAsking] = React.useState<QueuedOp | null>(null)
  const [overwriteError, setOverwriteError] = React.useState("")
  const [cancelling, setCancelling] = React.useState<QueuedOp | null>(null)

  async function cancel(op: QueuedOp) {
    setCancelling(null)
    setOverwriteError("")
    try {
      if (await cancelQueuedOps([op.id]) === 0) setOverwriteError("Too late to cancel: the PC already started it")
    } catch (e: any) {
      setOverwriteError(e?.message || "Could not cancel")
    }
    await refresh()
  }

  async function overwrite(op: QueuedOp) {
    setAsking(null)
    setOverwriteError("")
    try {
      await sendOverwrite(queuedLink(op.body))
      await clearDoneOps([op.id]).catch(() => 0)          // the "Already saved" row has been answered
    } catch (e: any) {
      setOverwriteError(e?.message || "Could not send")
    }
    await refresh()
  }
  const has = !!items && items.length > 0
  const [kept, setKept] = React.useState<QueuedOp[]>([])
  const [leaving, setLeaving] = React.useState(false)
  React.useEffect(() => {
    if (has) { setKept(items); setLeaving(false); return }
    if (kept.length === 0) return
    setLeaving(true)
    const t = window.setTimeout(() => { setKept([]); setLeaving(false) }, LEAVE_MS)
    return () => window.clearTimeout(t)
  }, [items, has])   // eslint-disable-line react-hooks/exhaustive-deps -- `kept` is only read to know whether there is something to fade out
  const list = has ? items : kept
  if (list.length === 0) return null
  return (
    <section className={`util-section queue-section${leaving ? " is-leaving" : ""}`}>
      <div className="h4 h4--row">
        <span>{"Queued operations"}</span>
        <button type="button" className="icon-btn icon-btn--sm" aria-label="Refresh queue"
          title="Refresh, and clear finished (done and failed) operations" onClick={() => void refreshAndClear()}>
          <IconRefresh size={16} />
        </button>
      </div>
      <Card>
        <p className="p p--faint queue-note">
          {summaryText(list)}
          {error && <span className="queue-note__warn">{"Could not refresh"}</span>}
          {clearError && <span className="queue-note__warn">{"Could not clear"}</span>}
        </p>
        <ul className="queue-list">
          {list.map(op => <Row key={op.id} op={op} books={books} onOverwrite={setAsking} onCancel={setCancelling} />)}
        </ul>
        {overwriteError && <p className="p p--faint queue-note"><span className="queue-note__warn">{overwriteError}</span></p>}
      </Card>
      <ConfirmSheet
        open={!!cancelling}
        title="Cancel this operation?"
        message={cancelling ? [describeQueuedOp(cancelling.method, cancelling.path).label,
          queuedDetail(cancelling, books).title || queuedDetail(cancelling, books).facts.join(" · ")].filter(Boolean).join(": ") : ""}
        detail="It is removed from the queue and the PC never runs it."
        confirmLabel="Cancel operation"
        cancelLabel="Keep"
        onCancel={() => setCancelling(null)}
        onConfirm={() => { if (cancelling) void cancel(cancelling) }}
      />
      <ConfirmSheet
        open={!!asking}
        title="Overwrite the saved copy?"
        message={asking ? queuedLink(asking.body) : ""}
        detail={OVERWRITE_DETAIL}
        confirmLabel="Overwrite"
        onCancel={() => setAsking(null)}
        onConfirm={() => { if (asking) void overwrite(asking) }}
      />
    </section>
  )
}
