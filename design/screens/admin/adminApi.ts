// Shared types, API helper, and notifyRefresh for the Admin screen.
import { throwIfPcOffline } from "../../data/pcOffline"

export function notifyRefresh() {
  try { new BroadcastChannel("bc_refresh").postMessage({ type: "refresh" }); } catch {}
}

export interface BookItem {
  id: string
  title: string
  subtitle?: string
  author: string
  adult?: boolean
  tags?: string[]
  chapterCount?: number
  fileName?: string
  // Series fields every /api/files/output row carries (see admin/seriesMembership.ts).
  seriesId?: string
  seriesTitle?: string
  seriesCount?: number
  seriesOrder?: number
}

/** The keys of BookItem, sent as `?fields=` so /api/files/output returns 12 keys per row instead of ~47 (5000 rows: 16 MB -> 2 MB). */
export const EDIT_LIST_FIELDS =
  "id,title,subtitle,author,adult,tags,chapterCount,fileName,seriesId,seriesTitle,seriesCount,seriesOrder"

export interface Chapter {
  title: string
  body: string
  adult?: boolean
}

export interface BookDetail {
  id: string
  title: string
  subtitle?: string
  author: string
  adult?: boolean
  tags?: string[]
  fandom?: string
  pairing?: string[]
  memo?: string
  view_count?: number
  date?: string
  source?: string
  chapters: Chapter[]
}

export type AdminOperation = {
  id: string
  titleEn: string
  descEn: string
  kind?: "run" | "manage"
  affectsLibrary?: boolean
  danger?: boolean
  supportsPreview?: boolean
  argField?: { label: string }
  argType?: 'book_id' | 'text'
  extra?: Record<string, unknown>
}

export type OperationPlanItem = {
  itemId: string
  targetId?: string
  title: string
  summary?: string
  before?: Record<string, unknown>
  after?: Record<string, unknown>
  actions?: string[]
  warnings?: string[]
  status?: string
}

export type OperationPlan = {
  planId: string
  opId: string
  title: string
  summary: string
  risk?: "low" | "medium" | "high" | string
  items: OperationPlanItem[]
  warnings?: string[]
}

export async function apiFetch(url: string, opts?: RequestInit) {
  const res = await fetch(url, opts)
  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: `HTTP ${res.status}` }))
    throwIfPcOffline(res.status, err)
    throw new Error(err.error || err.message || `HTTP ${res.status}`)
  }
  return res.json()
}

export type JobResult = {
  job_id: string
  status: "pending" | "done" | "error" | "cancelled" | "timeout"
  label?: string
  result?: unknown
  message?: string
}

// Polls GET /api/jobs/<job_id>/result (api/jobs.py::get_job_result, a
// per-job_id terminal-state store) until the job leaves "pending", instead
// of scraping the shared /api/log ring buffer for a hardcoded label string
// -- see DEVLOG [Admin work-log removal]. Used for lightweight completion
// toasts; callers that don't care about the outcome can ignore job_id and
// skip calling this entirely.
export async function pollJobResult(
  jobId: string,
  opts: { intervalMs?: number; timeoutMs?: number } = {},
): Promise<JobResult> {
  const { intervalMs = 800, timeoutMs = 20 * 60 * 1000 } = opts
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    try {
      const r = await apiFetch(`/api/jobs/${jobId}/result`)
      if (r.status !== "pending") return r
    } catch {
      // transient network hiccup -- keep polling until the deadline
    }
    await new Promise(resolve => setTimeout(resolve, intervalMs))
  }
  return { job_id: jobId, status: "timeout" }
}

// A job's "done" result can be an arbitrary string -- e.g. a manage.py
// subprocess op's full multi-line stdout -- so this collapses it to one
// short line for a toast, the same way api/jobs.py:_format_log_event()
// does for the old [done] log line (300 chars there; shorter here since a
// toast has far less room).
export function summarizeJobResult(result: unknown): string {
  if (typeof result !== "string" || !result.trim()) return ""
  const summary = result.replace(/\s+/g, " ").trim()
  return summary.length > 200 ? `${summary.slice(0, 197)}...` : summary
}
