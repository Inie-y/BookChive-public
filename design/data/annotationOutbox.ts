/**
 * annotationOutbox.ts — highlight / note writes the server has not accepted yet.
 *
 * Why (2026-10-29): the reader used to fire the annotation POST and ignore the reply. On the phone the Worker
 * answers 401 when the browser has no valid credentials, which looked exactly like a success; the next
 * library refresh then replaced the in-memory highlights with the server's list and the new highlight was gone
 * (and the PC never saw it). A write the server did not accept now goes into this localStorage outbox, is laid
 * over the server's list after a refresh, and is re-sent later. No React, no state.
 *
 * A 401 also opens the "Sign in again" screen (api.ts): the Worker only accepts writes from a browser that signed in
 * through Cloudflare Access, and the outbox keeps the unsent writes across the page reload that signs in again.
 */
import { notifyUnauthorized } from "../api";

export type AnnotationKind = "highlights" | "notes" | "bookmarks";

export interface AnnotationOp {
  op: "post" | "delete";
  bookId: string;
  kind: AnnotationKind;
  id: string;
  entry?: any;          // the whole record for a post; absent for a delete
}

/** status 0 = the request never got an answer (offline). */
export interface WriteResult { ok: boolean; status: number }

export interface FlushResult { sent: number; remaining: number; dropped: number; status: number | null }

export const OUTBOX_KEY = "bc_ann_outbox";
export const OUTBOX_MAX = 200;

const KINDS = new Set<string>(["highlights", "notes", "bookmarks"]);

// Statuses that will not change by waiting or by retrying the same body: the write is dropped, not kept forever.
const PERMANENT_REJECT = (status: number) => status >= 400 && status < 500 && ![401, 403, 408, 429].includes(status);

function isOp(x: any): x is AnnotationOp {
  return !!x && typeof x === "object"
    && (x.op === "post" || x.op === "delete")
    && typeof x.bookId === "string" && x.bookId !== ""
    && typeof x.id === "string" && x.id !== ""
    && KINDS.has(x.kind)
    && (x.op === "delete" || (x.entry && typeof x.entry === "object"));
}

export function loadOutbox(): AnnotationOp[] {
  try {
    const parsed = JSON.parse(localStorage.getItem(OUTBOX_KEY) || "[]");
    return Array.isArray(parsed) ? parsed.filter(isOp) : [];
  } catch {
    return [];
  }
}

function saveOutbox(ops: AnnotationOp[]): void {
  try {
    if (ops.length) localStorage.setItem(OUTBOX_KEY, JSON.stringify(ops));
    else localStorage.removeItem(OUTBOX_KEY);
  } catch { /* storage full / blocked: the write is lost on reload, exactly as before this module existed */ }
}

const sameTarget = (a: AnnotationOp, b: AnnotationOp) => a.bookId === b.bookId && a.kind === b.kind && a.id === b.id;

/** The newest write for a record replaces an older unsent one (a delete after an unsent post leaves just the delete). */
function enqueue(op: AnnotationOp): void {
  const next = [...loadOutbox().filter(o => !sameTarget(o, op)), op];
  saveOutbox(next.slice(-OUTBOX_MAX));
}

function dequeue(op: AnnotationOp): void {
  const rest = loadOutbox().filter(o => !sameTarget(o, op));
  saveOutbox(rest);
}

async function send(op: AnnotationOp): Promise<WriteResult> {
  try {
    const res = await fetch(`/api/annotations/${encodeURIComponent(op.bookId)}`, {
      method: op.op === "post" ? "POST" : "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(op.op === "post" ? { kind: op.kind, entry: op.entry } : { kind: op.kind, id: op.id }),
    });
    if (res.status === 401) notifyUnauthorized();
    return { ok: res.ok, status: res.status };
  } catch {
    return { ok: false, status: 0 };
  }
}

/** Send one write; keep it in the outbox when the server did not accept it. A success also tries the backlog. */
export async function writeAnnotation(op: AnnotationOp): Promise<WriteResult> {
  const result = await send(op);
  if (result.ok) {
    dequeue(op);
    if (loadOutbox().length) void flushOutbox();       // the server just accepted a write: the older ones can go now
  } else {
    enqueue(op);
  }
  return result;
}

/** Re-send the backlog in order. Stops at the first answer that retrying will not fix (offline / not signed in / 5xx). */
export async function flushOutbox(): Promise<FlushResult> {
  const queue = loadOutbox();
  const out: FlushResult = { sent: 0, remaining: queue.length, dropped: 0, status: null };
  for (const op of queue) {
    const r = await send(op);
    out.status = r.status;
    if (r.ok) {
      dequeue(op);
      out.sent++;
      out.remaining--;
    } else if (PERMANENT_REJECT(r.status)) {
      dequeue(op);
      out.dropped++;
      out.remaining--;
    } else {
      break;
    }
  }
  return out;
}

const withoutId = (list: any[], id: string) => list.filter(x => String(x?.id ?? "") !== id);

/** What the screen should show: the server's list with every unsent write applied on top. Pure; inputs are not mutated. */
export function mergeOutbox(
  highlights: Record<string, any[]>,
  notes: any[],
  ops: AnnotationOp[],
): { highlights: Record<string, any[]>; notes: any[] } {
  let hl: Record<string, any[]> = { ...highlights };
  let nt = [...notes];
  for (const op of ops) {
    if (op.kind === "highlights") {
      const stripped: Record<string, any[]> = {};
      for (const [key, list] of Object.entries(hl)) {
        const kept = withoutId(list, op.id);
        if (kept.length) stripped[key] = kept;
      }
      hl = stripped;
      if (op.op === "post") {
        const key = `${op.bookId}::${op.entry?.chapter || 0}`;
        hl[key] = [...(hl[key] || []), op.entry];
      }
    } else if (op.kind === "notes") {
      nt = withoutId(nt, op.id);
      if (op.op === "post") nt = [{ ...op.entry, bookId: op.bookId, chapter: op.entry?.chapter || 0 }, ...nt];
    }
  }
  return { highlights: hl, notes: nt };
}
