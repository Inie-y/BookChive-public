// Library-card excerpt from the reader's own newest highlight.
//
// The backend excerpt is static ("first paragraph of chapter 1"), which for a
// long series is the part the reader has already read. When the book has a
// highlight, the card shows the newest one instead (user decision
// 2026-10-12). Pure so it has an isolated answer sheet; app.tsx merges the
// result into the book list.

import { clipChars } from "../utils";

const MAX_CHARS = 200;

interface HighlightLike {
  selected_text?: string;
  text?: string;
  createdAt?: string;
}

function previewText(h: HighlightLike): string {
  const raw = String(h?.selected_text || h?.text || "").replace(/\s+/g, " ").trim();
  if (raw.length <= MAX_CHARS) return raw;
  return clipChars(raw, MAX_CHARS).trimEnd() + "…";
}

// highlights: the useAnnotations state, keyed `${bookId}::${chapter}`.
export function highlightExcerptByBook(
  highlights: Record<string, HighlightLike[]> | undefined,
): Map<string, string> {
  const best = new Map<string, { at: number; order: number; text: string }>();
  let order = 0;
  for (const [key, list] of Object.entries(highlights || {})) {
    if (!Array.isArray(list)) continue;
    const bookId = key.split("::")[0];
    for (const h of list) {
      order += 1;
      const text = h ? previewText(h) : "";
      if (!text) continue;
      const parsed = h.createdAt ? Date.parse(h.createdAt) : NaN;
      const at = Number.isFinite(parsed) ? parsed : -1;
      const cur = best.get(bookId);
      // Newer createdAt wins; a missing date loses to any dated record, and
      // ties (or two undated records) go to whichever came later.
      if (!cur || at > cur.at || (at === cur.at && order > cur.order)) {
        best.set(bookId, { at, order, text });
      }
    }
  }
  return new Map([...best].map(([id, v]) => [id, v.text]));
}
