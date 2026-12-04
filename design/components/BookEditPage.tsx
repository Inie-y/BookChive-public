import React from "react"
import { LoadingPrimitive } from "./LoadingPrimitive"
import { apiFetchBookDetail } from "../data/libraryClient"
import { parseTagsInput } from "../utils"
import { BookMetaLine } from "./BookMetaLine"
import { CommentList } from "./CommentList"
import type { BookComment } from "../types"
import { ChapterEditorPanel, type ChapterEditorPanelHandle } from "./ChapterEditorPanel"
import { useIsDesktop } from "../hooks/useIsDesktop"
import { setCssVars } from "../dom-vars"
import { IconPanelLeft } from "../icons"

// Unified book-edit page -- Slice 1 of the Admin/user mode retirement TODO
// (devlogs/TODO.md, "Retire the Admin/user mode distinction..."). Originally
// matched the confirmed Claude Design mockup (Main.dc.html, published at
// https://claude.ai/code/artifact/0fd46678-ee79-4760-aba7-56489e6d6124):
// collapsible Notion-style sidebar + always-visible title/author/subtitle +
// an 8-field collapsible properties section, all inline below the title,
// + chapter body editing.
//
// REVISED 2026-10-14 (user): the separate Metadata sidebar (and its toggle) is gone; the properties sit in a
// header block right under the title and are always editable in place. The center column is the title, that
// header, and the chapter body.
//
// Scope of this slice: metadata properties (backed by the existing
// PATCH /api/book/meta, same field set BookPanel.tsx's MetaForm already
// sends) and chapter switching. Chapter body editing is delegated to the
// existing ChapterEditorPanel unchanged -- the mockup's richer block
// toolbar (align/callout/bubble/font pickers/etc.) depends on the separate
// "chapter-body editor rewrite" TODO (CodeMirror 6 widget/decoration
// model) and is intentionally not built here.
//
// Two live callers as of 2026-08-27 (the "not wired in yet" note above was
// stale -- both wirings happened without this comment being updated):
// app.tsx's "edit" route (reached from BookDetailScreen's Edit button, no
// surrounding chrome of its own -- onHome is the only way back to the
// library root there) and BookPanel.tsx (Admin's Edit tab, wrapped in
// AppHeader/AppBreadcrumb, which supplies its own navigation).

export interface BookEditChapter {
  title: string
  body: string
  adult?: boolean
}

export interface BookEditBook {
  id: string
  title: string
  subtitle?: string
  author: string
  adult?: boolean
  tags?: string[]
  fandom?: string
  pairing?: string[]
  view_count?: number
  date?: string
  source?: string
  source_url?: string   // the crawled URL; shown when no source override was typed
  chapters: BookEditChapter[]
}

type SaveState = "saved" | "saving" | "unsaved"

