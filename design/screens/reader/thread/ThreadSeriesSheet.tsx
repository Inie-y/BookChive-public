import { IconClose } from "../../../icons"
import { Sheet } from "../../../components/Sheet"
import { useOffline } from "../../../data/offline"
import { AdultMark, cleanAdultLabel } from "../../../components/LibraryCommon"

// The thread reader's "Contents": the other threads of the same series, in reading order. Same rows as the article
// reader's TocSheet; a row opens that thread.
export function ThreadSeriesSheet({ members, currentId, onOpen, onClose, unit = "threads" }: {
  unit?: string
  members: any[]
  currentId: string
  onOpen: (id: string) => void
  onClose: () => void
}) {
  const current = members.find(m => m.id === currentId)
  const { offline, saved } = useOffline()
  return (
    <Sheet onClose={onClose}>
      <div className="sheet-head">
        <div>
          <div className="sheet-title">{current?.seriesTitle || "Series"}</div>
          <div className="p p--soft p--sm sheet-sub">{`${members.length} ${unit}`}</div>
        </div>
        <button type="button" className="icon-btn" onClick={onClose} aria-label="Close"><IconClose /></button>
      </div>
      <ol className="sheet-toc">
        {members.map((m, i) => {
          const isCurrent = m.id === currentId
          const unsaved = offline && !!saved && !saved.has(m.id) && !isCurrent
          return (
            <li key={m.id} className="toc-item-row">
              <button type="button" className={`sheet-row ${isCurrent ? "is-cur" : ""}${unsaved ? " is-unsaved" : ""}`}
                // the current row is where the list opens
                ref={isCurrent ? el => el?.scrollIntoView?.({ block: "center" }) : undefined}
                onClick={() => { onClose(); if (!isCurrent) onOpen(m.id) }}>
                <span className="chapter-num tnum">{String(i + 1).padStart(2, "0")}</span>
                <span className="chapter-label">
                  {m.adult && <AdultMark small />}
                  {cleanAdultLabel(m.title || m.excerpt || "")}
                </span>
                {isCurrent && <span className="chapter-read">Now</span>}
              </button>
            </li>
          )
        })}
      </ol>
    </Sheet>
  )
}
