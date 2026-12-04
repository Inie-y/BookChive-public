// What one queued operation is about, in words a person can check before it runs: the saved books or series it names,
// or for a link the site, the scope, and what is already known about it.
import type { Book } from "../types"
import { linkInfo } from "./linkInfo"
import type { QueuedOp } from "./queuedOps"
import { describeQueuedOp, queuedLink } from "./queuedOps"

export interface QueuedDetail {
  title: string          // "" when nothing names it yet
  facts: string[]        // author · site · scope · counts
  link: string           // the original page, "" when there is none
  note: string           // what the sharing app sent along with the link
}

const MAX_NAMES = 3

function parse(text: string): any {
  try { return JSON.parse(text) } catch { return null }
}

// Every string in the request body: ids sit under many different keys (file_id, file_ids, series_id, sources ...).
function strings(value: unknown, out: string[] = []): string[] {
  if (typeof value === "string") out.push(value)
  else if (value && typeof value === "object") Object.values(value).forEach(v => strings(v, out))
  return out
}

const siteOf = (url: string): string => linkInfo(url)?.site || ""

const sameLink = (a: string, b: string): boolean => {
  const bare = (u: string) => u.replace(/^https?:\/\/(www\.)?/, "").replace(/[?#].*$|\/$/g, "")
  return /\/(post|series|status|episodes|works|book)\/\d+/.test(a) && bare(a) === bare(b)
}

// What the PC reported for a finished crawl: "200 {json}" (core/queued_crawl.py).
function reported(result: string): { title?: string; author?: string; saved?: number; posts?: number } {
  const body = parse(String(result || "").replace(/^\d{3}\s+/, ""))
  return body?.book || {}
}

export function queuedDetail(op: QueuedOp, books: Book[]): QueuedDetail {
  const link = queuedLink(op.body)
  const body = parse(op.body || "") || {}
  if (link) {
    const info = linkInfo(link)
    const saved = books.find(b => b.sourceUrl && sameLink(b.sourceUrl, link))
    const told = reported(op.result)
    const posts = told.posts || saved?.tweetCount || 0
    return {
      title: told.title || saved?.title || "",
      facts: [told.author || saved?.author || info?.handle || "", info?.site || "", info?.scope || "",
        posts ? `${posts} posts` : "", (told.saved || 0) > 1 ? `${told.saved} saved` : ""].filter(Boolean),
      link,
      note: String(body.note || ""),
    }
  }
  const target = describeQueuedOp(op.method, op.path).target
  const named = new Set([target, ...strings(body)].filter(Boolean))
  const hits = books.filter(b => named.has(b.id))
  const series = books.find(b => b.seriesId && named.has(b.seriesId))
  const names = hits.slice(0, MAX_NAMES).map(b => b.title)
  const more = hits.length - names.length
  const title = String(body.title || "") || names.join(", ") + (more > 0 ? ` +${more} more` : "") || series?.seriesTitle || ""
  const first = hits[0] || series
  return {
    title,
    facts: [String(body.title || "") && names.length ? names.join(", ") + (more > 0 ? ` +${more} more` : "") : "",
      first?.author || String(body.author || ""), siteOf(first?.sourceUrl || ""),
      hits.length > 1 ? `${hits.length} files` : "", !title && target ? target : ""].filter(Boolean),
    link: hits.length === 1 ? hits[0]!.sourceUrl || "" : "",
    note: "",
  }
}
