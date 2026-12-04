import React from "react"
import { apiFetch } from "../adminApi"
import { parseTagsInput } from "../../../utils"

export interface SplitCandidate {
  id: string
  default_line_idx: number
  context_lines: Array<{ line_idx: number; text: string }>
}

export interface SplitLine {
  line_idx: number
  text: string
}

export interface ChapterPreview {
  chapter_count: number
  chapters: Array<{ index: number; title: string; chars: number; preview?: string }>
  work_candidates?: Array<{ title: string; chapterCount: number; chapters: string[] }>
  possible_individual_works?: boolean
  warnings?: string[]
  split_candidates?: SplitCandidate[]
  split_lines?: SplitLine[]
}

export interface StagedFile {
  stage_id: string
  filename: string
  char_count: number
  line_count: number
  encoding: string
  encoding_warning: boolean
  detected: { title: string; author: string; series_name: string; adult: boolean; tags: string[]; date?: string; view_count?: number | null }
  series_match: { id: string; title: string; author: string } | null
  chapter_preview?: ChapterPreview
  title: string
  author: string
  series_name: string
  adult: boolean
  tags: string
  date: string          // post date found in the file header (YYYY.MM.DD), editable; "" = unknown
  view_count: string    // view count found in the file header, editable; "" = unknown
  status: "uploading" | "staged" | "confirming" | "done" | "error" | "skipped"
  result_id?: string
  split_results?: Array<{ file_id: string; title: string; status: string }>
  error?: string
}

type SplitPointState = { enabled: boolean; selectedLineIdx: number }
export type SplitWorkDraft = { title: string; subtitle: string; author: string }

