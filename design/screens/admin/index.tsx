import type { Book } from "../../types"
import React from "react"
import { EDIT_LIST_FIELDS, apiFetch, notifyRefresh, pollJobResult, summarizeJobResult } from "./adminApi"
import type { AdminOperation, BookItem, OperationPlan, OperationPlanItem } from "./adminApi"
import { DangerConfirmModal } from "./components/SharedUI"
import { Modal, ModalBody, ModalFoot } from "../../components/Modal"
import { CrawlTab } from "./tabs/CrawlTab"
import { OrganizeTab } from "./tabs/OrganizeTab"
import { SeriesTab } from "./tabs/SeriesTab"
import { DuplicatesTab } from "./tabs/DuplicatesTab"
import { fetchDupesBooks } from "../../data/dupesClient"
import { AppHeader } from "../../components/AppHeader"
import { ScrollTabs } from "../../components/ScrollTabs"
import { hasBottomNav } from "../../components/BottomNav"
import { AppBreadcrumb, type BreadcrumbItem } from "../../components/AppNav"
import { useAdminStatus } from "./useAdminStatus"
import { applySeriesChange, type SeriesChange } from "./seriesMembership"

const AUTO_REBUILD_KEY = "bookchive:auto-rebuild"

// English-only, regardless of `lang` -- mixing an English "Management"
// brand with Korean tab labels on the same breadcrumb row read as
// inconsistent (user request, 2026-08-27: "한영 혼용은 촌스럽다").
// Settings leads (user, 2026-10-14) and is the tab Management opens on -- it took the
// place of the removed "Manage" tab and also hosts the queued-operations list.
const TAB_META: { id: ManagementTab; label: string }[] = [
  { id: "settings", label: "Settings" },
  { id: "data", label: "Import" },
  { id: "organize", label: "Edit" },
  { id: "series", label: "Series" },
  { id: "dupes", label: "Dupes" },
]

const REBUILD_OP: AdminOperation = {
  id: "rebuild", kind: "manage",
  affectsLibrary: false, titleEn: "Auto-rebuild", descEn: "",
}

function shouldAutoRebuild(op: AdminOperation): boolean {
  if (op.affectsLibrary === false) return false
  if (op.id.endsWith("-dry")) return false
  return true
}

type ManagementTab = "settings" | "data" | "organize" | "series" | "dupes"

