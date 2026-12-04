import React from "react";
import type { Book, BookComment } from "../types";
import { apiPatchOverride } from "../data/annotationClient";
import { withSeriesComments } from "../data/comments";
import { seriesIdsOf } from "../data/seriesIds";

interface UseBookCommentsArgs {
  booksRaw: Book[];
  setBooksRaw: (fn: (prev: Book[]) => Book[]) => void;
  setSelectedBook: (fn: (prev: Book | null) => Book | null) => void;
  setToast: (msg: string) => void;
}

// Saves a series' comment list (user 2026-10-23: several comments per series, each added / edited / deleted on its own).
// The list lives on the books themselves (the server sends it with every library row, so a phone or a fresh browser sees
// what the PC saved): every loaded file of the series shows the new list at once, and ONE request goes out -- the
// server writes every member (server/core/series_scope.py). `next` is always the WHOLE list.
export function useBookComments({ booksRaw, setBooksRaw, setSelectedBook, setToast }: UseBookCommentsArgs) {
  return React.useCallback((bookId: string, next: BookComment[]) => {
    const inSeries = new Set(seriesIdsOf(booksRaw, bookId));
    setBooksRaw(prev => withSeriesComments(prev, bookId, next));
    setSelectedBook(b => (b && inSeries.has(b.id) ? { ...b, comments: next } : b));
    apiPatchOverride(bookId, { comments: next })
      .catch(() => setToast("Save failed — check your connection"));
  }, [booksRaw, setBooksRaw, setSelectedBook, setToast]);
}