function SplitEditor({
  candidates,
  lines,
  splitPoints,
  onChange,
  onConfirm,
  onCancel,
  busy,
  stageId,
  defaultAuthor,
}: {
  candidates: SplitCandidate[]
  lines: SplitLine[]
  splitPoints: Record<string, SplitPointState>
  onChange: (id: string, update: Partial<SplitPointState>) => void
  onConfirm: (works: SplitWorkDraft[]) => void
  onCancel: () => void
  busy: boolean
  stageId: string
  defaultAuthor: string
}) {
  const listRef = React.useRef<HTMLDivElement>(null)
  const [reviewWorks, setReviewWorks] = React.useState<SplitWorkDraft[] | null>(null)
  const [reviewLoading, setReviewLoading] = React.useState(false)
  const [reviewError, setReviewError] = React.useState("")
  const enabledPoints = Object.entries(splitPoints)
    .filter(([, state]) => state.enabled !== false)
    .map(([id, state]) => ({ id, lineIdx: state.selectedLineIdx }))
    .sort((a, b) => a.lineIdx - b.lineIdx)
  const splitLineSet = new Set(enabledPoints.map(point => point.lineIdx))
  const enabledCount = enabledPoints.length
  const workCount = enabledCount + 1

  function linePreview(lineIdx: number) {
    const text = lines.find(line => line.line_idx === lineIdx)?.text?.trim()
    return text || ""
  }

  function jumpToLine(lineIdx: number) {
    const root = listRef.current
    const row = root?.querySelector<HTMLElement>(`[data-line-idx="${lineIdx}"]`)
    row?.scrollIntoView({ block: "center", behavior: "smooth" })
  }

  function toggleLine(lineIdx: number) {
    if (busy || lineIdx <= 0) return
    const existing = enabledPoints.find(point => point.lineIdx === lineIdx)
    if (existing) {
      onChange(existing.id, { enabled: false })
      return
    }
    onChange(`manual_${lineIdx}`, { enabled: true, selectedLineIdx: lineIdx })
  }

  async function openFinalReview() {
    setReviewLoading(true)
    setReviewError("")
    try {
      const data = await apiFetch("/api/import/split-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          stage_id: stageId,
          author: defaultAuthor,
          split_line_indices: enabledPoints.map(point => point.lineIdx),
        }),
      })
      setReviewWorks((data.works || []).map((work: any) => ({
        title: String(work.title || ""),
        subtitle: String(work.subtitle || ""),
        author: String(work.author || defaultAuthor || ""),
      })))
    } catch (error: any) {
      setReviewError(error?.message || String(error))
    } finally {
      setReviewLoading(false)
    }
  }

  function patchReviewWork(index: number, patch: Partial<SplitWorkDraft>) {
    setReviewWorks(current => current?.map((work, i) => i === index ? { ...work, ...patch } : work) || null)
  }

  if (reviewWorks) {
    return (
      <div className="adm-split-editor adm-split-review">
        <div className="adm-split-editor__summary">
          <span>Final review of split works</span>
          <span className="adm-split-editor__count">{reviewWorks.length} works</span>
        </div>
        <p className="p p--soft p--sm adm-split-review__hint">You can edit each work's key fields before uploading.</p>
        <div className="adm-split-review__list">
          {reviewWorks.map((work, index) => (
            <section className="adm-card adm-split-review__work" key={index}>
              <div className="adm-split-review__work-head">Work {index + 1}</div>
              <label>
                <span>Title</span>
                <input value={work.title} onChange={event => patchReviewWork(index, { title: event.target.value })} disabled={busy} />
              </label>
              <label>
                <span>Subtitle</span>
                <input value={work.subtitle} onChange={event => patchReviewWork(index, { subtitle: event.target.value })} placeholder="Optional" disabled={busy} />
              </label>
              <label>
                <span>Author name</span>
                <input value={work.author} onChange={event => patchReviewWork(index, { author: event.target.value })} disabled={busy} />
              </label>
            </section>
          ))}
        </div>
        <div className="adm-split-editor__actions">
          <button className="adm-btn adm-btn--primary" onClick={() => onConfirm(reviewWorks)} disabled={busy || reviewWorks.some(work => !work.title.trim())}>
            {busy ? "Working…" : `Upload ${reviewWorks.length} works`}
          </button>
          <button className="adm-btn adm-btn--secondary" onClick={() => setReviewWorks(null)} disabled={busy}>Back to split points</button>
          <button className="adm-btn adm-btn--ghost" onClick={onCancel} disabled={busy}>Cancel</button>
        </div>
      </div>
    )
  }

  return (
    <div className="adm-split-editor">
      <div className="adm-split-editor__summary">
        <span>Edit split points</span>
        <span className="adm-split-editor__count">→ {workCount} works</span>
      </div>

      {enabledPoints.length > 0 && (
        <div className="adm-split-jumps">
          {enabledPoints.map((point, index) => (
            <button
              key={point.id}
              type="button"
              className="adm-split-jump"
              onClick={() => jumpToLine(point.lineIdx)}
              title={`Line ${point.lineIdx + 1}: ${linePreview(point.lineIdx)}`}
            >
              <span>{index + 1}</span>
              <b>{point.lineIdx + 1}</b>
            </button>
          ))}
        </div>
      )}

      {lines.length === 0 && candidates.length === 0 && (
        <div className="p p--faint p--sm adm-split-editor__empty">
          No split points detected.<br />
          They are detected when the file has 2 blank lines plus a title, a divider (─────, =====), a number (e.g. 1화), or a metadata pattern (views:).
        </div>
      )}

      {lines.length > 0 && (
        <div className="adm-split-full-lines" ref={listRef}>
          {lines.map(({ line_idx, text }) => {
            const isSplit = splitLineSet.has(line_idx)
            return (
              <button
                key={line_idx}
                data-line-idx={line_idx}
                type="button"
                className={`adm-split-full-line${isSplit ? " adm-split-full-line--split" : ""}`}
                onClick={() => toggleLine(line_idx)}
                disabled={busy || line_idx === 0}
                title={line_idx === 0 ? "The first line cannot be a split point" : "Click to add/remove a split point"}
              >
                <span className="adm-split-context-line__marker">{isSplit ? "Cut" : ""}</span>
                <span className="adm-split-context-line__num">{line_idx + 1}</span>
                <span className="adm-split-context-line__text">
                  {text}
                </span>
              </button>
            )
          })}
        </div>
      )}

      {lines.length === 0 && candidates.map((candidate, index) => {
        const state = splitPoints[candidate.id] ?? { enabled: true, selectedLineIdx: candidate.default_line_idx }
        const enabled = state.enabled !== false
        const selectedIdx = state.selectedLineIdx
        return (
          <div key={candidate.id} className={`adm-split-candidate${enabled ? "" : " adm-split-candidate--off"}`}>
            <div className="adm-split-candidate__header">
              <button
                className={`adm-split-toggle${enabled ? " adm-split-toggle--on" : ""}`}
                onClick={() => onChange(candidate.id, { enabled: !enabled })}
                disabled={busy}
                title={enabled ? "Disable split point" : "Enable split point"}
              >
                {enabled ? "Split" : "Off"}
              </button>
              <span className="adm-split-candidate__label">Split point {index + 1}</span>
              {enabled && <span className="p p--faint adm-split-candidate__hint">Click a line to adjust the split position</span>}
            </div>
            {enabled && (
              <div className="adm-split-context">
                {candidate.context_lines.map(({ line_idx, text }) => {
                  const isSplit = line_idx === selectedIdx
                  const isBefore = line_idx < selectedIdx
                  return (
                    <div
                      key={line_idx}
                      className={`adm-split-context-line${isSplit ? " adm-split-context-line--split" : isBefore ? " adm-split-context-line--before" : " adm-split-context-line--after"}`}
                      onClick={() => onChange(candidate.id, { selectedLineIdx: line_idx })}
                      title="Click to move the split point"
                    >
                      {isSplit && <span className="adm-split-context-line__marker">Cut</span>}
                      <span className="adm-split-context-line__num">{line_idx + 1}</span>
                      <span className="adm-split-context-line__text">
                        {text}
                      </span>
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        )
      })}

      <div className="adm-split-editor__actions">
        <button className="adm-btn adm-btn--primary" onClick={openFinalReview} disabled={busy || reviewLoading || enabledCount === 0}>
          {reviewLoading ? "Preparing review…" : `Next: review details (${workCount})`}
        </button>
        <button className="adm-btn adm-btn--ghost" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
      </div>
      {reviewError && <div className="adm-msg adm-msg--err">{reviewError}</div>}
    </div>
  )
}

// One box for everything that brings text in: the file drop zone sits on top, the `children` (the link field and its button)
// under it, and the same box accepts dropped .txt files, so "paste a link" and "drop a file" are one place, not two stacked
// widgets. The drop zone (not the link field) opens the file picker, so a click on the field is never stolen.
const isFileDrag = (e: React.DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes("Files")

export function StagedImportPanel({ children }: { lang?: string; children?: React.ReactNode }) {
  const [files, setFiles]         = React.useState<StagedFile[]>([])
  const [dragging, setDragging]   = React.useState(false)
  // dragenter / dragleave also fire for every child the pointer crosses: count them so the highlight does not flicker
  const dragDepth = React.useRef(0)
  const [uploading, setUploading] = React.useState(false)
  const inputRef = React.useRef<HTMLInputElement>(null)

  async function uploadFiles(fileList: FileList | File[]) {
    const arr = Array.from(fileList)
    if (!arr.length) return
    setUploading(true)

    const placeholders: StagedFile[] = arr.map(f => ({
      stage_id: `tmp_${f.name}_${Date.now()}`,
      filename: f.name,
      char_count: 0, line_count: 0, encoding: "", encoding_warning: false,
      detected: { title: "", author: "", series_name: "", adult: false, tags: [] },
      series_match: null,
      title: "", author: "", series_name: "", adult: false, tags: "", date: "", view_count: "",
      status: "uploading" as const,
    }))
    setFiles(prev => [...prev, ...placeholders])

    await Promise.allSettled(
      arr.map(async (f, i) => {
        const tmpId = placeholders[i].stage_id
        try {
          const fd = new FormData()
          fd.append("file", f)
          const d = await fetch("/api/import/stage", { method: "POST", body: fd }).then(r => r.json())
          if (d.error) throw new Error(d.error)
          const staged: StagedFile = {
            ...d,
            title: d.detected.title, author: d.detected.author,
            series_name: d.detected.series_name, adult: d.detected.adult,
            tags: (d.detected.tags || []).join(", "),
            date: d.detected.date || "",
            view_count: d.detected.view_count ? String(d.detected.view_count) : "",
            status: "staged" as const,
          }
          setFiles(prev => prev.map(x => x.stage_id === tmpId ? staged : x))
        } catch (err: any) {
          setFiles(prev => prev.map(x =>
            x.stage_id === tmpId ? { ...x, status: "error" as const, error: err.message || "Upload failed" } : x
          ))
        }
      })
    )
    setUploading(false)
  }

  function patchFile(stage_id: string, updates: Partial<StagedFile>) {
    setFiles(prev => prev.map(f => f.stage_id === stage_id ? { ...f, ...updates } : f))
  }

  async function confirmFile(stage_id: string) {
    const f = files.find(x => x.stage_id === stage_id)
    if (!f) return
    patchFile(stage_id, { status: "confirming" })
    try {
      const d = await apiFetch("/api/import/confirm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          stage_id,
          title: f.title.trim(), author: f.author.trim(),
          series_name: f.series_name.trim(), adult: f.adult,
          tags: parseTagsInput(f.tags),
          date: f.date.trim(), view_count: f.view_count.trim(),
        }),
      })
      patchFile(stage_id, { status: d.status === "already_exists" ? "skipped" : "done", result_id: d.file_id })
    } catch (e: any) {
      patchFile(stage_id, { status: "error", error: e.message })
    }
  }

  async function splitFileWithPoints(stage_id: string, lineIndices: number[], works: SplitWorkDraft[]) {
    const f = files.find(x => x.stage_id === stage_id)
    if (!f) return
    patchFile(stage_id, { status: "confirming" })
    try {
      const d = await apiFetch("/api/import/split", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          stage_id,
          author: f.author.trim(),
          adult: f.adult,
          tags: parseTagsInput(f.tags),
          split_line_indices: lineIndices,
          works,
        }),
      })
      patchFile(stage_id, { status: "done", split_results: d.results })
    } catch (e: any) {
      patchFile(stage_id, { status: "error", error: e.message })
    }
  }

  async function cancelFile(stage_id: string) {
    patchFile(stage_id, { status: "confirming" })
    try {
      await apiFetch("/api/import/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ stage_id }),
      })
    } catch {}
    setFiles(prev => prev.filter(f => f.stage_id !== stage_id))
  }

  async function confirmAll() {
    const pending = files.filter(f => f.status === "staged")
    if (!pending.length) return
    pending.forEach(f => patchFile(f.stage_id, { status: "confirming" }))
    try {
      const d = await apiFetch("/api/import/confirm-batch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(pending.map(f => ({
          stage_id: f.stage_id,
          title: f.title.trim(), author: f.author.trim(),
          series_name: f.series_name.trim(), adult: f.adult,
          tags: parseTagsInput(f.tags),
          date: f.date.trim(), view_count: f.view_count.trim(),
        }))),
      })
      for (const r of (d.results || [])) {
        if (r.error) patchFile(r.stage_id, { status: "error", error: r.error })
        else patchFile(r.stage_id, { status: r.status === "already_exists" ? "skipped" : "done", result_id: r.file_id })
      }
    } catch (e: any) {
      pending.forEach(f => patchFile(f.stage_id, { status: "error", error: e.message }))
    }
  }

  const pendingCount = files.filter(f => f.status === "staged").length
  const doneCount    = files.filter(f => f.status === "done" || f.status === "skipped" || f.status === "error").length

  return (
    <>
      <div
        className={`adm-import-box${dragging ? " is-over" : ""}${uploading ? " is-uploading" : ""}`}
        onDragEnter={e => { if (!isFileDrag(e)) return; dragDepth.current += 1; setDragging(true) }}
        onDragOver={e => { if (isFileDrag(e)) e.preventDefault() }}
        onDragLeave={() => { dragDepth.current = Math.max(0, dragDepth.current - 1); if (dragDepth.current === 0) setDragging(false) }}
        onDrop={e => {
          e.preventDefault(); dragDepth.current = 0; setDragging(false)
          if (e.dataTransfer.files.length) uploadFiles(e.dataTransfer.files)
        }}
      >
        <input ref={inputRef} className="hidden-file-input" type="file" multiple accept=".txt,.md,.text"
          onChange={e => e.target.files && uploadFiles(e.target.files)} />
        {/* The whole zone opens the file picker (the link field below stays untouched). A mouse sees a roomy drop target; a
            touch screen cannot drag files, so CrawlTab.css shrinks it to one "Add .txt files" row. */}
        <button type="button" className="adm-dropzone" onClick={() => inputRef.current?.click()} disabled={uploading}>
          <svg className="adm-dropzone__icon" width="22" height="22" viewBox="0 0 24 24" fill="none"
            stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" />
            <polyline points="16 6 12 2 8 6" />
            <line x1="12" y1="2" x2="12" y2="15" />
          </svg>
          {uploading || dragging ? (
            <span className="adm-dropzone__title">{uploading ? "Uploading…" : "Release to add the files"}</span>
          ) : (
            <>
              <span className="adm-dropzone__title adm-dropzone__title--fine">Drop .txt files here</span>
              <span className="adm-dropzone__title adm-dropzone__title--coarse">Add .txt files</span>
              <span className="adm-dropzone__hint">or click to browse</span>
            </>
          )}
        </button>
        {children}
      </div>

      {files.length > 0 && (
        <div className="adm-staged-list">
          {files.map(f => (
            <StagedCard key={f.stage_id} file={f} onConfirm={confirmFile} onCancel={cancelFile} onChange={patchFile} onSplitWithPoints={splitFileWithPoints} />
          ))}
          <div className="adm-staged-footer">
            {doneCount > 0 && (
              <button className="adm-btn adm-btn--ghost"
                onClick={() => setFiles(prev => prev.filter(f => f.status !== "done" && f.status !== "skipped" && f.status !== "error"))}>
                Clear finished ({doneCount})
              </button>
            )}
            {pendingCount > 1 && (
              <button className="adm-btn adm-btn--primary" onClick={confirmAll}>Apply all ({pendingCount})</button>
            )}
          </div>
        </div>
      )}
    </>
  )
}