export function AdminScreen({ settingsPanel = null, onNav, breadcrumbOpen, setBreadcrumbOpen, libraryBooks = [], onDeleteBooks }: {
  settingsPanel?: React.ReactNode
  libraryBooks?: Book[]
  onDeleteBooks?: (ids: string[]) => void
  onNav: (screen: string) => void
  breadcrumbOpen: boolean
  setBreadcrumbOpen: React.Dispatch<React.SetStateAction<boolean>>
}) {
  const [tab, setTab]         = React.useState<ManagementTab>("settings")
  const { status, setStatus } = useAdminStatus()
  const [busyId, setBusyId]   = React.useState("")
  const [planBusy, setPlanBusy] = React.useState("")
  const [toast, setToast]     = React.useState("")
  const [confirmOp, setConfirmOp] = React.useState<{ op: AdminOperation; extraArg?: string } | null>(null)
  const [preview, setPreview] = React.useState<{ op: AdminOperation; extraArg?: string; plan: OperationPlan } | null>(null)
  // The toggle UI for this was removed (user request, 2026-08-26 -- unify
  // Management's header into breadcrumb styling, delete the auto-rebuild
  // button). Reading the persisted value only (no setter -- nothing can
  // change it anymore) keeps every existing user's current effective
  // behavior exactly as it was, rather than silently flipping everyone to
  // one hardcoded default. [Cleaning] if this needs to be user-adjustable
  // again, the new 설정/Settings tab (settingsPanel prop) is the natural
  // home for it -- not re-adding a header button.
  const autoRebuild = localStorage.getItem(AUTO_REBUILD_KEY) === "1"

  const [books, setBooks]               = React.useState<BookItem[]>([])
  const [booksLoading, setBooksLoading] = React.useState(true)
  const [search, setSearch]             = React.useState("")
  const [selectedId, setSelectedId]     = React.useState<string | null>(null)

  // Keep the tab you are on in view, and slide the one underline under it (its x / width are CSS variables, see admin.css).
  const tabNavRef = React.useRef<HTMLElement>(null)
  React.useLayoutEffect(() => {
    const nav = tabNavRef.current
    if (!nav) return
    const place = () => {
      const on = nav.querySelector<HTMLElement>(".app-breadcrumb__segment.is-active")
      if (!on) return
      nav.style.setProperty("--tab-x", `${on.offsetLeft}px`)
      nav.style.setProperty("--tab-w", `${on.offsetWidth}px`)
    }
    place()
    nav.querySelector<HTMLElement>(".app-breadcrumb__segment.is-active")
      ?.scrollIntoView?.({ inline: "nearest", block: "nearest" })
    const watch = new ResizeObserver(place)
    watch.observe(nav)
    return () => watch.disconnect()
  }, [tab, selectedId, books.length])

  React.useEffect(() => {
    if (!toast) return
    const t = setTimeout(() => setToast(""), 3500)
    return () => clearTimeout(t)
  }, [toast])

  React.useEffect(() => {
    apiFetch(`/api/files/output?offset=0&limit=5000&fields=${EDIT_LIST_FIELDS}`)
      .then(d => setBooks(d.items || []))
      .catch(() => {})
      .finally(() => setBooksLoading(false))
    // The page above stops at 5000 rows and the library holds more, so the books without an author that fall past it never
    // reached the "No author" list (Dupes counted 66, this list 55). Ask the server for exactly those and add what is missing.
    apiFetch(`/api/files/output?author=unknown&offset=0&limit=5000&fields=${EDIT_LIST_FIELDS}`)
      .then(d => setBooks(prev => {
        const seen = new Set(prev.map(b => b.id))
        const extra = (d.items || []).filter((b: BookItem) => !seen.has(b.id))
        return extra.length ? [...prev, ...extra] : prev
      }))
      .catch(() => {})
  }, [])

  function opLabel(op: AdminOperation) {
    return op.titleEn
  }

  // Background work is serialized by the server queue; only the clicked request stays busy.
  const effectiveBusy = planBusy || busyId

  // Fire-and-forget: poll this job's own result by job_id and surface a
  // completion toast once it leaves "pending", instead of leaving the user
  // to infer success/failure from a live log panel (removed -- see DEVLOG
  // [Admin work-log removal]). Deliberately not awaited by its caller so
  // multiple ops queued in quick succession each get their own independent
  // poll rather than sharing one ref-based interval.
  function notifyOnJobDone(jobId: string, label: string) {
    pollJobResult(jobId).then(r => {
      if (r.status === "error") {
        setToast(`Error: ${label} — ${r.message || ""}`)
      } else if (r.status === "done") {
        const extra = summarizeJobResult(r.result)
        setToast(`Done: ${label}${extra ? ` — ${extra}` : ""}`)
      }
      // cancelled/timeout: no extra toast, matches the prior no-signal behavior
    })
  }

  async function tryRunOp(op: AdminOperation, extraArg?: string): Promise<string | undefined> {
    if (planBusy || busyId === op.id) return undefined
    // Preview and danger-confirm defer the actual run to a later, separate
    // click (previewOp's own apply button / the confirm modal's onConfirm)
    // that doesn't feed back to this call -- nothing to return here yet.
    if (op.supportsPreview) { previewOp(op, extraArg); return undefined }
    if (op.danger) { setConfirmOp({ op, extraArg }); return undefined }
    return runOp(op, extraArg)
  }

  async function previewOp(op: AdminOperation, extraArg?: string) {
    setPlanBusy(op.id)
    setToast(`Preview: ${opLabel(op)}`)
    try {
      const plan = await apiFetch(`/api/admin/ops/${op.id}/preview`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(extraArg ? { extra_args: [extraArg] } : {}),
      })
      setPreview({ op, extraArg, plan })
      setToast("")
    } catch (e: any) {
      setToast(`Preview error: ${e.message}`)
    } finally {
      setPlanBusy("")
    }
  }

  // Shared post-queue tail for applyPlan()/runOp(): nudge other tabs to
  // refetch, wait ~200ms for the job thread to start, then grab a fresh
  // status snapshot and maybe chain an auto-rebuild. Queuing itself, toast
  // text, and error handling stay per-caller since those differ between
  // apply-plan and single-op runs.
  async function refreshAfterQueue(rebuildIfEnabled: boolean) {
    notifyRefresh()
    await new Promise(r => setTimeout(r, 200))
    const sd = await apiFetch("/api/status")
    setStatus(sd)
    if (autoRebuild && rebuildIfEnabled) {
      setTimeout(() => runOp(REBUILD_OP), 300)
    }
  }

  async function applyPlan(itemIds?: string[]) {
    if (!preview || planBusy) return
    const { op, extraArg } = preview
    setPlanBusy(op.id)
    try {
      const result = await apiFetch(`/api/admin/ops/${op.id}/apply`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...(extraArg ? { extra_args: [extraArg] } : {}),
          ...(itemIds ? { itemIds } : { all: true }),
        }),
      })
      setToast("Apply job queued")
      setPreview(null)
      await refreshAfterQueue(true)
      if (result?.job_id) notifyOnJobDone(result.job_id, opLabel(op))
    } catch (e: any) {
      setToast(`Apply error: ${e.message}`)
    } finally {
      setPlanBusy("")
    }
  }

  // Returns the started job's job_id (from POST /api/run/<action>'s
  // response) so a caller that needs its own result -- e.g.
  // PlatformSection.tsx polling GET /api/jobs/<job_id>/result instead of
  // scraping the shared log buffer, see DEVLOG [Cleaning] Part① -- can grab
  // it. undefined on failure; existing fire-and-forget callers that ignore
  // the return value are unaffected.
  async function runOp(op: AdminOperation, extraArg?: string): Promise<string | undefined> {
    const willQueue = !!status?.running || Number(status?.queued_count || 0) > 0 || !!busyId
    setBusyId(op.id)
    setToast(willQueue
      ? (`Adding to queue: ${opLabel(op)}`)
      : (`Started: ${opLabel(op)}`))
    try {
      const url  = op.kind === "manage" ? "/api/run/manage-op" : `/api/run/${op.id}`
      const body: Record<string, unknown> = op.kind === "manage"
        ? { op: op.id, ...(extraArg ? { extra_args: [extraArg] } : {}) }
        : { ...(op.extra ?? {}) }
      const result = await apiFetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      })
      const queued = !!result?.queued || willQueue
      setToast(queued
        ? (`Queued · Runs after the current job: ${opLabel(op)}`)
        : (`Started: ${opLabel(op)}`))
      await refreshAfterQueue(shouldAutoRebuild(op))
      if (result?.job_id) notifyOnJobDone(result.job_id, opLabel(op))
      return result?.job_id
    } catch (e: any) {
      setToast(`Error: ${e.message}`)
      return undefined
    } finally {
      setBusyId("")
    }
  }

  const [searchResults, setSearchResults] = React.useState<BookItem[] | null>(null)

  // A series write that went through (Edit tab > series panel): patch the loaded file list in place instead of
  // refetching all 5000 rows. Rows of a running search are left as they are -- they only feed the book switcher.
  function onSeriesChange(change: SeriesChange) {
    setBooks(prev => applySeriesChange(prev, change))
    notifyRefresh()
  }

  React.useEffect(() => {
    const q = search.trim()
    if (!q) { setSearchResults(null); return }
    const timer = setTimeout(() => {
      apiFetch(`/api/files/output?q=${encodeURIComponent(q)}&limit=500&fields=${EDIT_LIST_FIELDS}`)
        .then(d => setSearchResults(d.items || []))
        .catch(() => setSearchResults([]))
    }, 300)
    return () => clearTimeout(timer)
  }, [search])

  const filteredBooks = searchResults ?? books
  // Looked up against the UNFILTERED master list, not filteredBooks --
  // "is a book open" (which drives the breadcrumb/tab-row split below) must
  // not depend on whether the CURRENT search query happens to still match
  // the open book. Using filteredBooks here used to desync the breadcrumb
  // from the still-open editor the instant a search excluded it (devlogs/
  // TODO.md, found 2026-08-27, "Typing an unrelated search query while
  // editing a book... desyncs the header breadcrumb/tab row").
  const selectedBook = tab === "organize" ? books.find(b => b.id === selectedId) : undefined

  // Clicking "Management" (root) or the "책" tab segment both mean "back out
  // of the book editor to the tab level" while staying on this screen --
  // only a click on Library/Notes in the root dropdown should actually leave
  // Management (delegated to the real cross-screen onNav).
  function handleBreadcrumbNav(screen: string) {
    if (screen === "management") { setSelectedId(null); return }
    onNav(screen)
  }

  const breadcrumbItems: BreadcrumbItem[] = selectedBook
    ? [
        { label: "Manage", path: "/management", screen: "management" },
        { label: "Edit", path: "/management", screen: "management" },
        { label: selectedBook.title || selectedBook.id, path: "/management", screen: "management" },
      ]
    : [{ label: "Manage", path: "/management", screen: "management" }]

  return (
    <div className={`adm-root${selectedBook ? "" : " adm-root--tabs"}`}>
      <AppHeader pinned={!selectedBook && hasBottomNav("management")}>
        {!selectedBook && hasBottomNav("management") ? (
          // the app: the tabs ARE the header, big and sideways-scrolling (like Library's kinds)
          <ScrollTabs label="Management tabs" tabs={TAB_META} active={tab} onSelect={id => setTab(id as ManagementTab)} />
        ) : (<>
        <AppBreadcrumb
          items={breadcrumbItems}
          rootScreen="management"
          open={breadcrumbOpen}
          setOpen={setBreadcrumbOpen}
          onNav={handleBreadcrumbNav}
        />
        {!selectedBook && (
          <nav className="app-breadcrumb adm-tab-nav" aria-label={"Management tabs"} ref={tabNavRef}>
            {TAB_META.map(t => (
              <React.Fragment key={t.id}>
                <span className="app-breadcrumb__sep">/</span>
                <button
                  type="button"
                  className={`app-breadcrumb__segment${tab === t.id ? " is-active" : ""}`}
                  onClick={() => setTab(t.id)}
                >
                  {t.label}
                </button>
              </React.Fragment>
            ))}
          </nav>
        )}
        <span className="app-header__spacer" />
        </>)}
      </AppHeader>


      <div className="adm-content-shell">
      <div className="adm-body">
        {tab === "data" && (
          <CrawlTab
            busyId={effectiveBusy}
            runOp={tryRunOp}
            setToast={setToast}
          />
        )}
        {tab === "organize" && (
          <OrganizeTab
            books={filteredBooks}
            allBooks={books}
            loading={booksLoading}
            search={search}
            setSearch={setSearch}
            selectedId={selectedId}
            setSelectedId={setSelectedId}
            runOp={tryRunOp}
            onBookChanged={(id, patch) =>
              setBooks(prev => prev.map(b => b.id === id ? { ...b, ...patch } : b))
            }
            onSeriesChange={onSeriesChange}
            setToast={setToast}
          />
        )}
        {tab === "series" && (
          <SeriesTab
            setToast={setToast}
          />
        )}
        {tab === "dupes" && (
          <DuplicatesTab books={libraryBooks} onDelete={ids => onDeleteBooks?.(ids)} loadBooks={fetchDupesBooks} />
        )}
        {tab === "settings" && settingsPanel}
      </div>
      </div>

      {confirmOp && (
        <DangerConfirmModal
          op={confirmOp.op}
          onConfirm={() => { const { op, extraArg } = confirmOp!; setConfirmOp(null); runOp(op, extraArg) }}
          onCancel={() => setConfirmOp(null)}
        />
      )}

      {preview && (
        <OperationPlanModal
          plan={preview.plan}
          busy={!!planBusy}
          onApplyItem={(item) => applyPlan([item.itemId])}
          onApplyAll={() => applyPlan()}
          onClose={() => setPreview(null)}
        />
      )}

      {toast && <div className="adm-toast">{toast}</div>}
    </div>
  )
}

