// One place that decides how long a bottom toast may be. Toast text comes from ~50 call sites, many of them server error
// bodies or whole explanatory sentences ("Queued — applies when your PC's sync-watch picks it up", "Create failed: <reason>").
// A one-line pill with `white-space: nowrap` ran off the phone screen with those, so the host (app.tsx) passes every
// message through shortToast(). The full text stays in the tooltip and the console; the detail screens
// (Settings > Queued operations, the edit page) still show the whole story.

import { PC_OFFLINE_MESSAGE } from "./pcOffline"

export const TOAST_MAX_CHARS = 36

// Where a message goes from "what happened" to "why / what to do". Everything after the first one is dropped.
const SEPARATORS = [" — ", " -- ", ": ", ". "]

export function shortToast(message: string | null | undefined): string {
  const full = String(message ?? "").trim()
  if (!full) return ""
  if (full === PC_OFFLINE_MESSAGE) return "PC offline"

  let cut = -1
  let width = 0
  for (const sep of SEPARATORS) {
    const at = full.indexOf(sep)
    if (at > 0 && (cut === -1 || at < cut)) { cut = at; width = sep.length }
  }
  let text = cut === -1 ? full : full.slice(0, cut)
  // "Error: HTTP 500" -- the head alone says nothing, keep the part after it.
  if (cut !== -1 && /^(error|failed|failure)$/i.test(text)) text = full.slice(cut + width)

  text = text.replace(/[.。\s]+$/, "")
  if (text.length > TOAST_MAX_CHARS) text = text.slice(0, TOAST_MAX_CHARS - 1).trimEnd() + "…"
  return text
}

// What a queued write is doing, in one word, for the toast shown when the Worker answered 202 (the PC applies it later).
// Order matters only where two patterns could overlap; each path matches exactly one.
const QUEUED_VERBS: Array<[RegExp, string]> = [
  [/^\/api\/series\/create$/, "Creating…"],
  [/^\/api\/series\/group$/, "Grouping…"],
  [/^\/api\/series\/(?:merge|consolidate-group)$/, "Merging…"],
  [/^\/api\/series\/books\/add$/, "Adding…"],
  [/^\/api\/series\/books\/remove$/, "Removing…"],
  [/^\/api\/series\/books\/reorder$/, "Reordering…"],
  [/^\/api\/series\/delete$/, "Deleting…"],
  [/^\/api\/books\/[^/]+\/(?:chapters\/\d+|tweets\/\d+)\/delete$/, "Deleting…"],
  [/^\/api\/books\/[^/]+\/(?:trash|chapters\/\d+\/trash)$/, "Trashing…"],
  [/^\/api\/books\/[^/]+\/recrawl$/, "Re-extracting…"],
  [/^\/api\/trash\/[^/]+\/restore$/, "Restoring…"],
  [/^\/api\/(?:book\/chapter|series\/update|dupes\/adopt-metadata|series\/suggestions\/(?:ignore|unignore))$/, "Saving…"],
  [/^\/api\/run\/add-link$/, "Link queued"],
]

export function queuedToastFor(path = ""): string {
  const clean = path.split("?")[0]
  for (const [pattern, text] of QUEUED_VERBS) if (pattern.test(clean)) return text
  return "Queued"
}