// Split-editor toggle + point-selection state for StagedCard. Extracted so
// the named handleSplitConfirm function declaration (which counts toward
// its caller's complexity score the same way a nested `function` always
// does in this codebase -- see the BookDetailScreen refactor's own finding)
// and the useEffect's for-loop don't add to StagedCard's own score (2026-09-15
// design/ TS complexity-debt sweep, devlogs/TODO.md "4/N done" tracker).
function useSplitPointsState(
  splitCandidates: SplitCandidate[],
  onSplitWithPoints: ((id: string, lineIndices: number[], works: SplitWorkDraft[]) => void) | undefined,
  stageId: string,
) {
  const [showSplitEditor, setShowSplitEditor] = React.useState(false)
  const [splitPoints, setSplitPoints] = React.useState<Record<string, SplitPointState>>({})

  React.useEffect(() => {
    const init: Record<string, SplitPointState> = {}
    for (const candidate of splitCandidates) {
      init[candidate.id] = { enabled: true, selectedLineIdx: candidate.default_line_idx }
    }
    setSplitPoints(init)
  }, [splitCandidates.length])

  const handleSplitChange = React.useCallback((id: string, update: Partial<SplitPointState>) => {
    setSplitPoints(prev => {
      const base = prev[id] ?? { enabled: true, selectedLineIdx: 0 }
      return { ...prev, [id]: { ...base, ...update } }
    })
  }, [])

  function handleSplitConfirm(works: SplitWorkDraft[]) {
    const lineIndices = Object.values(splitPoints)
      .filter(state => state.enabled !== false)
      .map(state => state.selectedLineIdx)
      .filter(lineIdx => lineIdx > 0)
      .sort((a, b) => a - b)
    onSplitWithPoints?.(stageId, lineIndices, works)
  }

  return { showSplitEditor, setShowSplitEditor, splitPoints, handleSplitChange, handleSplitConfirm }
}

