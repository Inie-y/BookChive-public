import React from "react"
import { notifyRefresh, apiFetch } from "../adminApi"
import { MergePanel } from "../components/MergePanel"
import { isActionable } from "../components/mergeSuggestions"
import { SeriesScreen } from "../../series"

// Series tab with two views: the Series Registry (default) and the Series Suggestions inbox. Suggestions used
// to open in a 500px modal where titles were clipped; they now sit in the tab's own column, the same width
// as the registry, so switching views does not resize the page.
type SeriesView = "registry" | "suggestions"

export function SeriesTab({ setToast }: {
  setToast: (v: string) => void
}) {
  const [mergeCount, setMergeCount] = React.useState<number | null>(null)
  const [view, setView]             = React.useState<SeriesView>("registry")
  // Which way the user moved, so the new view slides in from that side (see SeriesTab.css).
  const [viewDir, setViewDir]       = React.useState<"next" | "prev">("next")
  const seriesScreenRef = React.useRef<{ openCreate: () => void }>(null)

  // Cheap standalone count for the tab badge (server caches this route 30s).
  // While the suggestions view is open MergePanel's onCount takes over for live updates.
  const refreshCount = React.useCallback(() => {
    apiFetch("/api/series/suggestions")
      .then(d => setMergeCount(Array.isArray(d?.suggestions) ? d.suggestions.filter(isActionable).length : 0))
      .catch(() => setMergeCount(0))
  }, [])
  React.useEffect(() => { refreshCount() }, [refreshCount])

  function switchView(next: SeriesView) {
    if (next === view) return
    setViewDir(next === "suggestions" ? "next" : "prev")
    setView(next)
    if (next === "registry") refreshCount()
  }

  return (
    <div className="adm-series-tab col-scroll">
      <div className="col col--narrow">
        <div className="adm-series-registry-head">
          <div className="adm-series-views" role="tablist" aria-label="Series views">
            <button
              type="button" role="tab" aria-selected={view === "registry"}
              className={`adm-series-view${view === "registry" ? " is-active" : ""}`}
              onClick={() => switchView("registry")}
            >
              {"Series Registry"}
            </button>
            <button
              type="button" role="tab" aria-selected={view === "suggestions"}
              className={`adm-series-view${view === "suggestions" ? " is-active" : ""}`}
              onClick={() => switchView("suggestions")}
            >
              {"Series Suggestions"}
              <span className="tnum adm-inbox-count">{mergeCount ?? "—"}</span>
            </button>
          </div>
          {view === "registry" && (
            <div className="adm-series-registry-actions">
              <button
                type="button"
                className="adm-btn adm-btn--ghost adm-btn--sm adm-merge-btn"
                aria-label="New series"
                onClick={() => seriesScreenRef.current?.openCreate()}
              >
                {"+ New"}
              </button>
            </div>
          )}
        </div>

        {/* key = view: the pane remounts on a switch, which restarts its enter animation.
            The registry (fandom/pairing/file list a person edits by hand) is not library files.
            hideEmbedHead: "New series" lives in the header row above, not a second thin bar. */}
        <div className="adm-series-pane" key={view} data-dir={viewDir}>
          {view === "registry" && (
            <SeriesScreen ref={seriesScreenRef} embedded hideEmbedHead setToast={setToast} />
          )}
          {view === "suggestions" && (
            <div className="adm-merge-view">
              <MergePanel onChanged={notifyRefresh} onCount={setMergeCount} />
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
