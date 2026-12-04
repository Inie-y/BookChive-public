// Decides whether the chapter blocks a highlight's `blockIndices` point at may
// be used to render the Notes card quote (bold/italic recovery).
//
// The saved selection text is the source of truth. blockIndices only says
// which block(s) the selection touched, not which part of them: a comment
// thread or a long paragraph is ONE block, so highlighting two lines of it
// recorded the whole block and the card showed everything (user report
// 2026-10-23, twice). Indices can also drift after an edit / series change /
// re-crawl. So blocks are used only when their plain text equals the saved
// quote; any mismatch falls back to the saved text.

interface BlockLike {
  text?: string;
  inlines?: unknown[];
  /** Nested blocks of a callout / box; `replies` is the legacy grouping of ㄴ lines. */
  blocks?: unknown[];
  replies?: unknown[];
}

function inlineText(node: unknown): string {
  if (typeof node === "string") return node;
  if (node && typeof node === "object") {
    const n = node as { text?: unknown; url?: unknown };
    return String(n.text ?? n.url ?? "");
  }
  return "";
}

// Plain text of one block. Legacy `text` carries **bold**/*italic* markers,
// which are dropped by comparing with all `*` and whitespace removed.
function blockText(b: BlockLike): string {
  return Array.isArray(b.inlines) ? b.inlines.map(inlineText).join("") : String(b.text ?? "");
}

function canon(s: string): string {
  return s.replace(/[*\s]+/g, "");
}

export function blocksMatchQuote(blocks: BlockLike[], quote: string): boolean {
  const want = canon(quote);
  if (!want || blocks.length === 0) return false;
  return canon(blocks.map(blockText).join("\n")) === want;
}

const _textsOf = new WeakMap<object, string[]>();
function canonTexts(blocks: BlockLike[]): string[] {
  let texts = _textsOf.get(blocks);
  if (!texts) {
    texts = blocks.map(b => canon(blockText(b)));
    _textsOf.set(blocks, texts);
  }
  return texts;
}

// Index of the first block a highlight sits at (Infinity = cannot tell). Saved
// blockIndices win while they still point at the quote; otherwise (old highlight
// with none, or indices that drifted past the body) the block that holds the
// quote's opening lines is used.
export function locateHighlight(blocks: BlockLike[] | undefined, quote: string, indices?: number[]): number {
  const saved = Array.isArray(indices) && indices.length > 0 ? Math.min(...indices) : Infinity;
  if (!Array.isArray(blocks) || blocks.length === 0) return saved;
  const lines = quote.split(/\n+/).map(canon).filter(Boolean).map(l => l.slice(0, 24));
  const texts = canonTexts(blocks);
  const at = (i: number, k: number) => texts[i + k]?.includes(lines[k]) ?? false;
  if (lines.length === 0) return saved < blocks.length ? saved : Infinity;
  if (saved < blocks.length && at(Math.floor(saved), 0)) return saved;
  let best = Infinity;
  let bestScore = -1;
  for (let i = 0; i < texts.length; i++) {
    if (!at(i, 0)) continue;
    let score = 0;
    while (score + 1 < Math.min(lines.length, 4) && at(i, score + 1)) score++;
    if (score > bestScore) { best = i; bestScore = score; }
  }
  if (bestScore >= 0) return best;
  return saved < blocks.length ? saved : Infinity;
}

// A highlight saved before `blockIndices` existed knows only its text. Matched line by line anywhere in the chapter, a
// multi-line quote lights up EVERY block that equals one of its lines (a bare "......." reaction line, repeated, was painted
// all over the chapter). Give such a highlight the one run of consecutive blocks that reads as its lines (the first and
// last lines may be part of a block, the ones between must be whole blocks); it is anchored there, as a new one would be.
// A highlight with positions, a one-line one, or one found in no run is returned unchanged.
export function anchorLegacyHighlights<T extends { selected_text?: string; text?: string; blockIndices?: unknown }>(
  blocks: BlockLike[] | undefined,
  highlights: T[],
): T[] {
  if (!Array.isArray(blocks) || blocks.length === 0 || !highlights?.length) return highlights;
  const texts = canonTexts(blocks);
  return highlights.map(h => {
    if (Array.isArray(h.blockIndices)) return h;
    const parts = String(h.selected_text || h.text || "").split(/\n+/).map(canon).filter(Boolean);
    if (parts.length < 2) return h;
    const last = parts.length - 1;
    for (let i = 0; i + last < texts.length; i++) {
      let ok = true;
      for (let k = 0; k <= last && ok; k++) {
        ok = k === 0 || k === last ? texts[i + k].includes(parts[k]) : texts[i + k] === parts[k];
      }
      if (ok) return { ...h, blockIndices: parts.map((_, k) => i + k) };
    }
    return h;
  });
}