// StagedCard's header row + the mutually-exclusive status/warning banners
// beneath it. Extracted verbatim, no JSX/behavior change.
function StagedCardHeader({ file, busy, done, onCancel }: {
  file: StagedFile
  busy: boolean
  done: boolean
  onCancel: (id: string) => void
}) {
  return (
    <>
      <div className="adm-staged-card__header">
        <span className="adm-staged-card__filename" title={file.filename}>{file.filename}</span>
        <span className="adm-staged-card__stats">
          {(file.char_count / 1000).toFixed(1)}k · {file.encoding}
        </span>
        {!done && (
          <button className="adm-staged-card__close" onClick={() => onCancel(file.stage_id)} disabled={busy}>×</button>
        )}
      </div>

      {file.encoding_warning && (
        <div className="adm-import-warning adm-import-warning--enc">
          Encoding warning: some characters may be garbled.
        </div>
      )}
      {file.series_match && file.status === "staged" && (
        <div className="adm-import-warning adm-import-warning--series">
          A similar series already exists: <strong>{file.series_match.title}</strong> ({file.series_match.author})
        </div>
      )}

      {file.status === "done" && !file.split_results && (
        <div className="adm-staged-card__result adm-staged-card__result--ok">Upload complete · {file.result_id}</div>
      )}
      {file.status === "done" && file.split_results && (
        <div className="adm-staged-card__result adm-staged-card__result--ok">
          {file.split_results.length} splits done
          <ul className="adm-split-result-list">
            {file.split_results.map(result => (
              <li key={result.file_id} className="adm-split-result-item">
                <span className="adm-split-result-title">{result.title}</span>
                <span className="adm-split-result-status">{result.status === "already_exists" ? "Already exists" : "Done"}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {file.status === "skipped" && (
        <div className="adm-staged-card__result adm-staged-card__result--skip">File already exists</div>
      )}
      {file.status === "error" && (
        <div className="adm-staged-card__result adm-staged-card__result--err">{file.error}</div>
      )}
    </>
  )
}

// StagedCard's "apply preview" panel (chapter list + work candidates +
// warnings). Extracted verbatim, no JSX/behavior change.
function StagedCardPreview({ preview, shownChapters, hiddenChapterCount, workCandidates }: {
  preview: ChapterPreview
  shownChapters: ChapterPreview["chapters"]
  hiddenChapterCount: number
  workCandidates: NonNullable<ChapterPreview["work_candidates"]>
}) {
  return (
    <div className="adm-import-preview">
      <div className="adm-import-preview__head">
        <span>Apply preview</span>
        <span className="adm-import-preview__count">{preview.chapter_count} chapters</span>
        {preview.possible_individual_works && (
          <span className="adm-import-preview__flag">Separate-work candidate</span>
        )}
      </div>

      {preview.warnings?.map(warning => (
        <div key={warning} className="p p--soft p--sm adm-import-preview__warning">{warning}</div>
      ))}

      {workCandidates.length > 1 && (
        <div className="adm-import-preview__works">
          {workCandidates.map(work => (
            <div key={`${work.title}-${work.chapterCount}`} className="adm-import-preview__work">
              <span className="adm-import-preview__work-title" title={work.title}>{work.title}</span>
              <span className="adm-import-preview__work-count">{work.chapterCount}</span>
            </div>
          ))}
        </div>
      )}

      <ol className="adm-import-preview__chapters">
        {shownChapters.map(chapter => (
          <li key={chapter.index} className="adm-import-preview__chapter">
            <span className="adm-import-preview__chapter-index">{chapter.index}</span>
            <span className="adm-import-preview__chapter-title" title={chapter.title}>{chapter.title}</span>
            <span className="adm-import-preview__chapter-size">{(chapter.chars / 1000).toFixed(1)}k</span>
          </li>
        ))}
      </ol>
      {hiddenChapterCount > 0 && (
        <div className="p p--faint adm-import-preview__more">+{hiddenChapterCount} more</div>
      )}
    </div>
  )
}

// StagedCard's edit-fields form + Apply/Split/Cancel actions. Extracted
// verbatim, no JSX/behavior change.
function StagedCardForm({ file, busy, onChange, onConfirm, onCancel, onSplitWithPoints, onShowSplitEditor }: {
  file: StagedFile
  busy: boolean
  onChange: (id: string, updates: Partial<StagedFile>) => void
  onConfirm: (id: string) => void
  onCancel: (id: string) => void
  onSplitWithPoints?: (id: string, lineIndices: number[], works: SplitWorkDraft[]) => void
  onShowSplitEditor: () => void
}) {
  return (
    <>
      <div className="adm-staged-row">
        <label>Title</label>
        <input className="adm-staged-input" value={file.title}
          onChange={e => onChange(file.stage_id, { title: e.target.value })}
          placeholder="Title (required)" disabled={busy} />
      </div>
      <div className="adm-staged-row">
        <label>Author</label>
        <input className="adm-staged-input" value={file.author}
          onChange={e => onChange(file.stage_id, { author: e.target.value })}
          placeholder="Author name" disabled={busy} />
      </div>
      <details className="adm-staged-more" open={!!(file.series_name || file.tags || file.date || file.view_count)}>
        <summary className="p p--faint p--sm">More: series, tags, date, views</summary>
        <div className="adm-staged-row">
          <label>Series name</label>
          <input className="adm-staged-input" value={file.series_name}
            onChange={e => onChange(file.stage_id, { series_name: e.target.value })}
            placeholder="Series name (groups entries of the same work)" disabled={busy} />
        </div>
        <div className="adm-staged-row">
          <label>Tags</label>
          <input className="adm-staged-input" value={file.tags}
            onChange={e => onChange(file.stage_id, { tags: e.target.value })}
            placeholder="Comma-separated: romance, fantasy" disabled={busy} />
        </div>
        <div className="adm-staged-row">
          <label>Post date</label>
          <input className="adm-staged-input" value={file.date}
            onChange={e => onChange(file.stage_id, { date: e.target.value })}
            placeholder="YYYY.MM.DD (when the post was written; leave empty if unknown)" disabled={busy} />
        </div>
        <div className="adm-staged-row">
          <label>Views</label>
          <input className="adm-staged-input" inputMode="numeric" value={file.view_count}
            onChange={e => onChange(file.stage_id, { view_count: e.target.value })}
            placeholder="View count (leave empty if unknown)" disabled={busy} />
        </div>
      </details>
      <div className="adm-staged-row adm-staged-row--check">
        <label>
          <input type="checkbox" checked={file.adult}
            onChange={e => onChange(file.stage_id, { adult: e.target.checked })} disabled={busy} />
          Adult content
        </label>
      </div>
      <div className="adm-staged-card__actions">
        <button className="adm-btn adm-btn--primary"
          onClick={() => onConfirm(file.stage_id)} disabled={busy || !file.title.trim()}>
          {busy ? "Working…" : "Apply"}
        </button>
        {onSplitWithPoints && (
          <button className="adm-btn adm-btn--secondary"
            onClick={onShowSplitEditor} disabled={busy}>
            Split upload
          </button>
        )}
        <button className="adm-btn adm-btn--ghost"
          onClick={() => onCancel(file.stage_id)} disabled={busy}>Cancel</button>
      </div>
    </>
  )
}

// Pure derived values StagedCard's status/preview logic need -- pulled out
// for the same reason useFeedCardBadges was (LibraryCards.tsx, same sweep):
// every `??`/`?.`/`||` inside counts toward whichever function's body it
// lives in, and moving them into an externally-called function removes
// them from the caller's own complexity score.
function useStagedCardDerived(file: StagedFile) {
  const busy = file.status === "confirming" || file.status === "uploading"
  const done = file.status === "done" || file.status === "skipped"
  const preview = file.chapter_preview
  const shownChapters = preview?.chapters.slice(0, 12) ?? []
  const hiddenChapterCount = Math.max(0, (preview?.chapter_count ?? 0) - shownChapters.length)
  const workCandidates = preview?.work_candidates?.slice(0, 6) ?? []
  const splitCandidates = preview?.split_candidates ?? []
  const splitLines = preview?.split_lines ?? []
  return { busy, done, preview, shownChapters, hiddenChapterCount, workCandidates, splitCandidates, splitLines }
}

export function StagedCard({
  file, onConfirm, onCancel, onChange, onSplitWithPoints,
}: {
  file: StagedFile
  onConfirm: (id: string) => void
  onCancel: (id: string) => void
  onChange: (id: string, updates: Partial<StagedFile>) => void
  onSplitWithPoints?: (id: string, lineIndices: number[], works: SplitWorkDraft[]) => void
}) {
  const { busy, done, preview, shownChapters, hiddenChapterCount, workCandidates, splitCandidates, splitLines } =
    useStagedCardDerived(file)

  const { showSplitEditor, setShowSplitEditor, splitPoints, handleSplitChange, handleSplitConfirm } =
    useSplitPointsState(splitCandidates, onSplitWithPoints, file.stage_id)

  if (file.status === "uploading") {
    return (
      <div className="adm-upload-row">
        <svg className="adm-upload-row__icon" width="20" height="20" viewBox="0 0 24 24" fill="none"
          stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
          <polyline points="14 2 14 8 20 8" />
        </svg>
        <div className="adm-upload-row__body">
          <span className="adm-upload-row__name" title={file.filename}>{file.filename}</span>
          <div className="adm-upload-row__track">
            <div className="adm-upload-row__bar" />
          </div>
        </div>
        <span className="adm-upload-row__status">Analyzing…</span>
      </div>
    )
  }

  return (
    <div className={`adm-staged-card${done ? " is-done" : ""}${file.status === "error" ? " is-error" : ""}`}>
      <StagedCardHeader file={file} busy={busy} done={done} onCancel={onCancel} />

      {(file.status === "staged" || file.status === "confirming" || file.status === "error") && (
        <div className="adm-staged-card__body">
          {preview && !showSplitEditor && (
            <StagedCardPreview
              preview={preview}
              shownChapters={shownChapters}
              hiddenChapterCount={hiddenChapterCount}
              workCandidates={workCandidates}
            />
          )}

          {showSplitEditor && (
            <SplitEditor
              candidates={splitCandidates}
              lines={splitLines}
              splitPoints={splitPoints}
              onChange={handleSplitChange}
              onConfirm={handleSplitConfirm}
              onCancel={() => setShowSplitEditor(false)}
              busy={busy}
              stageId={file.stage_id}
              defaultAuthor={file.author}
            />
          )}

          {!showSplitEditor && (
            <StagedCardForm
              file={file}
              busy={busy}
              onChange={onChange}
              onConfirm={onConfirm}
              onCancel={onCancel}
              onSplitWithPoints={onSplitWithPoints}
              onShowSplitEditor={() => setShowSplitEditor(true)}
            />
          )}
        </div>
      )}
    </div>
  )
}
