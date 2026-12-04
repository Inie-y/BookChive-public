import { fetchJson } from "../api"
import { queuedToastFor } from "./toastText"

// A write from the web can be QUEUED instead of applied: with the PC-only
// workflow the Worker stores merge / delete / re-extract / chapter edits and the
// PC's sync-watch applies them later. The Worker answers 202 {ok:true,
// queued:true}. Callers must not treat that as "done", and the user must be told.

export const OP_QUEUED_EVENT = "bookchive:op-queued"
export const OP_QUEUED_MESSAGE = "Queued"   // the waiting-for-the-PC detail lives in Settings > Queued operations

export function isQueuedResponse(res: { status?: number } | null | undefined): boolean {
  return res?.status === 202
}

// Broadcast so any screen's fetch helper can announce without knowing the toast
// owner; app.tsx shows it (hooks/useOpQueuedToast.ts).
// `path` = the API path that was queued; the toast then names the action ("Creating…", "Merging…") instead of a generic notice.
export function announceQueued(path = ""): void {
  window.dispatchEvent(new CustomEvent(OP_QUEUED_EVENT, { detail: path ? queuedToastFor(path) : OP_QUEUED_MESSAGE }))
}

// ── The queue itself (Worker GET /api/ops, listed in Settings) ──────────────
// Row shape of D1 `pending_ops` as server/cloudflare/src/worker.js listOps()
// returns it. Timestamps are Unix SECONDS.
export interface QueuedOp {
  id: string
  method: string
  path: string
  status: string          // pending | running | done | failed
  result: string          // the PC's "<http status> <body>" report, empty until it ran
  body?: string           // the request body (a queued link, or ids and titles); empty when large
  created_at: number
  updated_at: number
  attempts: number
}

export const isWaitingOp = (op: Pick<QueuedOp, "status">): boolean =>
  op.status === "pending" || op.status === "running"

export async function fetchQueuedOps(limit = 50): Promise<QueuedOp[]> {
  const data = await fetchJson(`/api/ops?limit=${limit}`)
  return Array.isArray(data?.items) ? data.items : []
}

// The refresh icon of Settings > Queued operations also clears the finished rows it is showing, "Done" AND "Failed": a failed op
// is never retried, so its row is only a record and used to stay until the Worker expired it (2026-11-14: two 409 rows stayed
// for good). `ids` = exactly the rows on screen, so a failure that arrived after the list was drawn is not deleted unseen;
// waiting / running rows always stay. Throws when the Worker refuses or does not know the route.
export async function clearDoneOps(ids?: string[]): Promise<number> {
  const res = await fetch("/api/ops/clear-done", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(ids ? { ids } : {}),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data?.error || res.statusText || `HTTP ${res.status}`)
  return Number(data?.deleted || 0)
}

// Removes operations the PC has not started. The count can be smaller than asked: one that just started runs on.
export async function cancelQueuedOps(ids: string[]): Promise<number> {
  const res = await fetch("/api/ops/cancel", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids }),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data?.error || res.statusText || `HTTP ${res.status}`)
  return Number(data?.deleted || 0)
}

