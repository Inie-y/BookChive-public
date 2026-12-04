import React from "react";
import { uid } from "../utils";
import { duplicateHighlightIds } from "../data/highlightIdentity";
import {
  apiSaveReaderState, apiPatchOverride,
  apiPostAnnotation, apiDeleteAnnotation,
} from "../data/annotationClient";

interface UseAnnotationsArgs {
    setToast: (msg: string) => void;
}

export function useAnnotations({ setToast }: UseAnnotationsArgs) {
  const [readChapters, setReadChapters] = React.useState<Set<string>>(new Set());
  const [starredIds, setStarredIds] = React.useState<Set<string>>(() => {
    try { return new Set(JSON.parse(localStorage.getItem("bc_fav") || "[]")); }
    catch { return new Set(); }
  });
  // Books the user un-starred on this device: a decision that must beat the server's flag until the list is fetched again
  // (data/starredState.ts). Not persisted: once the server has the PATCH, its own flag says the same.
  const [unstarredIds, setUnstarredIds] = React.useState<Set<string>>(() => new Set());
  const [ratings, setRatings] = React.useState<Record<string, number>>(() => {
    try { return JSON.parse(localStorage.getItem("bc_rat") || "{}"); }
    catch { return {}; }
  });
  const [highlights, setHighlights] = React.useState<Record<string, any[]>>({});
  const [notes, setNotes] = React.useState<any[]>([]);

  // Undo stack — entries are { label, undo: () => void }
  const undoStackRef = React.useRef<{ label: string; undo: () => void }[]>([]);
  function pushUndo(entry: { label: string; undo: () => void }) {
    undoStackRef.current.push(entry);
    if (undoStackRef.current.length > 30) undoStackRef.current.shift();
  }
  // The server's answer to an annotation write. `undefined` (a mocked / legacy client) and ok both mean fine; anything
  // else replaces the optimistic "saved" toast with the truth -- the write is kept in the outbox and sent later.
  function reportWrite(result: any, what: "save" | "delete") {
    if (!result || result.ok !== false) return;
    const status = Number(result.status) || 0;
    const why = status === 0 ? "offline"
      : status === 401 || status === 403 ? "the server needs you to sign in"
      : `server error ${status}`;
    setToast(what === "save"
      ? `Saved on this device only — ${why}. It will be sent when possible.`
      : `Not deleted on the server — ${why}. It will be retried.`);
  }

  React.useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && !e.shiftKey) {
        const target = e.target as HTMLElement;
        if (target?.matches?.("input, textarea, [contenteditable=true]")) return;
        const entry = undoStackRef.current.pop();
        if (!entry) {
          setToast("Nothing to undo");
          return;
        }
        try { entry.undo(); setToast(("Undone — ") + entry.label); }
        catch (err) { console.warn("Undo failed", err); }
        e.preventDefault();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  function persistReaderState(nextRead: Set<string> = readChapters) {
    const grouped: Record<string, number[]> = {};
    nextRead.forEach(key => {
      const [bookId, chapter] = key.split("::");
      grouped[bookId] = [...(grouped[bookId] || []), Number(chapter)];
    });
    apiSaveReaderState(grouped);
  }

  function toggleRead(key: string) {
    const next = new Set(readChapters);
    if (next.has(key)) next.delete(key); else next.add(key);
    setReadChapters(next);
    persistReaderState(next);
  }

  // Add-only, idempotent version of toggleRead — used by the scroll-based
  // auto-read trigger ([Reader P1]), which must never un-mark a chapter a
  // user has already finished just because they scroll back up past it.
  function markRead(key: string) {
    if (readChapters.has(key)) return;
    const next = new Set(readChapters);
    next.add(key);
    setReadChapters(next);
    persistReaderState(next);
  }

  // Sets the star here and on the server. A side effect of the click, not of a state updater (an updater may run twice).
  function applyStar(bookId: string, starred: boolean) {
    setStarredIds(prev => {
      const next = new Set(prev);
      if (starred) next.add(bookId); else next.delete(bookId);
      localStorage.setItem("bc_fav", JSON.stringify([...next]));
      return next;
    });
    setUnstarredIds(prev => {
      const next = new Set(prev);
      if (starred) next.delete(bookId); else next.add(bookId);
      return next;
    });
    apiPatchOverride(bookId, { bookmarked: starred })
      .catch(() => setToast("Save failed — check your connection"));
  }

  // `shown` is whether the list currently SHOWS the book starred. A book the server starred is not in starredIds, so this
  // device's own set cannot answer; without `shown` (a caller that only knows the id) the set is the best guess.
  function toggleStarred(bookId: string, shown?: boolean) {
    const wasStarred = shown ?? starredIds.has(bookId);
    applyStar(bookId, !wasStarred);
    setToast(wasStarred ? "Unmarked" : "Marked");
    pushUndo({
      label: (wasStarred ? "unmark" : "mark"),
      undo: () => applyStar(bookId, wasStarred),
    });
  }

  // A rating belongs to the whole SERIES: `seriesIds` are the other loaded files of `bookId`'s series, which show the new
  // value at once; ONE request is sent (the server writes every member, core/series_rating.py).
  function setBookRating(bookId: string, value: number, seriesIds: string[] = []) {
    setRatings(prev => {
      const next = { ...prev };
      for (const id of new Set([bookId, ...seriesIds])) {
        if (!value) delete next[id]; else next[id] = value;
      }
      localStorage.setItem("bc_rat", JSON.stringify(next));
      apiPatchOverride(bookId, { rating: value || 0 })
        .catch(() => setToast("Save failed — check your connection"));
      return next;
    });
  }

  function addHighlight(bookId: string, chapter: number, text: any, note?: string) {
    const key = `${bookId}::${chapter}`;
    const base = typeof text === "object" && text !== null ? text : { selected_text: String(text || ""), text: String(text || "") };
    const selectedText = base.selected_text || base.text || "";
    // [Reader UX]: same text/image saved twice used to silently push an
    // indistinguishable duplicate — dedup per chapter, by imageUrl for image
    // highlights, by selected_text for text highlights.
    const existing = highlights[key] || [];
    const isDuplicate = base.imageUrl
      ? existing.some(h => h.imageUrl === base.imageUrl)
      : Boolean(selectedText) && existing.some(h => h.selected_text === selectedText);
    if (isDuplicate) {
      setToast("Already saved");
      return;
    }
    const item: any = {
      id: uid(),
      chapter_id: base.chapter_id || key,
      chapter,
      start_offset: Number.isFinite(base.start_offset) ? base.start_offset : null,
      end_offset: Number.isFinite(base.end_offset) ? base.end_offset : null,
      selected_text: selectedText,
      text: selectedText,
      color: base.color || "yellow",
      note: note || "",
      createdAt: new Date().toISOString()
    };
    if (base.imageUrl) item.imageUrl = base.imageUrl;
    if (base.videoUrl) item.videoUrl = base.videoUrl;       // a saved GIF: imageUrl is its still picture
    if (base.bookTitle) item.bookTitle = base.bookTitle;
    if (base.bookAuthor) item.bookAuthor = base.bookAuthor;
    // [Highlight Position P4]: must survive the trip through this function --
    // computeHighlightBlockIndices() in ArticleReader/ThreadReader computes it
    // at selection time, but this whitelist used to drop it, silently
    // demoting every saved highlight back to legacy text-only matching.
    if (Array.isArray(base.blockIndices)) item.blockIndices = base.blockIndices;
    setHighlights(prev => ({ ...prev, [key]: [...(prev[key] || []), item] }));
    Promise.resolve(apiPostAnnotation(bookId, "highlights", item)).then(r => reportWrite(r, "save"));
    setToast(base.imageUrl
      ? ("Image highlight saved")
      : note
        ? ("Highlight + note saved")
        : ("Highlight saved"));
    return item;
  }

  // Edits an existing highlight's note in place — re-POSTs the same id so
  // the backend upserts instead of appending a duplicate (see [Highlight
  // Click P1] / api/books.py::api_annotations()'s id-based upsert).
  function updateHighlightNote(bookId: string, _chapter: number, id: string, note: string) {
    // Locate the record by id across ALL chapter buckets -- same reason as
    // deleteHighlight below: the chapter handed back from the Notes view may
    // be the post-consolidation resolved chapter, not the stored key, so
    // looking in one bucket used to silently no-op the note edit.
    let foundKey = "";
    let existing: any = null;
    for (const [k, list] of Object.entries(highlights)) {
      const hit = list.find(h => h.id === id);
      if (hit) { foundKey = k; existing = hit; break; }
    }
    if (!existing) return;
    const updated = { ...existing, note };
    setHighlights(prev => {
      const list = prev[foundKey] || [];
      const idx = list.findIndex(h => h.id === id);
      if (idx < 0) return prev;
      const next = [...list];
      next[idx] = updated;
      return { ...prev, [foundKey]: next };
    });
    Promise.resolve(apiPostAnnotation(bookId, "highlights", updated)).then(r => reportWrite(r, "save"));
    setToast("Note saved");
  }

  function deleteHighlight(bookId: string, _chapter: number, id: string) {
    // Remove the id from EVERY chapter bucket, not just `${bookId}::${_chapter}`.
    // After a series consolidation the Notes view renders a highlight under the
    // merged book's *resolved* chapter (groupByBook in screens/notes/index.tsx),
    // so the (bookId, chapter) handed back here no longer matches the key the
    // record is actually stored under -- filtering that one key removed nothing
    // and the card stayed on screen forever ("삭제 안됨", 2026-09-04). The
    // backend `_annotations_delete` already deletes by id alone, chapter-
    // agnostic; mirror that. This also clears same-id duplicates that ended up
    // under multiple keys. `_chapter` kept in the signature for call-site
    // compatibility.
    //
    // Also removes distinct-id duplicates of the same highlight (same chapter
    // + same text/image, see data/highlightIdentity.ts) -- otherwise deleting
    // one of them just revealed the next one (N deletes for one highlight).
    const siblings = duplicateHighlightIds(highlights, id);
    const ids = new Set([id, ...siblings.map(s => s.id)]);
    setHighlights(prev => {
      const next: typeof prev = {};
      let changed = false;
      for (const [k, list] of Object.entries(prev)) {
        const filtered = list.filter(h => !ids.has(h.id));
        if (filtered.length !== list.length) changed = true;
        if (filtered.length) next[k] = filtered;
      }
      return changed ? next : prev;
    });
    Promise.resolve(apiDeleteAnnotation(bookId, "highlights", id)).then(r => reportWrite(r, "delete"));
    for (const s of siblings) Promise.resolve(apiDeleteAnnotation(s.fileId, "highlights", s.id)).then(r => reportWrite(r, "delete"));
  }

  function addNote(bookId: string, chapter: number, text: string) {
    const item = { id: uid(), bookId, chapter, text, createdAt: new Date().toISOString().slice(0, 10) };
    setNotes(prev => [item, ...prev]);
    Promise.resolve(apiPostAnnotation(bookId, "notes", item)).then(r => reportWrite(r, "save"));
    setToast("Note added");
  }

  function deleteNote(id: string) {
    const note = notes.find(n => n.id === id);
    setNotes(prev => prev.filter(n => n.id !== id));
    if (note) Promise.resolve(apiDeleteAnnotation(note.bookId, "notes", id)).then(r => reportWrite(r, "delete"));
  }


  return {
    readChapters, setReadChapters,
    starredIds, unstarredIds, ratings,
    highlights, setHighlights,
    notes, setNotes,
    persistReaderState, toggleRead, markRead,
    toggleStarred, setBookRating,
    addHighlight, deleteHighlight, updateHighlightNote,
    addNote, deleteNote,
    pushUndo,
  };
}
