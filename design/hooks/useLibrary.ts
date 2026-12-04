import { getOfflineState } from "../data/offline";
import React from "react";
import { saveRecentReads, loadRecentReads, mergeRecentReadLists, flattenReaderState, recentReadEntry, mergeRecentRead } from "../utils";
import type { Book } from "../types";
import type { HighlightFocus } from "../data/highlightFocus";
import { withoutBooks } from "../data/annotationScope";
import {
  normalizeBook,
  apiFetchLibrary, apiFetchLibraryVersion, apiLoadLibraryDelta, apiFetchReaderState, apiFetchBookDetail,
  apiFetchFulltext, apiSearchFiles, apiTrashBook, apiTrashChapter, apiDeleteTweet,
  apiSaveProgress,
} from "../data/libraryClient";
import { flushOutbox, loadOutbox, mergeOutbox } from "../data/annotationOutbox";
import { resolveStarred } from "../data/starredState";
import { loadLibraryCache, saveLibraryCache, beginLibraryCache, type LibraryCacheWriter } from "../data/libraryCache";
import { catchUpLibrary } from "../data/libraryCatchUp";
import { useResumeRefresh } from "./useResumeRefresh";

interface UseLibraryArgs {
  starredIds: Set<string>;
  unstarredIds?: Set<string>;
  ratings: Record<string, number>;
  recentReads: any[];
  setRecentReads: (fn: (prev: any[]) => any[]) => void;
  setReadChapters: (fn: (prev: Set<string>) => Set<string>) => void;
  setHighlights: (fn: (prev: Record<string, any[]>) => Record<string, any[]>) => void;
  setNotes: (fn: (prev: any[]) => any[]) => void;
  setSyncToast: (t: any) => void;
  setToast: (msg: string) => void;
  pushUndo: (entry: { label: string; undo: () => void }) => void;
  // selectedBook data sync (handleFullMetaUpdate / handleChapterUpdate)
  setSelectedBook: (b: Book | null | ((prev: Book | null) => Book | null)) => void;
  // navigation callbacks — screen/chapter state is owned by App, not this hook
  onOpenReader: (book: Book, idx: number, focus?: HighlightFocus | null) => void;
  onOpenDetail: (book: Book) => void;
  onCloseBook: () => void;
  // Reader/library UI settings synced from another device (see
  // design/hooks/useTweaks.ts's applyServerTweaks) — optional so callers
  // that don't need this (e.g. existing tests) don't have to pass it.
  onServerTweaks?: (tweaks: Record<string, any>) => void;
}


// The one way rows are ADDED to the app's book list: a row whose id is already there is skipped. The list is filled from
// several places at once (a page of the library walk, a failed delete putting its book back, an Undo); any of them can arrive second with rows the list already holds, and a
// duplicated row made the Dupes tab pair a file with itself (user screenshot 2026-10-21).
// Rows asked for per request. The library is walked page by page until the server says there is no more, so this only
// sets how soon the first rows show; it is NOT a limit on how many books the app loads (the server caps a page at 5000,
// and a single "give me the rest" request stopped at 5,500 of 6,727 books, user report 2026-10-22).
const LIBRARY_PAGE_ROWS = 1000;

const NO_IDS: Set<string> = new Set();

// Where the walk stands after `page` (the server's own offset + limit, and its cursor) for the on-device copy.
function pageState(page: any, rows: number, total: number) {
  return { total, nextOffset: Number(page.offset ?? 0) + Number(page.limit ?? rows), after: page.next || undefined, complete: !page.hasMore };
}

function appendUnique(prev: Book[], more: Book[]): Book[] {
  const seen = new Set(prev.map(b => b.id));
  const fresh = more.filter(b => !seen.has(b.id) && (seen.add(b.id), true));
  return fresh.length ? [...prev, ...fresh] : prev;
}

