// What makes two stored highlight records "the same highlight" for the user,
// shared by useAnnotations.deleteHighlight (delete the whole group) and the
// Notes screen (render one card per group) -- one rule, two readers.
//
// Same chapter + same selected text (or same image) = same highlight, even
// with different ids. Real data had such pairs: one passage saved twice in
// the same chapter minutes apart (2026-08-25), which the add-time dedup in
// addHighlight missed. The chapter is part of the identity on purpose: the
// same short quote highlighted in two different chapters stays two
// highlights. chapter_id is the record's own origin chapter; legacy records
// without it fall back to the state bucket key they were found under.

export interface HighlightLike {
  chapter_id?: string;
  imageUrl?: string;
  selected_text?: string;
  text?: string;
}

export function highlightIdentity(h: HighlightLike, bucketKey: string): string | null {
  const scope = h.chapter_id || bucketKey;
  if (h.imageUrl) return `${scope}\u0000img:${h.imageUrl}`;
  const text = h.selected_text || h.text || "";
  return text ? `${scope}\u0000txt:${text}` : null;
}

// Other records (different id) with the same identity as record `id`, with
// the file id of the bucket each one is stored under. Empty when `id` isn't
// in state or has no identity (e.g. empty text).
export function duplicateHighlightIds(
  buckets: Record<string, Array<HighlightLike & { id: string }>>,
  id: string,
): Array<{ id: string; fileId: string }> {
  let target: string | null = null;
  for (const [k, list] of Object.entries(buckets)) {
    const hit = list.find(h => h.id === id);
    if (hit) { target = highlightIdentity(hit, k); break; }
  }
  if (!target) return [];
  const out: Array<{ id: string; fileId: string }> = [];
  for (const [k, list] of Object.entries(buckets)) {
    for (const h of list) {
      if (h.id !== id && highlightIdentity(h, k) === target && !out.some(o => o.id === h.id)) {
        out.push({ id: h.id, fileId: k.split("::")[0] });
      }
    }
  }
  return out;
}
