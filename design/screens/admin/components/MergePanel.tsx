import React from "react"
import { LoadingPrimitive } from "../../../components/LoadingPrimitive"
import { apiFetch } from "../adminApi"
import { announceQueued } from "../../../data/queuedOps"
import { AddToSeriesSection, DangerZone, MergeNewSection, PanelHead } from "./MergeSections"
import { IgnoredList } from "./IgnoredList"
import { canApply, isActionable, isAutoApplicable, selectedBookIds, type MergeSuggestion } from "./mergeSuggestions"

const NONE: ReadonlySet<string> = new Set()
const ALL_KEY = "__all__"
// The server answers with the PREVIOUS list (`stale`) when only index.json changed (new books were saved) and recomputes for
// 8-20 s, longer while a crawl keeps rewriting the index. Ask again every 2 s for up to 2 minutes (it used to be 8 tries,
// ~10 s: the panel then kept showing the old list as if it were final), and say so while the list is not fresh.
const STALE_RETRY_MS = 2000
const STALE_MAX_TRIES = 60

export function MergePanel({ onChanged, onCount }: {
  onChanged: () => void
  /** Reports the pending (undismissed) suggestion count so a host can badge it. */
  onCount?: (n: number) => void
}) {
  const [suggestions, setSuggestions] = React.useState<MergeSuggestion[]>([])
  const [loading, setLoading]         = React.useState(false)
  const [dismissed, setDismissed]     = React.useState<Set<string>>(new Set())
  // Group keys whose request is queued or running. A card is hidden the moment it is clicked, so this only marks work in
  // flight; it no longer locks the OTHER cards (one slow Merge used to disable the whole panel until it finished).
  const [pending, setPending]         = React.useState<ReadonlySet<string>>(NONE)
  const [err, setErr]                 = React.useState("")
  const [resetting, setResetting]     = React.useState(false)
  // Series title the user typed per suggestion (group_key -> text); untouched cards use the suggested one.
  const [titleEdits, setTitleEdits]   = React.useState<Record<string, string>>({})
  const titleOf = (sg: MergeSuggestion) => titleEdits[sg.group_key] ?? sg.series_title
  const editTitle = (sg: MergeSuggestion, value: string) => setTitleEdits(prev => ({ ...prev, [sg.group_key]: value }))
  // Members unticked on each card (group_key -> file_ids); everything starts ticked.
  const [unticked, setUnticked]       = React.useState<Record<string, Set<string>>>({})
  const excludedOf = (sg: MergeSuggestion): ReadonlySet<string> => unticked[sg.group_key] ?? NONE
  function toggleMember(sg: MergeSuggestion, fileId: string) {
    setUnticked(prev => {
      const next = new Set(prev[sg.group_key] ?? [])
      if (next.has(fileId)) next.delete(fileId); else next.add(fileId)
      return { ...prev, [sg.group_key]: next }
    })
  }
  // Ignored groups, loaded when the "Ignored" list is opened (computing them takes a few seconds on the PC).
  const [ignored, setIgnored]         = React.useState<MergeSuggestion[] | null>(null)
  const [ignoredLoading, setIgnoredLoading] = React.useState(false)
  async function loadIgnored() {
    setIgnoredLoading(true)
    try {
      const d = await apiFetch("/api/series/suggestions/ignored")
      setIgnored(Array.isArray(d?.ignored) ? d.ignored : [])
    } catch (e: any) {
      setErr(e?.message || String(e))
    } finally { setIgnoredLoading(false) }
  }
  async function restoreIgnored(groupKey: string) {
    setErr("")
    try {
      const r = await apiFetch("/api/series/suggestions/unignore", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ group_key: groupKey }),
      })
      if (r?.queued) announceQueued()
      setIgnored(prev => (prev ? prev.filter(sg => sg.group_key !== groupKey) : prev))
      undismiss(groupKey)
      void load(false, true)
    } catch (e: any) {
      setErr(e?.message || String(e))
    }
  }
  // your-domain.example serves the list the PC last synced (not live); null = live from the PC.
  const [snapshotAt, setSnapshotAt]   = React.useState<string | null>(null)
  // Works the suggestion pass cannot look at (no known author): said out loud instead of silently missing.
  // 'updating' = the list on screen is the server's previous one and a fresh one is being computed; 'gave-up' = it never arrived.
  const [freshness, setFreshness] = React.useState<'' | 'updating' | 'gave-up'>('')

  // Only kinds the inbox has a section for. Registered series are shown by the
  // Series Registry list, not here (user decision 2026-09-25); an old server that
  // still sends `already-registered` rows is ignored rather than rendered.
  const visible = suggestions.filter(sg => !dismissed.has(sg.group_key) && isActionable(sg))
  const autoApplicable = visible.filter(isAutoApplicable)
  const addToSeries = visible.filter(sg => sg.kind === 'add-to-series')
  const normalMerges = visible.filter(sg => sg.kind === 'consolidate')

  React.useEffect(() => { onCount?.(visible.length) }, [visible.length, onCount])

  // The server answers at once with the previous list (`stale`) while it recomputes in the background; ask
  // again a moment later, quietly, until the list is fresh (bounded, and stopped on unmount).
  const staleRetry = React.useRef<ReturnType<typeof setTimeout> | null>(null)
  const staleTries = React.useRef(0)
  React.useEffect(() => () => { if (staleRetry.current) clearTimeout(staleRetry.current) }, [])

  async function load(resetDismissed = true, fresh = false) {
    if (staleRetry.current) { clearTimeout(staleRetry.current); staleRetry.current = null }
    setLoading(true); setErr("")
    try {
      const d = await apiFetch(fresh ? "/api/series/suggestions?fresh=1" : "/api/series/suggestions")
      setSuggestions(d.suggestions ?? [])
      setSnapshotAt(d.snapshot ? String(d.generated_at || "unknown time") : null)
      if (resetDismissed) setDismissed(new Set())
      if (d.stale && staleTries.current < STALE_MAX_TRIES) {
        staleTries.current += 1
        setFreshness('updating')
        staleRetry.current = setTimeout(() => { void load(false) }, STALE_RETRY_MS)
      } else {
        setFreshness(d.stale ? 'gave-up' : '')
        staleTries.current = 0
      }
    } catch (e: any) {
      setErr(String(e))
    } finally {
      setLoading(false)
    }
  }

  React.useEffect(() => { load() }, [])

  function dismiss(key: string) {
    setDismissed(prev => new Set([...prev, key]))
  }
  function undismiss(key: string) {
    setDismissed(prev => { const n = new Set(prev); n.delete(key); return n })
  }

  // Register the group as a core.series_registry series (the physical merge
  // was retired — commit 61bbfa2). Returns an error string for the soft
  // "registered 0" case, else null (network/HTTP errors throw via apiFetch).
  async function applyOne(sg: MergeSuggestion): Promise<string | null> {
    // The title shown on the card is the title that gets registered; a blank field sends none (the server derives one).
    // Add-to-series joins an EXISTING series: send a title only when the user actually changed the field (that
    // renames the series). Left alone, nothing is sent, the series keeps its title and the server skips deriving
    // one from every member's metadata (adding to a 60-member series took 4.4 s).
    const typed = titleOf(sg).trim()
    const seriesName = sg.kind === 'add-to-series' && typed === sg.series_title.trim() ? '' : typed
    const d = await apiFetch("/api/series/consolidate-group", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        author: sg.author, series_key: sg.series_key, book_ids: selectedBookIds(sg, excludedOf(sg)),
        ...(seriesName ? { series_name: seriesName } : {}),
      }),
    })
    // The site queues the write (202): nothing is applied yet, so there is no result to judge.
    if (d.queued) { announceQueued(); return null }
    if ((d.merged ?? 0) === 0 && !d.already_done) {
      return `${sg.series_title}: registration failed — no output.txt or parse error`
    }
    return null
  }

  // Every write (Merge, Separate, Accept All) goes through ONE queue: the click returns at once, the requests reach
  // the server one after another (two registry writes at the same time would race), and the suggestion list is
  // reloaded once, when the queue is empty -- not after every card.
  const queue = React.useRef<Promise<void>>(Promise.resolve())
  const queued = React.useRef(0)
  const needsReload = React.useRef(false)
  const failures = React.useRef<string[]>([])
  function setPendingKeys(keys: string[], on: boolean) {
    setPending(prev => {
      const next = new Set(prev)
      for (const key of keys) { if (on) next.add(key); else next.delete(key) }
      return next
    })
  }
  function enqueue(keys: string[], job: () => Promise<void>) {
    setPendingKeys(keys, true)
    queued.current += 1
    queue.current = queue.current.then(job).catch(() => {}).then(async () => {
      setPendingKeys(keys, false)
      queued.current -= 1
      if (queued.current > 0) return
      const reload = needsReload.current
      const failed = failures.current
      needsReload.current = false; failures.current = []
      if (reload) await load(false)                    // load() clears the error banner, so failures are shown after it
      if (failed.length) setErr(failed.join("\n"))
    })
  }
  function fail(sg: MergeSuggestion, reason: string) {
    undismiss(sg.group_key)
    failures.current.push(reason)
    setErr(reason)
  }

  function accept(sg: MergeSuggestion) {
    if (!canApply(sg, excludedOf(sg))) { setErr("Tick at least 2 files (or 1 new file to add)."); return }
    dismiss(sg.group_key); setErr("")
    enqueue([sg.group_key], async () => {
      try {
        const failReason = await applyOne(sg)
        if (failReason) { fail(sg, failReason); return }
        onChanged()
        needsReload.current = true
      } catch (e: any) {
        fail(sg, e?.message || String(e))
      }
    })
  }

  function ignore(sg: MergeSuggestion) {
    dismiss(sg.group_key); setErr("")
    enqueue([sg.group_key], async () => {
      try {
        const r = await apiFetch("/api/series/suggestions/ignore", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ group_key: sg.group_key, book_ids: sg.book_ids }),
        })
        if (r?.queued) announceQueued()
      } catch (e: any) {
        fail(sg, e?.message || String(e))
      }
    })
  }

  // Applies only consolidate / add-to-series suggestions (isAutoApplicable):
  // it used to push every visible row -- including the read-only history rows
  // -- through /api/series/consolidate-group.
  function acceptAll() {
    const all = [...autoApplicable]
    all.forEach(sg => dismiss(sg.group_key)); setErr("")
    enqueue([ALL_KEY], async () => {
      try {
        for (const sg of all) {
          if (!canApply(sg, excludedOf(sg))) { undismiss(sg.group_key); continue }
          const failReason = await applyOne(sg)
          if (failReason) fail(sg, failReason)
        }
        onChanged()
        needsReload.current = true
      } catch (e: any) {
        all.forEach(sg => undismiss(sg.group_key))
        failures.current.push(e?.message || String(e))
        setErr(e?.message || String(e))
      }
    })
  }

  async function resetRegistry() {
    if (!confirm("This will delete all series registry definitions. Books with the same series_id will be re-detected as consolidation candidates. Continue?")) return
    setResetting(true); setErr("")
    try {
      await apiFetch("/api/series/registry-reset", { method: "POST" })
      onChanged()
      await load(true, true)
    } catch (e: any) {
      setErr(e?.message || String(e))
    } finally {
      setResetting(false)
    }
  }

  return (
    <section className="adm-card adm-merge-panel">
      <PanelHead
        pendingCount={visible.length}
        autoCount={autoApplicable.length}
        pending={pending}
        loading={loading}
        onAcceptAll={acceptAll}
        onReload={() => load(true, true)}
      />

      {snapshotAt && <p className="p p--faint p--compact adm-merge-snapshot">{`Snapshot ${snapshotAt}`}</p>}

      {err && <p className="p p--faint p--compact adm-merge-error">{err}</p>}

      {freshness === 'updating' && <p className="p p--faint p--compact adm-merge-skipped">{"Updating…"}</p>}
      {freshness === 'gave-up' && <p className="p p--faint p--compact adm-merge-skipped">{"May be out of date"}</p>}

      {loading && !suggestions.length
        ? <LoadingPrimitive />
        : visible.length === 0
          ? <p className="p p--faint p--compact adm-merge-empty">{"No merge candidates"}</p>
          : (
            <div className="adm-merge-list">
              {normalMerges.length > 0 && (
                <MergeNewSection
                  items={normalMerges} pending={pending} onAccept={accept} onIgnore={ignore}
                  titleOf={titleOf} excludedOf={excludedOf} onToggle={toggleMember} onTitleChange={editTitle}
                />
              )}
              {addToSeries.length > 0 && (
                <AddToSeriesSection
                  items={addToSeries} pending={pending} onAccept={accept} onIgnore={ignore}
                  titleOf={titleOf} excludedOf={excludedOf} onToggle={toggleMember} onTitleChange={editTitle}
                />
              )}
            </div>
          )
      }

      {!snapshotAt && (
        <IgnoredList
          items={(ignored ?? []).map(sg => ({
            key: sg.group_key,
            title: sg.series_title,
            sub: `${sg.author} · ${(sg.book_ids || []).length} files`,
          }))}
          loading={ignoredLoading}
          onOpen={() => void loadIgnored()}
          onRestore={key => void restoreIgnored(key)}
        />
      )}

      <DangerZone resetting={resetting} disabled={pending.size > 0} onReset={resetRegistry} />
    </section>
  )
}