// Label rules for every write the Worker may queue (mirror of QUEUEABLE_OPS in
// worker.js / core/ops_whitelist.py). The test walks tests/fixtures/queueable_ops.json
// so an allowed write without a label here fails instead of showing as a raw path.
const OP_LABELS: Array<[string, RegExp, (m: RegExpMatchArray) => string, number]> = [
  ["POST", /^\/api\/books\/([^/]+)\/trash$/, () => "Move to trash", 1],
  ["POST", /^\/api\/books\/([^/]+)\/chapters\/(\d+)\/trash$/, m => `Move chapter ${m[2]} to trash`, 1],
  ["POST", /^\/api\/books\/([^/]+)\/chapters\/(\d+)\/delete$/, m => `Delete chapter ${m[2]}`, 1],
  ["POST", /^\/api\/books\/([^/]+)\/tweets\/(\d+)\/delete$/, m => `Delete tweet ${m[2]}`, 1],
  ["POST", /^\/api\/books\/([^/]+)\/recrawl$/, () => "Re-extract", 1],
  ["PATCH", /^\/api\/book\/chapter$/, () => "Edit chapter", 0],
  ["POST", /^\/api\/series\/create$/, () => "Create series", 0],
  ["POST", /^\/api\/series\/update$/, () => "Update series", 0],
  ["POST", /^\/api\/series\/delete$/, () => "Delete series", 0],
  ["POST", /^\/api\/series\/merge$/, () => "Merge series", 0],
  ["POST", /^\/api\/series\/group$/, () => "Group books as series", 0],
  ["POST", /^\/api\/series\/consolidate-group$/, () => "Consolidate series files", 0],
  ["POST", /^\/api\/series\/suggestions\/ignore$/, () => "Ignore merge suggestion", 0],
  ["POST", /^\/api\/series\/suggestions\/unignore$/, () => "Bring back merge suggestion", 0],
  ["POST", /^\/api\/dupes\/adopt-metadata$/, () => "Keep this copy (adopt data)", 0],
  ["POST", /^\/api\/series\/books\/add$/, () => "Add books to series", 0],
  ["POST", /^\/api\/series\/books\/remove$/, () => "Remove books from series", 0],
  ["POST", /^\/api\/series\/books\/reorder$/, () => "Reorder series books", 0],
  ["POST", /^\/api\/trash\/([^/]+)\/restore$/, () => "Restore from trash", 1],
  ["POST", /^\/api\/run\/add-link$/, () => "Crawl link", 0],
]

function decodeId(id: string): string {
  try { return decodeURIComponent(id) } catch { return id }   // a malformed % escape: show it as stored
}

export function describeQueuedOp(method: string, path: string): { label: string; target: string } {
  const verb = String(method || "").toUpperCase()
  for (const [allowed, re, label, targetGroup] of OP_LABELS) {
    const m = allowed === verb ? path.match(re) : null
    if (m) return { label: label(m), target: targetGroup ? decodeId(m[targetGroup]) : "" }
  }
  return { label: `${verb} ${path}`, target: "" }
}

// The link of a queued crawl, "" for any other op or an unreadable body.
export function queuedLink(body: string | undefined): string {
  try { return String(JSON.parse(body || "{}")?.url || "") } catch { return "" }
}

// A queued link the PC found already saved: nothing was written, and it can be sent again to overwrite.
export function isAlreadySaved(op: Pick<QueuedOp, "status" | "result" | "body">): boolean {
  return op.status === "done" && !!queuedLink(op.body) && /"reason":\s*"saved"/.test(op.result || "")
}

export async function sendOverwrite(url: string): Promise<void> {
  const res = await fetch("/api/run/add-link", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, force: true }),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data?.error || res.statusText || `HTTP ${res.status}`)
  if (isQueuedResponse(res)) announceQueued("/api/run/add-link")
}

export function formatAge(seconds: number): string {
  if (!(seconds >= 5)) return "just now"           // also covers clock skew (negative) and NaN
  if (seconds < 60) return `${Math.floor(seconds)}s ago`
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`
  return `${Math.floor(seconds / 86400)}d ago`
}

const RESULT_MAX = 120

// The PC reports "<http status> <response body>" (core/ops_queue.py). Show the status
// and the body's error text, not the raw JSON.
export function summarizeOpResult(result: string): string {
  const text = String(result || "").trim()
  const m = text.match(/^(\d{3})\s+([\s\S]*)$/)
  let out = text
  if (m) {
    let detail = m[2]
    try {
      const body = JSON.parse(m[2])
      const msg = body?.error ?? body?.message
      if (typeof msg === "string" && msg) detail = msg
    } catch { /* not JSON (an HTML error page, plain text): keep the text */ }
    out = `${m[1]}: ${detail}`
  }
  return out.slice(0, RESULT_MAX)
}