// Text of a block INCLUDING the blocks nested in it: a highlight saved inside a callout / box carries a fractional index
// (188.01 = child 9 of block 188), and the quote sits in the child, not in the top-level block's own inlines.
function flatText(node: unknown): string {
  if (typeof node === "string") return node;
  if (!node || typeof node !== "object") return "";
  const b = node as BlockLike;
  let out = Array.isArray(b.inlines) ? b.inlines.map(inlineText).join("") : String(b.text ?? "");
  for (const kid of [...(b.blocks ?? []), ...(b.replies ?? [])]) out += " " + flatText(kid);
  return out;
}

const _flatOf = new WeakMap<object, string[]>();
function flatTexts(blocks: BlockLike[]): string[] {
  let texts = _flatOf.get(blocks);
  if (!texts) {
    texts = blocks.map(b => canon(flatText(b)));
    _flatOf.set(blocks, texts);
  }
  return texts;
}

// Does every saved index still point at the line it was saved for? One index per line; several lines inside ONE block
// (a box / "더보기" body) have a single index, which then has to hold all of them.
function indicesHold(texts: string[], parts: string[], indices: number[]): boolean {
  if (indices.length === 0 || parts.length === 0) return false;
  if (indices.length === parts.length) return indices.every((ix, k) => texts[Math.floor(ix)]?.includes(parts[k]) ?? false);
  return parts.every(p => texts[Math.floor(indices[0])]?.includes(p) ?? false);
}

// Saved indices that no longer hold (the chapter was re-crawled or re-parsed and its blocks moved): the quote's opening line
// is found again and EVERY index moves by the same distance, so fractional child indices keep their child part. Taken only
// when the moved indices hold for all lines; the nearest such place wins (a repeated line elsewhere is not a match).
function movedIndices(texts: string[], parts: string[], indices: number[]): number[] | null {
  const base = Math.floor(indices[0]);
  let best: number[] | null = null;
  let bestDistance = Infinity;
  for (let i = 0; i < texts.length; i++) {
    if (!texts[i].includes(parts[0])) continue;
    const moved = indices.map(ix => Math.round((ix + i - base) * 1000) / 1000);
    if (Math.abs(i - base) < bestDistance && indicesHold(texts, parts, moved)) {
      best = moved;
      bestDistance = Math.abs(i - base);
    }
  }
  return best;
}

/**
 * The highlights as the reader should draw them. The reader paints a highlight with positions ONLY in the blocks those
 * positions name, so positions that went stale (the chapter was saved again with a different block layout) left the quote
 * unpainted -- and "Open in reader" then jumped to whatever block sat at the old position. Here a highlight whose positions
 * no longer hold gets them moved to where its text now is (see movedIndices); one that still holds, or that cannot be found,
 * is returned as it was. One without positions is anchored as before (anchorLegacyHighlights).
 */
export function anchorHighlights<T extends { selected_text?: string; text?: string; blockIndices?: unknown }>(
  blocks: BlockLike[] | undefined,
  highlights: T[],
): T[] {
  if (!Array.isArray(blocks) || blocks.length === 0 || !highlights?.length) return highlights;
  const texts = flatTexts(blocks);
  return anchorLegacyHighlights(blocks, highlights).map(h => {
    const indices = h.blockIndices;
    if (!Array.isArray(indices) || !indices.every(ix => typeof ix === "number" && Number.isFinite(ix))) return h;
    const parts = String(h.selected_text || h.text || "").split(/\n+/).map(canon).filter(Boolean);
    if (parts.length === 0 || indicesHold(texts, parts, indices)) return h;
    const moved = movedIndices(texts, parts, indices);
    return moved ? { ...h, blockIndices: moved } : h;
  });
}
