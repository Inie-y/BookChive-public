import { MergeMemberList } from "./MergeMemberList"
import { canApply, type MergeSuggestion } from "./mergeSuggestions"

// The three sections of the merge-suggestion inbox, in display order:
// Broken -> Merge New Files -> Add to Existing Series.
// Presentation only: MergePanel owns state and the API calls, and passes the
// handlers in (moved out of MergePanel.tsx to keep it under the size and
// complexity gates -- devlogs/TODO.md, 2026-09-25).

type Handler = (sg: MergeSuggestion) => void

function SectionHead({ title, count, desc }: {
  title: string
  count: number
  desc?: string
}) {
  return (
    <div className="adm-merge-section-head">
      <h3 className="adm-section-title">
        {title}
        <span className="adm-stat-badge">{count}</span>
      </h3>
      {desc && <p className="p p--faint p--sm adm-merge-section-desc">{desc}</p>}
    </div>
  )
}

export function PanelHead({ pendingCount, autoCount, pending, loading, onAcceptAll, onReload }: {
  pendingCount: number
  /** how many suggestions "Accept All" would apply */
  autoCount: number
  pending: ReadonlySet<string>
  loading: boolean
  onAcceptAll: () => void
  onReload: () => void
}) {
  return (
    <div className="adm-merge-panel-head">
      <span className="adm-section-title adm-merge-panel-title">
        {"Merge Suggestions"}
        {pendingCount > 0 && <span className="adm-stat-badge adm-merge-count">{pendingCount}</span>}
      </span>
      <div className="adm-merge-panel-actions">
        {autoCount > 1 && (
          <button
            className="adm-btn adm-btn--primary adm-btn--sm adm-merge-btn"
            disabled={pending.size > 0}
            onClick={onAcceptAll}
          >
            {pending.has("__all__") ? "Merging…" : `Accept All (${autoCount})`}
          </button>
        )}
        <button className="adm-icon-btn adm-merge-btn adm-merge-btn--reload" onClick={onReload} disabled={loading} aria-label={"Reload suggestions"}>
          {loading ? "…" : "↺"}
        </button>
      </div>
    </div>
  )
}

/** The one destructive action of the tab, kept apart at the very bottom and in red so it is not hit by accident. */
export function DangerZone({ resetting, disabled, onReset }: { resetting: boolean; disabled: boolean; onReset: () => void }) {
  return (
    <div className="adm-merge-danger">
      <p className="p p--sm adm-merge-danger-desc">
        {"Deletes every series definition and detects them again from scratch. Use only if the registry is broken."}
      </p>
      <button
        className="adm-btn adm-btn--sm adm-merge-danger-btn"
        disabled={resetting || disabled}
        onClick={onReset}
      >
        {resetting ? "Resetting…" : "Reset Registry"}
      </button>
    </div>
  )
}

export function MergeNewSection({ items, pending, onAccept, onIgnore, titleOf, onTitleChange, excludedOf, onToggle }: {
  items: MergeSuggestion[]
  pending: ReadonlySet<string>
  onAccept: Handler
  onIgnore: Handler
  /** the series title to show/register for a suggestion (suggested, or what the user typed) */
  titleOf: (sg: MergeSuggestion) => string
  onTitleChange: (sg: MergeSuggestion, value: string) => void
  excludedOf: (sg: MergeSuggestion) => ReadonlySet<string>
  onToggle: (sg: MergeSuggestion, fileId: string) => void
}) {
  return (
    <div className="adm-merge-section adm-merge-section--merge">
      <SectionHead title="Merge New Files" count={items.length} />
      {items.map(sg => {
        const busy = pending.has(sg.group_key)
        return (
          <div key={sg.group_key} className="adm-card adm-merge-card">
            <div className="adm-merge-card-meta">
              <input
                className="adm-input adm-merge-title-input"
                aria-label="Series title"
                value={titleOf(sg)}
                disabled={busy}
                onChange={e => onTitleChange(sg, e.target.value)}
              />
              <span className="p p--faint adm-merge-author">{sg.author}</span>
              {sg.reason ? <span className="p p--soft adm-merge-reason">{sg.reason}</span> : null}
            </div>

            <MergeMemberList sg={sg} excluded={excludedOf(sg)} disabled={busy} onToggle={onToggle} />

            <div className="adm-merge-card-actions">
              <button
                className="adm-btn adm-btn--primary adm-btn--sm adm-merge-btn"
                disabled={busy || !canApply(sg, excludedOf(sg))}
                onClick={() => onAccept(sg)}
                title={canApply(sg, excludedOf(sg)) ? "Merge the ticked files as one series" : "Tick at least 2 files"}
              >
                {busy ? "Working…" : "Merge"}
              </button>
              <button
                className="adm-btn adm-btn--secondary adm-btn--sm adm-merge-btn"
                disabled={busy}
                onClick={() => onIgnore(sg)}
                title="Not one series — dismiss this suggestion"
              >
                {busy ? "Working…" : "Separate"}
              </button>
            </div>
          </div>
        )
      })}
    </div>
  )
}

export function AddToSeriesSection({ items, pending, onAccept, onIgnore, titleOf, onTitleChange, excludedOf, onToggle }: {
  items: MergeSuggestion[]
  pending: ReadonlySet<string>
  onAccept: Handler
  onIgnore: Handler
  /** the title the existing series will carry after the add (its current one, or what the user typed) */
  titleOf: (sg: MergeSuggestion) => string
  onTitleChange: (sg: MergeSuggestion, value: string) => void
  excludedOf: (sg: MergeSuggestion) => ReadonlySet<string>
  onToggle: (sg: MergeSuggestion, fileId: string) => void
}) {
  return (
    <div className="adm-merge-section adm-merge-section--add-to-series">
      <SectionHead
        title="Add to Existing Series"
        count={items.length}
        desc="Adds new files to a series that is already registered."
      />
      {items.map(sg => {
        const busy = pending.has(sg.group_key)
        const newCount = sg.new_book_ids?.length ?? 0
        const canAdd = canApply(sg, excludedOf(sg))
        return (
          <div key={sg.group_key} className="adm-card adm-merge-card adm-merge-card--add-to-series">
            <div className="adm-merge-card-meta">
              <input
                className="adm-input adm-merge-title-input"
                aria-label="Series title"
                value={titleOf(sg)}
                disabled={busy}
                onChange={e => onTitleChange(sg, e.target.value)}
              />
              <span className="p p--faint adm-merge-author">{sg.author}</span>
              <div className="adm-merge-status-badge adm-merge-status--add">
                Add {newCount} new file{newCount === 1 ? '' : 's'}
              </div>
            </div>

            <MergeMemberList sg={sg} excluded={excludedOf(sg)} disabled={busy} onToggle={onToggle} />

            <div className="adm-merge-card-actions">
              <button
                className="adm-btn adm-btn--primary adm-btn--sm adm-merge-btn"
                disabled={busy || !canAdd}
                onClick={() => onAccept(sg)}
                title={canAdd ? "Add the ticked new files to the existing series" : "No new files ticked"}
              >
                {busy ? "Working…" : "Add to Series"}
              </button>
              <button
                className="adm-btn adm-btn--secondary adm-btn--sm adm-merge-btn"
                disabled={busy}
                onClick={() => onIgnore(sg)}
                title="Dismiss this suggestion"
              >
                {busy ? "Working…" : "Skip"}
              </button>
            </div>
          </div>
        )
      })}
    </div>
  )
}