function useBookEditData(bookId: string) {
  const [detail, setDetail] = React.useState<BookEditBook | null>(null)
  const [loading, setLoading] = React.useState(true)
  const [loadError, setLoadError] = React.useState(false)

  React.useEffect(() => {
    let cancelled = false
    setLoading(true)
    setDetail(null)
    setLoadError(false)
    apiFetchBookDetail(bookId)
      .then(({ data }) => { if (!cancelled) setDetail({ ...data.book, chapters: data.chapters || [] }) })
      .catch(() => { if (!cancelled) setLoadError(true) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [bookId])

  return { detail, setDetail, loading, loadError }
}

// saveState lives in BookEditPage itself now, not here -- a single save
// action must cover both this hook's PATCH /api/book/meta and
// ChapterEditorPanel's own PATCH /api/book/chapter (see devlogs/TODO.md,
// "BookEditPage currently has TWO independent save buttons"), so no single
// piece owns the combined result. `onDirty` marks the shared state dirty;
// `save()` reports success/failure back to the caller instead of setting
// any state of its own.
function useMetaFields(
  detail: BookEditBook | null,
  onChanged: ((patch: Partial<BookEditBook> & { id: string }) => void) | undefined,
  onDirty: () => void,
  onError?: (message: string) => void,
) {
  const [title, setTitleRaw]       = React.useState("")
  const [subtitle, setSubtitleRaw] = React.useState("")
  const [author, setAuthorRaw]     = React.useState("")
  const [tags, setTagsRaw]         = React.useState("")
  const [fandom, setFandomRaw]     = React.useState("")
  const [pairing, setPairingRaw]   = React.useState("")
  const [adult, setAdultRaw]       = React.useState(false)
  const [viewCount, setViewCountRaw] = React.useState("")
  const [date, setDateRaw]         = React.useState("")
  const [source, setSourceRaw]     = React.useState("")

  // The values the form was loaded with. Save sends ONLY fields that differ from
  // these: the book served to the web has no source/date/view_count, so those
  // inputs start empty, and sending them blindly overwrote the PC's values with ""
  // on any unrelated edit (bug 2026-10-13).
  const baseline = React.useRef<Record<string, string | boolean>>({})

  React.useEffect(() => {
    if (!detail) return
    baseline.current = {
      title: detail.title || "",
      subtitle: detail.subtitle || "",
      author: detail.author || "",
      tags: (detail.tags || []).join(", "),
      fandom: detail.fandom || "",
      pairing: (detail.pairing || []).join(", "),
      adult: !!detail.adult,
      view_count: detail.view_count != null ? String(detail.view_count) : "",
      date: detail.date || "",
      source: (detail.source || detail.source_url || ""),
    }
    setTitleRaw(detail.title || "")
    setSubtitleRaw(detail.subtitle || "")
    setAuthorRaw(detail.author || "")
    setTagsRaw((detail.tags || []).join(", "))
    setFandomRaw(detail.fandom || "")
    setPairingRaw((detail.pairing || []).join(", "))
    setAdultRaw(!!detail.adult)
    setViewCountRaw(detail.view_count != null ? String(detail.view_count) : "")
    setDateRaw(detail.date || "")
    setSourceRaw((detail.source || detail.source_url || ""))
  }, [detail?.id])

  function fieldSetter<T>(setter: React.Dispatch<React.SetStateAction<T>>) {
    return (v: T) => { setter(v); onDirty() }
  }

  const save = React.useCallback(async (): Promise<boolean> => {
    if (!detail || !title.trim()) return false
    const base = baseline.current
    const patch: Partial<BookEditBook> & { id: string } = { id: detail.id }
    const changed = (key: string, now: string | boolean) => now !== (base[key] ?? (typeof now === "boolean" ? false : ""))
    if (changed("title", title.trim())) patch.title = title.trim()
    if (changed("subtitle", subtitle.trim())) patch.subtitle = subtitle.trim()
    if (changed("author", author.trim())) patch.author = author.trim()
    if (changed("adult", adult)) patch.adult = adult
    if (changed("tags", parseTagsInput(tags).join(", "))) patch.tags = parseTagsInput(tags)
    if (changed("fandom", fandom.trim())) patch.fandom = fandom.trim()
    if (changed("pairing", parseTagsInput(pairing).join(", "))) patch.pairing = parseTagsInput(pairing)
    if (changed("view_count", viewCount.trim()) && viewCount.trim() !== "") patch.view_count = Number(viewCount.trim())
    if (changed("date", date.trim())) patch.date = date.trim()
    if (changed("source", source.trim())) patch.source = source.trim()
    if (Object.keys(patch).length === 1) return true        // nothing changed: nothing to send
    try {
      const res = await fetch("/api/book/meta", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`)
      onChanged?.(patch)
      // What is saved is the new baseline: the next save compares with THIS, not with what the page was opened
      // with (a value changed back to its opening value, after a save, was otherwise "unchanged" and never sent).
      baseline.current = {
        title: title.trim(), subtitle: subtitle.trim(), author: author.trim(), adult,
        tags: parseTagsInput(tags).join(", "), fandom: fandom.trim(), pairing: parseTagsInput(pairing).join(", "),
        view_count: viewCount.trim(), date: date.trim(), source: source.trim(),
      }
      return true
    } catch (e: any) {
      onError?.(String(e?.message || e || "Save failed"))       // was swallowed: the page just stayed "Unsaved changes"
      return false
    }
  }, [detail, title, subtitle, author, adult, tags, fandom, pairing, viewCount, date, source, onChanged])

  return {
    title, setTitle: fieldSetter(setTitleRaw),
    subtitle, setSubtitle: fieldSetter(setSubtitleRaw),
    author, setAuthor: fieldSetter(setAuthorRaw),
    tags, setTags: fieldSetter(setTagsRaw),
    fandom, setFandom: fieldSetter(setFandomRaw),
    pairing, setPairing: fieldSetter(setPairingRaw),
    adult, setAdult: fieldSetter(setAdultRaw),
    viewCount, setViewCount: fieldSetter(setViewCountRaw),
    date, setDate: fieldSetter(setDateRaw),
    source, setSource: fieldSetter(setSourceRaw),
    save,
  }
}

const SAVE_LABELS: Record<SaveState, string> = {
  saved: "Saved",
  saving: "Saving…",
  unsaved: "Unsaved changes",
}

// The big book title: a one-row textarea that grows with the text, so a long title wraps instead of being cut
// off at the edge (the old single-line input hid everything past the width). Enter does not add a line.
function TitleField({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const ref = React.useRef<HTMLTextAreaElement>(null)
  React.useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    setCssVars(el, { "--title-h": null })
    setCssVars(el, { "--title-h": `${el.scrollHeight}px` })
  }, [value])
  return (
    <textarea
      ref={ref}
      className="title-input"
      rows={1}
      value={value}
      placeholder="Title"
      aria-label="Title"
      onChange={e => onChange(e.target.value.replace(/\n/g, " "))}
      onKeyDown={e => { if (e.key === "Enter") e.preventDefault() }}
    />
  )
}

function SaveStateChip({ state, note = "" }: { state: SaveState; note?: string }) {
  return (
    <span className={`save-state save-state--${state}`} title={note || undefined}>
      <span className="save-state__dot" aria-hidden="true" />
      {SAVE_LABELS[state]}
      {state === "unsaved" && note && <span className="save-state__note">{` -- ${note}`}</span>}
    </span>
  )
}

// Edits are saved by themselves this long after the last keystroke (the Save button still works at any time).
const AUTOSAVE_MS = 1500

function ChapterSidebar({
  bookTitle, chapters, chapterIdx, onSelect, railOpen, onToggleRail, onHome, sidebarTop, seriesPanel,
}: {
  bookTitle: string
  chapters: BookEditChapter[]
  chapterIdx: number
  onSelect: (i: number) => void
  railOpen: boolean
  onToggleRail: () => void
  onHome?: () => void
  // Lets a host (BookPanel.tsx) render its own content -- e.g. a book
  // switcher search box -- to the left of the collapse toggle, in the same
  // row (user request, 2026-08-27: consolidate the Edit tab's separate
  // book-search sidebar into this row instead of a whole extra column).
  sidebarTop?: React.ReactNode
  // The series the open file belongs to (BookPanel's SeriesPanel). It takes the top of the rail; the chapter list
  // moves under it and only shows when the file has more than one chapter -- a file is one post, so its single
  // "chapter" would only repeat the open row of the series list.
  seriesPanel?: React.ReactNode
}) {
  const showChapters = !seriesPanel || chapters.length > 1
  return (
    <div className={`toc-rail${railOpen ? "" : " is-collapsed"}`}>
      <div className="toc-rail__top">
        {sidebarTop}
        {/* Only rendered when a caller actually wires onHome (app.tsx's
            standalone "edit" route, which has no surrounding chrome of its
            own) -- inside Admin's BookPanel, the AppHeader/AppBreadcrumb
            above this already covers "back to library," so no icon here
            either (user request, 2026-08-27: the old "BookChive" text
            wordmark was redundant with that breadcrumb and got deleted). */}
        {onHome && (
          <button className="adm-btn adm-btn--sm" onClick={onHome} aria-label="Go to library" title="Go to library">
            Library
          </button>
        )}
        <button className="adm-btn adm-btn--sm bep-rail-btn" onClick={onToggleRail} aria-label="Collapse sidebar">
          <IconPanelLeft size={16} stroke={1.8} />
          Hide
        </button>
      </div>
      <div className="toc-rail__divider" />
      {seriesPanel}
      {showChapters && (
        <>
          {seriesPanel
            ? <div className="toc-rail__label">Chapters</div>
            : <div className="toc-rail__book"><span>{bookTitle}</span></div>}
          <div className="toc-list">
            {chapters.map((c, i) => (
              <div
                key={i}
                className={`bep-toc-item${i === chapterIdx ? " is-cur" : ""}`}
                onClick={() => onSelect(i)}
              >
                <span className="n">{String(i + 1).padStart(2, "0")}</span>
                <span>{c.title}</span>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  )
}

// The bar above the editor: sidebar toggle (only while the sidebar is hidden), the host's title block or a plain
// breadcrumb, the host's extra actions, the save state and Save. BookEditPage.css lays it out as one row on a desktop and
// as two rows on a phone, so every piece carries its own class.
function EditorTopbar({
  title, headerLeft, headerActions, onBack, railToggleLabel, onShowRail, saveState, saveNote, onSave, saveDisabled,
}: {
  title: string
  headerLeft?: React.ReactNode
  headerActions?: React.ReactNode
  onBack?: () => void
  /** null while the sidebar is open: its own "Hide" button is inside it, so the toggle only exists once it is hidden */
  railToggleLabel: string | null
  onShowRail: () => void
  saveState: SaveState
  saveNote: string
  onSave: () => void
  saveDisabled: boolean
}) {
  return (
    <div className="editor-topbar">
      {railToggleLabel && (
        <button type="button" className="adm-btn adm-btn--sm bep-rail-btn bep-rail-toggle" onClick={onShowRail}>
          <IconPanelLeft size={16} stroke={1.8} />
          {railToggleLabel}
        </button>
      )}
      <div className="editor-topbar__left">
        {headerLeft ?? (onBack ? (
          <button className="breadcrumb breadcrumb--link" onClick={onBack}>{title}</button>
        ) : (
          <span className="breadcrumb">{title}</span>
        ))}
      </div>
      <span className="editor-topbar__spacer" />
      {headerActions && <div className="editor-topbar__actions">{headerActions}</div>}
      <SaveStateChip state={saveState} note={saveNote} />
      <button className="adm-btn adm-btn--primary adm-btn--sm bep-save" onClick={onSave} disabled={saveDisabled}>
        Save
      </button>
    </div>
  )
}

export function BookEditPage({
  bookId, comments, onCommentsChange, onChanged, onHome, onBack, onChapterSaved, headerLeft, headerActions, sidebarTop, seriesPanel,
}: {
  bookId: string
  // The series' comments and where to save them. Optional: a host without them (the admin BookPanel) shows no comment list.
  comments?: BookComment[]
  onCommentsChange?: (next: BookComment[]) => void
  onChanged?: (patch: Partial<BookEditBook> & { id: string }) => void
  onHome?: () => void
  // Returns to wherever this page was opened from (e.g. the book's detail
  // page) -- separate from onHome, which always goes to the library root.
  onBack?: () => void
  // Fires after a successful chapter-body save (title/body/adult), in
  // addition to onChanged which only covers the metadata PATCH -- a parent
  // that needs to react to ANY save (e.g. BookPanel.tsx's notifyRefresh())
  // must hook both, since either can succeed independently.
  onChapterSaved?: (patch: { title: string; body: string; adult: boolean }) => void
  // Replaces the default breadcrumb-title in .editor-topbar when provided.
  // Lets a host (BookPanel.tsx) show its own richer title/author/badge
  // block in the SAME toolbar as Save, instead of stacking a second header
  // bar above this one (user request, 2026-08-27: the split-bar layout was
  // one bar too many for a "minimal" design).
  headerLeft?: React.ReactNode
  // Extra buttons rendered in .editor-topbar next to Save (e.g. BookPanel.
  // tsx's admin-only delete action) -- same merge, see headerLeft.
  headerActions?: React.ReactNode
  // Rendered in ChapterSidebar's top row, left of the collapse toggle --
  // see ChapterSidebar's own comment.
  sidebarTop?: React.ReactNode
  // The open file's series, shown in the sidebar above the chapter list -- see ChapterSidebar's own comment.
  seriesPanel?: React.ReactNode
}) {
  const { detail, setDetail, loading, loadError } = useBookEditData(bookId)
  const [saveState, setSaveState] = React.useState<SaveState>("saved")
  const [saveNote, setSaveNote] = React.useState("")          // why the last save failed ("" = no failure to show)
  const [editTick, setEditTick] = React.useState(0)           // +1 on every edit: restarts the autosave countdown
  const tickRef = React.useRef(0)
  tickRef.current = editTick
  const failedAtTick = React.useRef(-1)                       // a failed save is not retried until the next edit
  const markEdited = () => { setEditTick(t => t + 1); setSaveState(s => (s === "saving" ? s : "unsaved")) }
  const meta = useMetaFields(detail, onChanged, markEdited, setSaveNote)
  // Which optional fields the book already has -- decided once per book, so the header only shows what is filled in.
  const known = React.useMemo(() => ({
    date: !!detail?.date,
    views: detail?.view_count != null && Number(detail.view_count) !== 0,
    source: !!(detail?.source || detail?.source_url),
    fandom: !!detail?.fandom,
    pairing: !!detail?.pairing?.length,
    adult: !!detail?.adult,
  }), [detail?.id])   // eslint-disable-line react-hooks/exhaustive-deps
  // Wide screens keep the sidebar open beside the editor; on a phone it is a drawer over the editor and starts closed
  // (a 240px rail left the editor ~150px on a 390px screen).
  const isDesktop = useIsDesktop()
  const [railOpen, setRailOpen] = React.useState(isDesktop)
  // Crossing the 768px breakpoint (a rotated tablet, a resized window) swaps column and drawer, so the state follows;
  // within one mode the user's own open / hide choice stays.
  const wasDesktop = React.useRef(isDesktop)
  React.useEffect(() => {
    if (wasDesktop.current === isDesktop) return
    wasDesktop.current = isDesktop
    setRailOpen(isDesktop)
  }, [isDesktop])
  const [chapterIdx, setChapterIdx] = React.useState(0)
  const chapterRef = React.useRef<ChapterEditorPanelHandle>(null)
  // Tracks ONLY the currently-open chapter's own dirty state (title/body/
  // adult inside ChapterEditorPanel) -- separate from `saveState`, which
  // also covers metadata fields that switching chapters does NOT discard
  // (useMetaFields' reset effect is keyed on detail.id, not chapterIndex).
  // Guarding the chapter-switch click against the combined saveState would
  // wrongly block (or wrongly warn about) a switch when only metadata is
  // unsaved, which chapter-switching never actually loses.
  const [chapterDirty, setChapterDirty] = React.useState(false)

  React.useEffect(() => { setChapterIdx(0); setSaveState("saved"); setChapterDirty(false) }, [bookId])

  // See devlogs/TODO.md "BookEditPage has no unsaved-changes guard on
  // chapter switching" -- ChapterEditorPanel's own dirty state used to be
  // purely internal, silently discarded by its chapterIndex-keyed reset
  // effect the instant a different chapter was selected.
  function selectChapter(i: number) {
    if (i === idx) return
    if (chapterDirty && !window.confirm("You have unsaved chapter changes. Continue anyway?")) return
    setChapterDirty(false)
    setChapterIdx(i)
    if (!isDesktop) setRailOpen(false)       // the drawer covers the editor: picking a chapter is "go read it"
  }

  // Single save action for the whole page (see devlogs/TODO.md, "BookEditPage
  // currently has TWO independent save buttons") -- fires the metadata PATCH
  // and the chapter-body PATCH together, so neither half can be silently
  // left unsaved by only clicking one of two separate buttons.
  async function saveAll() {
    if (saveState === "saving") return
    const startTick = tickRef.current
    setSaveState("saving")
    setSaveNote("")
    const [metaOk, chapterOk] = await Promise.all([
      meta.save(),
      // the chapter is only written when it was edited: a metadata-only save (or autosave) must not rewrite the text
      chapterRef.current && chapterDirty ? chapterRef.current.save() : Promise.resolve(true),
    ])
    const ok = metaOk && chapterOk
    if (!ok) failedAtTick.current = startTick
    // An edit made WHILE saving is not covered by this save: stay "unsaved" so the autosave picks it up.
    setSaveState(ok && tickRef.current === startTick ? "saved" : "unsaved")
  }

  // Autosave: 1.5 s after the last edit, while there is something unsaved. A failed attempt is not retried in a loop
  // (the reason is on the chip); the next edit tries again.
  React.useEffect(() => {
    if (saveState !== "unsaved" || editTick === failedAtTick.current || !meta.title.trim()) return
    const timer = setTimeout(() => { void saveAll() }, AUTOSAVE_MS)
    return () => clearTimeout(timer)
  }, [saveState, editTick])        // eslint-disable-line react-hooks/exhaustive-deps

  // Navigating away (onHome/onBack) used to be impossible from this screen's
  // old homes (BookPanel never left its tab, BookDetailScreen's inline form
  // never navigated) -- now that both routes off this page, a click here
  // would otherwise silently discard an unsaved edit with no warning.
  // Chapter-switching's own guard (selectChapter, below) closes the same
  // class of gap for chapter-body edits specifically.
  function confirmLeave(action?: () => void) {
    if (!action) return
    if (saveState === "unsaved" && !window.confirm("You have unsaved changes. Leave anyway?")) return
    action()
  }

  if (loading) return <LoadingPrimitive />
  if (loadError || !detail) return <div className="bep-status bep-status--err">Load failed</div>

  const idx = Math.min(chapterIdx, Math.max(0, detail.chapters.length - 1))
  const chapter = detail.chapters[idx]

  return (
    <div className="page-frame">
      {railOpen && !isDesktop && <button type="button" className="toc-scrim" aria-label="Close sidebar" onClick={() => setRailOpen(false)} />}
      <ChapterSidebar
        bookTitle={detail.title}
        chapters={detail.chapters}
        chapterIdx={idx}
        onSelect={selectChapter}
        railOpen={railOpen}
        onToggleRail={() => setRailOpen(v => !v)}
        onHome={onHome ? () => confirmLeave(onHome) : undefined}
        sidebarTop={sidebarTop}
        seriesPanel={seriesPanel}
      />

      <div className="editor-col">
        <EditorTopbar
          title={detail.title}
          headerLeft={headerLeft}
          headerActions={headerActions}
          onBack={onBack ? () => confirmLeave(onBack) : undefined}
          railToggleLabel={railOpen ? null : (seriesPanel ? "Series" : "Chapters")}
          onShowRail={() => setRailOpen(true)}
          saveState={saveState}
          saveNote={saveNote}
          onSave={saveAll}
          saveDisabled={saveState === "saving" || !meta.title.trim()}
        />

        <div className="editor-scroll">
          <div className="editor-col-inner">
            <TitleField value={meta.title} onChange={meta.setTitle} />

            {/* Book metadata: one quiet, editable line right under the title (BookMetaLine). */}
            <BookMetaLine fields={meta} known={known} />

            {onCommentsChange && (
              <CommentList className="edit-comments" comments={comments ?? []} onChange={onCommentsChange} placeholder="Notes about this series…" />
            )}

            {/* key: a chapter switch remounts the editor, which replays its fade-in (BookPanel.css) */}
            <div className="editor-chapter" key={`${detail.id}:${idx}`}>
            <ChapterEditorPanel
              ref={chapterRef}
              hideSaveButton
              bookId={detail.id}
              chapterIndex={idx}
              chapterTitle={chapter.title}
              chapterBody={chapter.body}
              chapterAdult={chapter.adult ?? !!detail.adult}
              onDirty={() => { setChapterDirty(true); markEdited() }}
              onMessage={setSaveNote}
              onSaved={patch => {
                setChapterDirty(false)
                setDetail(current => current ? {
                  ...current,
                  chapters: current.chapters.map((c, i) => i === idx ? { ...c, title: patch.title, body: patch.body, adult: patch.adult } : c),
                } : current)
                onChapterSaved?.(patch)
              }}
            />
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
