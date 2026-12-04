import React from "react";
import { readLibraryPage, libraryUrlWithPage } from "../data/libraryPageUrl";

const LIBRARY_PATH = "/library";

/**
 * Current page of the numbered Library list, backed by `?page=N` on /library.
 *
 * - Starts from the URL, so back / forward / refresh restore the page (the screen
 *   unmounts whenever a book is opened, which used to throw a useState page away).
 * - A page change rewrites the CURRENT history entry (replaceState): paging does not
 *   add entries, so "back" from the reader returns here and a further "back" leaves.
 * - `resetKey` changing (filter / sort) is a new list and goes back to page 1. The
 *   first render is not a change, or it would wipe the page that was just restored.
 *
 * It deliberately never clamps `page` to the page count: the library arrives in
 * several requests, so right after a refresh the list may still be shorter than the
 * page in the URL. The screen clamps only what it DISPLAYS.
 */
export function useLibraryPage(resetKey: string) {
  const [page, setPage] = React.useState(() => readLibraryPage(window.location.search));
  // Which way the last page change went, so the new page slides in from that side ('' = no animation).
  const [pageDir, setPageDir] = React.useState<"" | "next" | "prev">("");

  const lastResetKey = React.useRef(resetKey);
  React.useEffect(() => {
    if (lastResetKey.current === resetKey) return;
    lastResetKey.current = resetKey;
    setPage(1);
    setPageDir("");
  }, [resetKey]);

  React.useEffect(() => {
    const { pathname, search } = window.location;
    if (pathname !== LIBRARY_PATH) return; // another screen's URL is not ours to rewrite
    const next = libraryUrlWithPage(pathname, search, page);
    if (next !== pathname + search) window.history.replaceState(window.history.state, "", next);
  }, [page]);

  return { page, setPage, pageDir, setPageDir };
}