export function useLibrary({
  starredIds, unstarredIds = NO_IDS, ratings,
  recentReads, setRecentReads,
  setReadChapters, setHighlights, setNotes,
  setSyncToast, setToast, pushUndo,
  setSelectedBook,
  onOpenReader, onOpenDetail, onCloseBook,
  onServerTweaks,
}: UseLibraryArgs) {
  const [booksRaw, setBooksRaw] = React.useState<Book[]>([]);
  const booksRawMap = React.useMemo(() => new Map(booksRaw.map(b => [b.id, b])), [booksRaw]);
  const [loading, setLoading] = React.useState(true);
  const [totalBooks, setTotalBooks] = React.useState(0);
  const pageWalkId = React.useRef(0);
  const [longOps, setLongOps] = React.useState<Record<string, any>>({});

  function startLongOp(id: string, kind: string, label: string) {
    setLongOps(p => ({ ...p, [id]: { id, kind, label, pct: 0.05, started: Date.now() } }));
  }
  function updateLongOp(id: string, patch: object) {
    setLongOps(p => p[id] ? ({ ...p, [id]: { ...p[id], ...patch } }) : p);
  }
  function endLongOp(id: string) {
    setLongOps(p => { const next = { ...p }; delete next[id]; return next; });
  }
  React.useEffect(() => {
    (window as any).__bcLongOps = { start: startLongOp, update: updateLongOp, end: endLongOp };
  }, []);

  function removeMissingBook(bookId: string) {
    if (!bookId) return;
    setBooksRaw(prev => prev.filter(b => b.id !== bookId));
    setSelectedBook((b: any) => b?.id === bookId ? null : b);
  }

  async function refreshLibrary() {
    setLoading(true);
    // Yield to the event loop so React can paint partial results (e.g. the
    // first setBooksRaw) before the next blocking phase. Was `tick(pct,label)`
    // that also fed a refreshProgress state -- that state had zero consumers,
    // removed 2026-09-06.
    const yieldPaint = () => new Promise<void>(r => setTimeout(r, 0));
    // No "Refreshing library" popup (removed 2026-10-15, user): the screens show their own
    // LoadingPrimitive while empty. Only the RESULT is toasted below -- success on a manual
    // refresh, and error / degraded on every refresh.
    try {
      await yieldPaint();
      // Highlights / notes the server has not accepted yet go first, so the state read below already contains them
      // (a no-op, and no request, while the outbox is empty). Whatever is still refused is laid over the list further down.
      if (loadOutbox().length) await flushOutbox().catch(() => null);
      // Start state restoration in parallel, but never let it block the first paint.
      const statePromise = apiFetchReaderState().catch(() => ({} as any));
      // The list kept on this device (first load only): shown at once, and kept without a download when the server's list
      // has not changed since (a ~100-byte version request decides). Offline, the kept list is all there is.
      const cached = booksRaw.length === 0 ? await loadLibraryCache() : null;
      if (cached) {
        setBooksRaw(cached.books);
        setTotalBooks(cached.total);
        setLoading(false);
      }
      const version = await apiFetchLibraryVersion();
      const sameVersion = !!cached && (version !== null ? version === cached.version : navigator.onLine === false);
      // A cache whose walk was cut short is only "current" once it is finished (below it goes on from where it stopped).
      const cacheIsCurrent = sameVersion && !!cached?.complete;
      let libraryPayload: any = null;
      let normalized: Book[];
      let total: number;
      let writer: LibraryCacheWriter | null = null;
      if (cacheIsCurrent && cached) {
        normalized = cached.books;
        total = cached.total;
      } else {
        const delta = cached?.complete && version ? await apiLoadLibraryDelta(cached) : null;
        if (delta) {
          // Only what changed came down; the rest of the list is the one already on the device.
          normalized = delta.books;
          total = delta.total;
          setBooksRaw(normalized);
          setTotalBooks(total);
          void saveLibraryCache(delta.version, total, normalized);
        } else if (cached && !cached.complete && sameVersion && version) {
          // The last walk of this very list was cut short: go on from its next offset instead of from the top.
          libraryPayload = await apiFetchLibrary(cached.nextOffset, LIBRARY_PAGE_ROWS, cached.after);
          const more = (libraryPayload.items || []).map((f: any) => normalizeBook(f));
          normalized = appendUnique(cached.books, more);
          total = Math.max(Number(libraryPayload.total ?? 0), cached.total, normalized.length);
          setBooksRaw(normalized);
          setTotalBooks(total);
          if (!libraryPayload.fallback) {
            writer = beginLibraryCache(version, cached.chunks);
            void writer.append(more, pageState(libraryPayload, more.length, total));
          }
        } else {
          // A refresh asks for as many rows as are already loaded (the server trims to its cap), so the list does not shrink
          // and regrow while the rest of the pages come in.
          libraryPayload = await apiFetchLibrary(0, Math.max(LIBRARY_PAGE_ROWS, booksRaw.length, cached?.books.length ?? 0));
          const files = libraryPayload.items || (Array.isArray(libraryPayload) ? libraryPayload : (libraryPayload.books || []));
          normalized = files.map((f: any) => normalizeBook(f));
          total = libraryPayload.total || normalized.length;
          setBooksRaw(normalized);
          setTotalBooks(total);
          if (version && !libraryPayload.fallback && normalized.length) {
            writer = beginLibraryCache(version);
            void writer.append(normalized, pageState(libraryPayload, normalized.length, total));
          }
        }
      }
      // The library is usable now; annotations/session state can merge afterward.
      setLoading(false);

      const state = await statePromise;
      await yieldPaint();
      const flat = flattenReaderState(state, normalized);
      // Merge, never replace: the server's list can be older than what this device just
      // read (the Worker only stores a browser's list since 2026-09-27), and replacing
      // put long-ago books back on top of "최근 읽은 순" / 이어 읽기.
      const mergedRecent = mergeRecentReadLists(loadRecentReads(), state.recentReads);
      if (mergedRecent.length) {
        setRecentReads(() => mergedRecent);
        saveRecentReads(mergedRecent);
      }
      if (state.tweaks && typeof state.tweaks === "object") {
        onServerTweaks?.(state.tweaks);
      }
      await yieldPaint();
      if (!cacheIsCurrent) {
        setBooksRaw(normalized);
        setTotalBooks(total);
      }
      setReadChapters(() => flat.read);
      // Never replace what this device wrote but the server refused (offline / not signed in): it would vanish here.
      const withUnsent = mergeOutbox(flat.highlights, flat.notes, loadOutbox());
      setHighlights(() => withUnsent.highlights);
      setNotes(() => withUnsent.notes);
      if (libraryPayload?.fallback) {
        const reason = libraryPayload.degraded_reason || "db_failed";
        setSyncToast({ type: 'error', label: "Library degraded — using file scan", sub: reason });
      }
      // A successful refresh says nothing (no "N books synced" toast, user 2026-10-15): the list updating is the
      // confirmation. Only a degraded or failed load is announced.
      await yieldPaint();
      // The walk of an older refresh stops; this one fetches whatever the first page did not cover.
      const walkId = ++pageWalkId.current;
      if (libraryPayload?.hasMore) void fetchRemainingPages(walkId, libraryPayload, normalized, writer);
    } catch (err: any) {
      console.warn("Library API unavailable:", err.message);
      setSyncToast({ type: 'error', label: "Library loading failed"});
      await yieldPaint();
    } finally {
      setLoading(false);
    }
  }

  // Back on screen: bring the list up to date (the PC may have synced while the app was in the background).
  function catchUpList() {
    void catchUpLibrary((books, total) => { setBooksRaw(books); setTotalBooks(total); }, refreshLibrary)
      .catch(e => console.warn("Library catch-up failed:", e?.message || e));
  }
  useResumeRefresh(catchUpList);

  // Fetch the pages after the first one, appending each as it arrives, until the server reports hasMore = false.
  // The next offset is the server's own (offset + limit of the page it answered): it may have trimmed the limit, and the
  // Worker drops unreadable rows from a page. An empty page ends the walk even if hasMore is still true.
  async function fetchRemainingPages(walkId: number, firstPage: any, firstRows: Book[], writer: LibraryCacheWriter | null) {
    let page = firstPage;
    let offset = Number(page.offset ?? 0) + Number(page.limit ?? firstRows.length);
    let loaded = firstRows;
    let total = Number(page.total ?? 0);
    try {
      while (page.hasMore) {
        page = await apiFetchLibrary(offset, LIBRARY_PAGE_ROWS, page.next);
        if (pageWalkId.current !== walkId) return;
        const items = (page.items || []).map((f: any) => normalizeBook(f));
        if (!items.length) return;
        loaded = appendUnique(loaded, items);
        setBooksRaw(prev => appendUnique(prev, items));
        total = Math.max(total, Number(page.total ?? 0));
        setTotalBooks(t => Math.max(t, Number(page.total ?? 0)));
        offset = Number(page.offset ?? offset) + Number(page.limit ?? items.length);
        // Each page is kept on the device as it arrives (the last one marks the list complete), so a visit cut short still
        // leaves most of the list and the next one goes on from there. A list that changed while it was walked carries the
        // older version, so the next launch finds a different one and loads again: never a stale hit.
        void writer?.append(items, { total: Math.max(total, loaded.length), nextOffset: offset, after: page.next || undefined, complete: !page.hasMore });
      }
    } catch {
      // silent — the rows already loaded stay; the next refresh walks again
    }
  }

  // One page of the metadata search plus the TOTAL number of matches ({ items, total }): the Search page walks the whole
  // match set with numbered pages instead of showing a capped first slice.
  async function fetchBooks(q: string, mode = 'all', limit = 500, offset = 0) {
    if (!q) return { items: [], total: 0 };
    const { items: files, total } = await apiSearchFiles(q, mode, limit, offset);
    const items = files.map((f: any) => {
      const id = f.id || f.name;
      const base = booksRawMap.get(id) || normalizeBook(f);
      return { ...base, starred: resolveStarred(base.id, base.starred, starredIds, unstarredIds), rating: ratings[base.id] ?? base.rating ?? 0 };
    });
    return { items, total };
  }

  // One page of the body-text search plus the total number of matching chapters ({ items, total }).
  async function fetchFulltext(q: string, limit = 50, mode: "all" | "body" = "all", offset = 0) {
    if (!q) return { items: [], total: 0 };
    const payload = await apiFetchFulltext(q, limit, mode, offset);
    const items = payload.items || [];
    return { items, total: Number(payload.total ?? items.length) };
  }

  async function hydrateBook(book: any): Promise<any> {
    if (book?.chapters?.length) return book;
    try {
      const { data } = await apiFetchBookDetail(book.id);
      const chapters = Array.isArray(data.chapters) ? data.chapters : [];
      if (!chapters.length && (book.chapterCount || data.book?.chapterCount || 0) > 0) {
        throw new Error("Book body is missing from the API response.");
      }
      const hydrated = {
        ...book, ...data.book,
        id: data.book.id || book.id,
        fileName: data.book.fileName || book.fileName,
        chapterCount: chapters.length,
        chapters,
        // data.book.progress is the raw backend shape ({pct, total, ...}),
        // not the plain-number form normalizeBook() already put on `book` —
        // spreading it in as-is turns `hydrated.progress` into an object,
        // which silently produces NaN in the chapterCount * progress math below.
        progress: data.book.progress?.pct ?? book.progress ?? 0,
        series: data.series ?? null,
      };
      setBooksRaw(prev => prev.map(b => b.id === book.id ? { ...b, ...hydrated } : b));
      return hydrated;
    } catch (err) {
      console.warn("Book body loading failed:", (err as Error).message);
      throw err;
    }
  }

  // Unlike hydrateBook(), this always re-fetches even if chapters are already
  // loaded — used after a recrawl to pull the freshly-collected content into
  // an already-open reader. Also updates selectedBook in place if it's the
  // book that was just recrawled, so the reader shows the new body live.
  async function refetchBook(bookId: string): Promise<any> {
    const { data } = await apiFetchBookDetail(bookId);
    const chapters = Array.isArray(data.chapters) ? data.chapters : [];
    const existing = booksRawMap.get(bookId);
    const refreshed = {
      ...(existing || {}), ...data.book,
      id: data.book.id || bookId,
      fileName: data.book.fileName || existing?.fileName,
      chapterCount: chapters.length,
      chapters,
      // See hydrateBook() above — data.book.progress is the raw {pct, total, ...}
      // backend shape, not the plain-number form normalizeBook() already put on `existing`.
      progress: data.book.progress?.pct ?? existing?.progress ?? 0,
      series: data.series ?? null,
    };
    setBooksRaw(prev => prev.map(b => b.id === bookId ? { ...b, ...refreshed } : b));
    setSelectedBook((prev: any) => prev?.id === bookId ? refreshed : prev);
    return refreshed;
  }

  async function openBook(book: any, jumpToReader?: boolean) {
    try {
      const hydrated = await hydrateBook(book);
      const isThread = hydrated.sourceType === 'twitter_thread' || hydrated.content_type === 'thread';
      if (jumpToReader || isThread) {
        let startIdx = 0;
        if (!isThread) {
          try {
            const saved = JSON.parse(localStorage.getItem("bc_lastread") || "{}");
            startIdx = typeof saved[hydrated.id] === "number"
              ? Math.min(saved[hydrated.id], (hydrated.chapterCount || 1) - 1)
              : hydrated.chapterCount > 0 ? Math.min(Math.round(hydrated.chapterCount * hydrated.progress), hydrated.chapterCount - 1) : 0;
          } catch {
            startIdx = hydrated.chapterCount > 0 ? Math.min(Math.round(hydrated.chapterCount * hydrated.progress), hydrated.chapterCount - 1) : 0;
          }
        }
        onOpenReader(hydrated, startIdx);
        const entry = recentReadEntry(hydrated, startIdx);
        const nextReads = mergeRecentRead(recentReads, entry);
        saveRecentReads(nextReads);
        setRecentReads(() => nextReads);
      } else {
        onOpenDetail(hydrated);
      }
    } catch (err: any) {
      console.error(err);
      if (err.notFound) removeMissingBook(err.bookId || book.id);
      setToast(err.notFound
        ? ("Book not found — refresh your library")
        : getOfflineState().offline
          ? ("Not saved for offline reading")
          : err.offline
          ? ("Content requires the local app (start app.py)")
          : ("Could not open this book."));
    }
  }

  // `focus`: a saved highlight to bring into view (Notes > Open in reader); omitted = open at the chapter's top.
  async function openReader(book: any, idx?: number, focus?: HighlightFocus | null) {
    try {
      const hydrated = await hydrateBook(book);
      onOpenReader(hydrated, idx || 0, focus ?? null);
      const entry = recentReadEntry(hydrated, idx || 0);
      const nextReads = mergeRecentRead(recentReads, entry);
      saveRecentReads(nextReads);
      setRecentReads(() => nextReads);
      apiSaveProgress(hydrated.id, idx || 0);
    } catch (err: any) {
      console.error(err);
      if (err.notFound) removeMissingBook(err.bookId || book.id);
      setToast(err.notFound
        ? ("Book not found — refresh your library")
        : getOfflineState().offline
          ? ("Not saved for offline reading")
          : err.offline
          ? ("Content requires the local app (start app.py)")
          : ("Could not open reader."));
    }
  }

  function recomputeSeriesTitle(title: string, subtitle?: string) {
    const trimmedTitle = String(title || "").trim();
    const trimmedSubtitle = String(subtitle || "").trim();
    if (!trimmedTitle) return "";
    if (trimmedSubtitle && trimmedTitle.endsWith(` ${trimmedSubtitle}`)) {
      return trimmedTitle.slice(0, -(trimmedSubtitle.length + 1)).trim();
    }
    return trimmedTitle;
  }

  // Full-shape sibling of the (now-removed) narrow handleMetaUpdate --
  // BookEditPage's onChanged patch carries every metadata field (subtitle/
  // fandom/pairing/adult/date/view_count/source/memo), not just
  // author/title/tags, so the Library list and selectedBook need to absorb
  // all of it or they go stale exactly the way BookPanel's own detail did
  // before that fix (devlogs/DEVLOG-2026-08.md, 2026-08-24 12:18:43
  // session) -- same bug class, same fix shape, different screen.
  function handleFullMetaUpdate(patch: any) {
    if (!patch?.id) return;
    const existing = booksRawMap.get(patch.id);
    const merged = { ...patch };
    if (existing && (patch.title !== undefined || patch.subtitle !== undefined)) {
      merged.series_title = recomputeSeriesTitle(
        patch.title ?? existing.title,
        patch.subtitle ?? existing.subtitle,
      );
    }
    setBooksRaw(prev => prev.map(b => b.id === patch.id ? { ...b, ...merged } : b));
    setSelectedBook((b: any) => b?.id === patch.id ? { ...b, ...merged } : b);
  }

  // Chapter navigation inside an already-open reader never re-runs
  // hydrateBook() (it early-returns once chapters are cached), so without
  // this, `booksRaw`'s progress/lastRead go stale the moment a book is
  // opened -- the Home screen's "이어읽기" hero card (sorted by lastRead,
  // shows progress) would keep showing whatever chapter the book was on at
  // first open, never the chapter actually being read. Called from the
  // chapter-change effect alongside the existing localStorage/server saves.
  function updateReadProgress(bookId: string, progress: number, lastRead: string) {
    const patch = (b: any) => b.id !== bookId ? b : { ...b, progress, lastRead };
    setBooksRaw(prev => prev.map(patch));
    setSelectedBook((b: any) => b?.id === bookId ? patch(b) : b);
  }

  function handleChapterUpdate(bookId: string, nextBook: any, nextChapter: any) {
    const merge = (b: any) => {
      const chapters = [...(b.chapters || [])];
      if (nextChapter && Number.isInteger(nextChapter.index)) {
        chapters[nextChapter.index] = nextChapter;
      }
      return {
        ...b, ...nextBook,
        id: nextBook?.id || b.id, fileName: nextBook?.fileName || b.fileName,
        chapters: chapters.length ? chapters : b.chapters,
        adult: Boolean(nextBook?.adult),
        chapterAdult: nextBook?.chapterAdult || b.chapterAdult,
      };
    };
    setBooksRaw(prev => prev.map(b => b.id === bookId ? merge(b) : b));
    setSelectedBook((b: any) => b?.id === bookId ? merge(b) : b);
  }

  async function deleteChapter(bookId: string, chapterIdx: number) {
    try {
      const data = await apiTrashChapter(bookId, chapterIdx);
      if (!data.ok) throw new Error(data.error || "failed");
      if (data.queued) return false;     // not deleted yet: the PC applies it later (toast already shown)
      if (data.book_deleted) {
        setBooksRaw(prev => prev.filter(b => b.id !== bookId));
        onCloseBook();
        setToast("Deleted");
        return true;
      }
      const filterIdx = (_: any, i: number) => i !== chapterIdx;
      const patchBook = (b: any) => b.id !== bookId ? b : {
        ...b,
        chapterCount: data.remaining,
        chapters: (b.chapters || []).filter(filterIdx),
        chapterChars: Array.isArray(b.chapterChars) ? b.chapterChars.filter(filterIdx) : b.chapterChars,
        chapterImages: Array.isArray(b.chapterImages) ? b.chapterImages.filter(filterIdx) : b.chapterImages,
        chapterAdult: Array.isArray(b.chapterAdult) ? b.chapterAdult.filter(filterIdx) : b.chapterAdult,
      };
      setBooksRaw(prev => prev.map(patchBook));
      setSelectedBook((b: any) => b?.id === bookId ? patchBook(b) : b);
      setToast(`Chapter removed (${data.remaining} left)`);
      return true;
    } catch {
      setToast("Chapter delete failed");
      return false;
    }
  }

  // Unlike deleteChapter(), which patches the chapters array locally, a
  // deleted tweet just goes through refetchBook() -- the merged thread body
  // (dividers, tweet count, everything) is non-trivial to patch by hand
  // client-side, and refetchBook() already exists for the recrawl-refresh
  // flow, so this reuses it instead of adding a second local-patch path.
  async function deleteTweet(bookId: string, tweetIdx: number) {
    try {
      const data = await apiDeleteTweet(bookId, tweetIdx);
      if (!data.ok) throw new Error(data.error || "failed");
      if (data.queued) return false;
      await refetchBook(bookId);
      catchUpList();                      // the list card's preview comes from the first tweet, which may be the deleted one
      setToast(`Deleted (${data.remaining} left)`);
      return true;
    } catch {
      setToast("Delete failed");
      return false;
    }
  }

  function dropAnnotations(ids: string[]) {
    setHighlights(prev => withoutBooks(ids, prev, []).highlights);
    setNotes(prev => withoutBooks(ids, {}, prev).notes);
  }

  async function deleteBook(bookId: string) {
    const removed = booksRaw.find(b => b.id === bookId);
    setBooksRaw(prev => prev.filter(b => b.id !== bookId));
    onCloseBook();
    try {
      const res = await apiTrashBook(bookId);
      if (res.status === 404) {
        setToast("Already deleted");
        return;
      }
      if (res.status === 202) {            // queued, not deleted: put the book back
        if (removed) setBooksRaw(prev => appendUnique(prev, [removed]));
        return;
      }
      const data = await res.json();
      if (!data.ok) throw new Error(data.error || "failed");
      dropAnnotations([bookId]);
      setToast(data.annotations > 0 ? `Trashed with ${data.annotations} highlights/notes` : "Moved to trash");
    } catch {
      if (removed) setBooksRaw(prev => appendUnique(prev, [removed]));
      setToast("Delete failed");
    }
  }

  async function bulkDelete(ids: string[]) {
    const removed = booksRaw.filter(b => ids.includes(b.id));
    setBooksRaw(prev => prev.filter(b => !ids.includes(b.id)));
    setToast(`${ids.length} item${ids.length > 1 ? "s" : ""} moved to trash`);
    pushUndo({
      label: `delete ${ids.length}`,
      undo: () => setBooksRaw(prev => appendUnique(prev, removed))
    });
    try {
      const settled = await Promise.allSettled(ids.map(id =>
        apiTrashBook(id).then(r => r.status === 404 ? null : r.json()).then(d => (d?.ok ? id : null))
      ));
      dropAnnotations(settled.flatMap(s => (s.status === "fulfilled" && s.value ? [s.value] : [])));
    } catch (e) { console.error(e); }
  }

  return {
    booksRaw, setBooksRaw,
    loading, totalBooks,
    longOps,
    refreshLibrary,
    fetchBooks, fetchFulltext,
    hydrateBook, refetchBook, openBook, openReader,
    handleFullMetaUpdate, handleChapterUpdate, updateReadProgress,
    deleteChapter, deleteTweet, deleteBook, bulkDelete,
  };
}