function OperationPlanModal({ plan, busy, onApplyItem, onApplyAll, onClose }: {
  plan: OperationPlan
  busy: boolean
  onApplyItem: (item: OperationPlanItem) => void
  onApplyAll: () => void
  onClose: () => void
}) {
  const items = plan.items || []
  return (
    <Modal onClose={onClose} title={plan.title} size="tall" className="adm-plan-modal">
      <ModalBody>
        <div className="adm-plan-head">
          <div className="p p--soft p--compact adm-plan-summary">{plan.summary}</div>
          <span className={`adm-plan-risk adm-plan-risk--${plan.risk || "medium"}`}>{plan.risk || "medium"}</span>
        </div>

        {plan.warnings?.length ? (
          <div className="adm-plan-warnings">
            {plan.warnings.map((w, i) => <div key={i}>{w}</div>)}
          </div>
        ) : null}

        <div className="adm-plan-list">
          {items.map(item => (
            <div key={item.itemId} className="adm-plan-item">
              <div className="adm-plan-item__main">
                <div className="adm-plan-item__title">{item.title}</div>
                {item.summary && <div className="adm-plan-item__summary">{item.summary}</div>}
                {item.actions?.length ? (
                  <ul className="adm-plan-actions">
                    {item.actions.map((a, i) => <li key={i}>{a}</li>)}
                  </ul>
                ) : null}
                {item.warnings?.length ? (
                  <div className="adm-plan-item__warnings">
                    {item.warnings.map((w, i) => <span key={i}>{w}</span>)}
                  </div>
                ) : null}
              </div>
              <button className="adm-btn adm-btn--primary" disabled={busy} onClick={() => onApplyItem(item)}>
                {"Apply"}
              </button>
            </div>
          ))}
          {items.length === 0 && (
            <div className="p p--faint p--compact adm-plan-empty">{"No items to apply"}</div>
          )}
        </div>
      </ModalBody>

      <ModalFoot>
        <button type="button" className="btn" onClick={onClose} disabled={busy}>
          {"Close"}
        </button>
        <button type="button" className="btn btn--strong" onClick={onApplyAll} disabled={busy || items.length === 0}>
          {"Apply all"}
        </button>
      </ModalFoot>
    </Modal>
  )
}
