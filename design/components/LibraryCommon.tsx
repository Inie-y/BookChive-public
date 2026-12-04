import React from "react"
import type { Book } from "../types"

export function isThreadBook(book: Book) {
  return book?.sourceType === "twitter_thread" || book?.content_type === "thread";
}

// Broad content category used to group/filter books across screens
// (library kind pills, author page tabs). Single source so the two
// stay in sync -- see isThreadBook for why "thread" isn't just contentKind.
export function contentCategoryOf(book: Book): "thread" | "image" | "text" {
  if (isThreadBook(book)) return "thread";
  // Backend guarantees only "image" | "text" | "thread" after the unified rule.
  // "mixed" is legacy -- treat it as "text".
  if (book?.contentKind === "image") return "image";
  return "text";
}

// Chapter total with NO default unit: a bare number unless the backend
// detected a unit for this specific work (Book.chapterUnit).
export function chapterCountText(book: Book) {
  return `${book?.chapterCount || 1}${book?.chapterUnit || ""}`;
}

export function threadCountLabel(book: Book, _lang?: string) {
  if (!isThreadBook(book)) {
    return chapterCountText(book);
  }
  // Each thread is its own book now (chapterCount is always 1, one merged
  // reading unit) -- tweetCount carries the real per-thread tweet count.
  // Falls back to chapterCount only for any stale cached data from before
  // tweetCount existed.
  const n = book?.tweetCount || book?.chapterCount || 1;
  return `${n} tweets`;
}

// Chapter-only: thread books never reach this (ThreadReader/routing keep
// them out of BookDetailScreen and ArticleReader, the only callers).
export function chapterLabel(book: Book, i: number) {
  return book?.chapters?.[i]?.title || "";
}

export function tocLabel(book: Book, i: number) {
  return chapterLabel(book, i);
}

export function cleanAdultLabel(title: string) {
  return String(title || "")
    .replace(/^\s*(?:\[[^\]]*(?:19|성인)[^\]]*\]|\((?:19|성인)\)|19금|R19|R18|🔞)\s*/i, "")
    .replace(/^19\s+/, "")  // strip legacy "19 title" bare prefix (written by old api/books.py)
    .trim();
}

export function AdultMark({ small = false }) {
  return <span className="badge-19 adult-mark" data-small={small ? "1" : "0"}>19</span>;
}

const BADGE_STATUSES = new Set(["source_deleted", "source_blocked", "source_unreachable", "source_error"]);
/** Whether SourceBadge shows anything: it reports trouble with the source; the link itself is the source's name. */
export const hasSourceTrouble = (status?: string) => BADGE_STATUSES.has(status || "");

export function SourceBadge({ sourceUrl = "", sourceStatus = "", sourceStatusMsg = "" }: {
  sourceUrl?: string;
  sourceStatus?: string;
  sourceStatusMsg?: string;
}) {
  const s = sourceStatus || "";
  const stop = (e: React.MouseEvent) => e.stopPropagation();

  if (s === "source_deleted") {
    return <span className="src-badge src-badge--deleted" title="The source post was deleted">Source deleted</span>;
  }
  if (s === "source_blocked") {
    return sourceUrl
      ? <a className="src-badge src-badge--blocked" href={sourceUrl} target="_blank" rel="noopener noreferrer" onClick={stop} title="Source access restricted">Source private</a>
      : <span className="src-badge src-badge--blocked" title="Source access restricted">Source private</span>;
  }
  if (s === "source_unreachable" || s === "source_error") {
    const code = (sourceStatusMsg || "").match(/HTTP (\d+)/)?.[1];
    const label = code ? `Source ${code}` : "Source error";
    return sourceUrl
      ? <a className="src-badge src-badge--error" href={sourceUrl} target="_blank" rel="noopener noreferrer" onClick={stop} title={sourceStatusMsg}>{label}</a>
      : <span className="src-badge src-badge--error" title={sourceStatusMsg}>{label}</span>;
  }
  return null;
}
