import React from "react";

// Shared "mark as read" trigger policy for both readers ([Reader P1]: read
// tracking was completely dead in both ArticleReader and ThreadReader — no
// UI action anywhere called toggleRead()). A chapter/tweet is marked read
// once scroll position reaches READ_SCROLL_THRESHOLD of the current
// chapter's content. Centralized here so ArticleReader and ThreadReader
// can't silently diverge on when "read" actually fires (Shared-policy rule).
export const READ_SCROLL_THRESHOLD = 0.96;

export function useMarkChapterRead(
  key: string,
  scrollPct: number,
  markRead: ((key: string) => void) | undefined
) {
  const markedKeyRef = React.useRef<string | null>(null);

  React.useEffect(() => {
    markedKeyRef.current = null; // new chapter/tweet — allow marking again
  }, [key]);

  React.useEffect(() => {
    if (typeof markRead !== "function") return;
    if (markedKeyRef.current === key) return;
    if (scrollPct >= READ_SCROLL_THRESHOLD) {
      markedKeyRef.current = key;
      markRead(key);
    }
  }, [key, scrollPct, markRead]);
}
