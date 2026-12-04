// "Open in reader" from the Notes screen: which saved highlight the reader should
// bring into view. Pure DOM lookup, so the matching order has one home and one test.

export interface HighlightFocus {
  /** Stored highlight id = the `data-id` of its <mark> in the reader. */
  id: string;
  /** The highlighted quote; used when the id has no <mark> (see findFocusMarks). */
  text?: string;
  /** Blocks the highlight was saved on; only a hint of where to look when no <mark> matches. */
  blockIndices?: number[];
}

function squash(s: string): string {
  return s.replace(/\s+/g, " ").trim();
}

/**
 * The element(s) to scroll to inside `root` (the chapter body), best match first:
 *  1. every <mark> carrying the highlight's id (one highlight may render as several marks across inline nodes);
 *  2. the first <mark> whose text holds the opening of the quote -- a highlight stored under another file id
 *     (series merge / re-crawl) is rendered with its own id, or not matched by id at all;
 *  3. the block that holds the quote (nearest blockIndices first; never an unrelated block -- see blockHoldingQuote).
 * Empty when nothing matches: the reader then stays where it opened.
 */
export function findFocusMarks(root: ParentNode, focus: HighlightFocus): HTMLElement[] {
  const marks = Array.from(root.querySelectorAll<HTMLElement>("mark.reader-mark"));
  const byId = marks.filter(m => m.getAttribute("data-id") === focus.id);
  if (byId.length) return byId;

  const quote = squash(focus.text || "");
  if (quote) {
    const head = quote.slice(0, 24);
    const hit = marks.find(m => {
      const t = squash(m.textContent || "");
      return t.length > 0 && (t.includes(head) || quote.includes(t.slice(0, 24)));
    });
    if (hit) return [hit];
  }

  return blockHoldingQuote(root, focus.text || "", focus.blockIndices?.[0]);
}

const canon = (s: string): string => s.replace(/[*\s]+/g, "");

/**
 * Last resort when no <mark> matches: the block that holds the quote's opening line, the one nearest the saved index when
 * several do. The saved index alone is never trusted -- after a re-crawl it can name an unrelated block -- so with no block
 * holding the quote, nothing is returned and the reader stays where it opened.
 */
function blockHoldingQuote(root: ParentNode, quote: string, savedIndex: number | undefined): HTMLElement[] {
  const head = canon(quote.split(/\n+/)[0] || "").slice(0, 24);
  if (!head) return [];
  let best: HTMLElement | null = null;
  let bestDistance = Infinity;
  for (const block of Array.from(root.querySelectorAll<HTMLElement>("[data-block-index]"))) {
    if (!canon(block.textContent || "").includes(head)) continue;
    const distance = savedIndex === undefined ? 0 : Math.abs(parseFloat(block.getAttribute("data-block-index") || "") - savedIndex);
    if (distance < bestDistance || (Number.isNaN(distance) && !best)) {
      best = block;
      bestDistance = Number.isNaN(distance) ? Infinity : distance;
    }
  }
  return best ? [best] : [];
}
