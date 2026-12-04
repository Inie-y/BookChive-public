import { useSearchHint } from "./hooks/useSearchHint";
import { IconSearch, IconClose } from "./icons"
import React from "react"
import { displayTitle, progressFromRead, recentReadEntry, mergeRecentRead, saveRecentReads } from "./utils"
import { useTweaks } from "./hooks/useTweaks"
import { useIsDesktop } from "./hooks/useIsDesktop"
import { useRecentReads } from "./hooks/useRecentReads"
import { useAnnotations } from "./hooks/useAnnotations"
import { useLibrary } from "./hooks/useLibrary"
import { seriesNeighborsFor } from "./screens/reader/shared/seriesChapterResolver"
import { appBridge } from "./data/nativeSpeech"
import { PullToRefresh } from "./components/PullToRefresh"
import { authorKeyOf } from "./authorIdentity"
import { useOpQueuedToast } from "./hooks/useOpQueuedToast"
import { OfflineBar } from "./components/OfflineBar"
import { BottomNav, hasBottomNav } from "./components/BottomNav"
import { useAppBars } from "./hooks/useAppBars"
import { useBackLayer } from "./data/backLayers"
import { highlightExcerptByBook } from "./data/highlightExcerpt"
import { seriesIdsOf } from "./data/seriesIds"
import { resolveStarred } from "./data/starredState"
import { useBookComments } from "./hooks/useBookComments"
import { clearRecentSearches, loadRecentSearches } from "./data/recentSearches"
import { libraryUrlWithPage, readLibraryPage } from "./data/libraryPageUrl"
import type { HighlightFocus } from "./data/highlightFocus"
import { annotationCountOf } from "./data/annotationScope"
import { useBroadcastRefresh } from "./hooks/useBroadcastRefresh"
import { AppBreadcrumb, type BreadcrumbItem } from "./components/AppNav"
import { AppHeader } from "./components/AppHeader"
import { ScrollTabs } from "./components/ScrollTabs"
import { LIBRARY_KINDS } from "./data/libraryKinds"
import { SyncToast } from "./components/SyncToast"
import { shortToast } from "./data/toastText"
import { LongOpChip } from "./components/LongOpChip"
import { TrashSheet } from "./components/LibrarySheets"
import { setCssVars } from "./dom-vars"
import { setUnauthorizedHandler } from "./api"
import type { Book } from "./types"
import { applyAdultImagesMode } from "./adultImages"
import { applyAutoplayGifs } from "./autoplayGifs"

const AdminScreen      = React.lazy(() => import("./screens/admin").then(m => ({ default: m.AdminScreen })))
const LibraryScreen    = React.lazy(() => import("./screens/library").then(m => ({ default: m.LibraryScreen })))
const BookDetailScreen = React.lazy(() => import("./screens/library").then(m => ({ default: m.BookDetailScreen })))
const BookEditPage     = React.lazy(() => import("./components/BookEditPage").then(m => ({ default: m.BookEditPage })))
const AuthorScreen     = React.lazy(() => import("./screens/library").then(m => ({ default: m.AuthorScreen })))
const ReaderScreen     = React.lazy(() => import("./screens/reader").then(m => ({ default: m.ReaderScreen })))
const NotesScreen      = React.lazy(() => import("./screens/notes").then(m => ({ default: m.NotesScreen })))
const SearchScreen     = React.lazy(() => import("./screens/panels").then(m => ({ default: m.SearchScreen })))
const SettingsScreen   = React.lazy(() => import("./screens/panels").then(m => ({ default: m.SettingsScreen })))

const SCREEN_PATHS: Record<string, string> = {
  library: "/library",
  author: "/library/author",
  detail: "/library/book",
  edit: "/library/edit",
  reader: "/library/read",
  notes: "/notes",
  management: "/management",
  search: "/search",
}

export function screenFromPath(pathname: string) {
  if (pathname.startsWith("/management") || pathname.startsWith("/admin") || pathname.startsWith("/settings")) return "management"
  if (pathname.startsWith("/notes")) return "notes"
  if (pathname.startsWith("/search")) return "search"
  return "library"
}

// Pulled out as a pure function so the deep-link bootstrap effect below
// (App's own useEffect) can stay a one-liner, and so this parsing has an
// isolated answer sheet without needing to render the whole App tree.
export function deepLinkBookIdFromSearch(search: string): string | null {
  return new URLSearchParams(search).get("id")
}

function pathForScreen(screen: string) {
  return SCREEN_PATHS[screen] ?? "/library"
}

// Position of the current history entry among the ones THIS app pushed (0 = the tab's first entry). Stored in
// history.state next to `screen`; see goBack().
function historyIdx(): number {
  const idx = Number(window.history.state?.idx);
  return Number.isInteger(idx) && idx > 0 ? idx : 0;
}

const DEFAULT_TWEAKS = /*EDITMODE-BEGIN*/{
  "theme": "light",
  "accent": "#0066cc",
  "showHero": true,
  "pageMode": "scroll",
  "readerFont": "gothic",
  "lang": "en",
  "sortKey": "recent",
  "density": "comfortable",
  "autoDark": false,
  "activeCategory": "All",
  "ratingFilter": "all",
  "readerPad": 32,
  // Matched to Postype's own reader spec (user request, 2026-09-04):
  // paragraph gap ~1em (was 0.5em, half the requested 16-20px range),
  // line-height 1.8 (was 1.78, rounded to the exact spec value), letter-
  // spacing -0.02em (was 0, no tracking at all). These are the DEFAULT
  // for a user who's never touched the reader-settings sliders -- an
  // existing saved preference in someone's own tweaks storage is
  // untouched by this change, same as MOBILE_READER_PAD_DEFAULT below
  // never overriding an already-saved value.
  "readerParaGap": 1,
  "readerLineHeight": 1.8,
  "readerLetterSpacing": -0.02,
  "readerAlign": "left",
  "fontScale": 1,
  // Adult works' images: "cover" | "hide" | "show" (design/adultImages.ts; Settings > Reading > Adult images)
  "adultImages": "cover",
  // GIFs and clips play once when they scroll into view: "on" | "off" (design/autoplayGifs.ts; Settings > Reading > Autoplay GIFs)
  "autoplayGifs": "on",
  // Search page "Recent" list: "on" saves the last searches in this browser, "off" saves nothing and clears the list
  // (Settings > Search > Search history).
  "saveSearchHistory": "on"
}/*EDITMODE-END*/;

// First-load-only default for narrow viewports -- instead of the 32px
// desktop default, which read as too wide on phones. Never overrides a
// value the user already saved (see useTweaks' mobileDefaults param).
// History: 32 (original) -> 20 on 2026-08-07 -> 16 on 2026-08-21 -> 8 on
// 2026-09-04 (user request: side whitespace still too wide; matched
// --pad-xs, exactly half of 16) -> 12 same day, minutes later, after the
// user tried 8 live and asked for "x1.5" (8 * 1.5 = 12, matches the
// --pad-sm token -- 8 read as too tight once actually deployed). Every
// one of those transitions also needs a STALE_DEFAULT_MIGRATIONS entry
// in useTweaks.ts -- this constant alone only helps first-time loads.
const MOBILE_READER_PAD_DEFAULT = 12;

export function App({ initialScreen = "library" }: { initialScreen?: string }) {
  const [tweaks, setTweak, applyServerTweaks] = useTweaks(DEFAULT_TWEAKS, { readerPad: MOBILE_READER_PAD_DEFAULT });
  const isDesktop = useIsDesktop();

  // --- auth gate ---
  const [needsLogin, setNeedsLogin] = React.useState(false);

  // --- top-nav search/add toggle panel --------------------------------------
  // Third shape for this UI in one session (see git history / DEVLOG
  // 2026-07-30 sessions 18:54→22:38 for the earlier two): full-viewport
  // overlay, then a bottom-sheet modal over the screen -- user rejected the
  // modal ("지금 중앙에 뜨는 형태... 버리고") and asked for a toggle-style
  // dropdown docked directly under the top inline search bar instead, back
  // in normal document flow (not floating over content). This is a rough
  // framework per that request -- drag-resize and the fade-close timer from
  // the bottom-sheet version are deliberately left out for now, add back
  // only if this base direction is confirmed. `headerMode` is mutually
  // exclusive by construction (one piece of state, not two booleans), so
  // opening one always replaces the other instead of needing to track both.
  const [headerMode, setHeaderMode] = React.useState<"idle" | "search">("idle");
  const [breadcrumbOpen, setBreadcrumbOpen] = React.useState(false);
  const [searchQuery, setSearchQuery] = React.useState("");
  // Which scope tab the search opens on ("tags" when it was opened from a tag chip); read once when a SearchScreen mounts.
  const [searchScope, setSearchScope] = React.useState("all");
  const inlineSearchRef = React.useRef<HTMLInputElement>(null);
  const navHeaderRef = React.useRef<HTMLElement>(null);
  // the book whose page was opened from Notes: that page shows all its highlights (others show the first three)
  const [notesEntryId, setNotesEntryId] = React.useState<string | null>(null);
  const navPanelRef = React.useRef<HTMLDivElement>(null);

  function closePanel() {
    setHeaderMode("idle");
    setSearchQuery("");
  }

  // A phone gets the whole search page; the header search bar + dropdown is for wider screens.
  // The query and scope are set AFTER go(): go() runs closePanel(), which blanks both, so setting them first lost the tag.
  function openSearch(initialQ: string = "", scope: string = "all") {
    if (isDesktop) { setHeaderMode("search"); }
    else {
      setHeaderMode("idle");
      if (screen !== "search") go("search", "push");
    }
    setSearchQuery(initialQ);
    setSearchScope(scope);
  }
  function closeSearch() { closePanel(); }
  useBackLayer(closeSearch, headerMode !== "idle");

  // Autofocus the inline input whenever it mounts.
  React.useEffect(() => {
    if (headerMode === "search") inlineSearchRef.current?.focus();
  }, [headerMode]);

  // Escape or a click outside the header+panel toggles it closed -- there's
  // real page content behind/below the panel (not a modal backdrop), so
  // "outside" is meaningful here.
  React.useEffect(() => {
    if (headerMode === "idle") return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") closePanel();
    }
    function onMouseDown(e: MouseEvent) {
      const target = e.target as Node;
      const inHeader = navHeaderRef.current?.contains(target);
      const inPanel = navPanelRef.current?.contains(target);
      // a result's "..." sheet is a Portal on <body>: a press inside it is not "outside" the search
      const inSheet = (target as Element).closest?.(".sheet");
      if (!inHeader && !inPanel && !inSheet) closePanel();
    }
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("mousedown", onMouseDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("mousedown", onMouseDown);
    };
  }, [headerMode]);

  // Shadow-on-scroll for any remaining .page-bar headers (Author/BookDetail's
  // PageBar, Search's full-page PageBar) -- AppHeader (design/components/
  // AppHeader.tsx) now manages its own hide/scrolled state internally for
  // every screen that mounts it (Library-family here, Reader/ThreadReader
  // via their own instance), so this effect only needs to cover the
  // non-AppHeader bars left over.
  React.useEffect(() => {
    function onScroll() {
      const top = window.scrollY;
      try {
        const bars = document.querySelectorAll<HTMLElement>('.page-bar');
        bars.forEach(b => {
          if (top > 0) b.classList.add('page-bar--scrolled');
          else b.classList.remove('page-bar--scrolled');
        });
      } catch {}
    }
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
    return () => window.removeEventListener("scroll", onScroll);
  }, []);
  React.useEffect(() => {
    setUnauthorizedHandler(() => setNeedsLogin(true));
  }, []);

  // --- navigation state ---
  const [screen, setScreen] = React.useState(initialScreen);
  const [navDir, setNavDir] = React.useState<"push" | "pop" | null>(null);
  // Where "back" from the reader should return to — whichever screen we were
  // on right before jumping in (library/detail/author). Library card clicks
  // now jump straight into the reader (skipping "detail"), so a hardcoded
  // "detail" target here would land back-navigation on a page the user never
  // visited.
  const [readerBackTarget, setReaderBackTarget] = React.useState<string>("library");
  // The Library URL the user last stood on (/library?page=5). The reader / detail / author breadcrumbs all go back to
  // the Library with a plain go("library"), which would push a bare "/library" = page 1; this is what it pushes instead.
  const lastLibraryUrl = React.useRef("/library");
  // Bumped by the header's Library button: the list (if it is already showing) drops back to page 1.
  const [libraryHomeTick, setLibraryHomeTick] = React.useState(0);
  function go(target: string, dir: "push" | "pop" = "push", updateHistory = true, libraryPageOne = false) {
    const { pathname, search } = window.location;
    if (libraryPageOne) lastLibraryUrl.current = "/library";
    else if (pathname === pathForScreen("library")) lastLibraryUrl.current = libraryUrlWithPage(pathname, "", readLibraryPage(search));
    setNavDir(dir);
    setScreen(target);
    closePanel();
    setBreadcrumbOpen(false);
    if (updateHistory) {
      const nextPath = pathForScreen(target);
      if (pathname !== nextPath) {
        const nextUrl = target === "library" ? lastLibraryUrl.current : nextPath;
        window.history.pushState({ screen: target, idx: historyIdx() + 1 }, "", nextUrl);
      }
    }
  }

  // In-app "back" button: when this app pushed an entry (idx > 0) go back through the REAL history, so the entry we
  // return to is the one that was there, instead of stacking a new one (what go(..., "pop") does). idx 0 = first
  // entry of this tab (deep link, new tab): nothing of ours to go back to, so fall back to the target screen.
  function goBack(fallback: string) {
    if (historyIdx() > 0) window.history.back();
    else go(fallback, "pop");
  }

  React.useEffect(() => {
    // Keep ?page= / ?id= on first load; the entry's idx survives a refresh, so "back" still works after one.
    const canonical = pathForScreen(screenFromPath(window.location.pathname));
    window.history.replaceState({ screen, idx: historyIdx() }, "", canonical + window.location.search);
    function onPopState(e: PopStateEvent) {
      const saved: string | undefined = e.state?.screen;
      const needsBook = saved === "detail" || saved === "reader" || saved === "edit";
      const ok = saved && saved in SCREEN_PATHS
        && (!needsBook || restorableRef.current.book)
        && (saved !== "author" || restorableRef.current.author);
      go(ok ? saved! : screenFromPath(window.location.pathname), "pop", false);
    }
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const [selectedBook, setSelectedBook] = React.useState<Book | null>(null);
  const [chapterIndex, setChapterIndex] = React.useState(0);
  // Highlight the reader should scroll to on open (Notes > Open in reader); the reader clears it once it jumped.
  const [readerFocus, setReaderFocus] = React.useState<HighlightFocus | null>(null);
  // name = what the header/breadcrumb shows; key = which author it really is
  // (several different authors can share one name -- see authorIdentity.ts).
  const [authorView, setAuthorView] = React.useState<{ name: string; key: string } | null>(null);
  const openAuthor = (name: string, book?: any) => {
    setAuthorView({ name, key: authorKeyOf(book || { author: name }) });
    go("author", "push");
  };
  // What popstate may restore: detail / reader / edit / author need the data they were showing, which only exists in
  // this tab's memory -- a refreshed tab has none, so those entries fall back to the screen the path names. A ref,
  // because the popstate listener is registered once and would otherwise read the first render's values.
  const restorableRef = React.useRef({ book: false, author: false });
  restorableRef.current = { book: !!selectedBook, author: !!authorView };

  // --- UI state ---
  // fontScale lives in tweaks (persisted -- see DEVLOG [Reader Settings P0])
  // rather than its own useState; kept as separate local names since every
  // reader/settings screen already receives fontScale/setFontScale as a pair,
  // some of them via functional updaters (setFontScale(s => s + 0.08)).
  const fontScale = tweaks.fontScale ?? 1;
  const setFontScale = React.useCallback((v: number | ((prev: number) => number)) => {
    const next = typeof v === "function" ? (v as (prev: number) => number)(tweaks.fontScale ?? 1) : v;
    setTweak("fontScale", next);
  }, [setTweak, tweaks.fontScale]);
  const [toast, setToast] = React.useState<string | null>(null);
  const [trashOpen, setTrashOpen] = React.useState(false);
  const [trashCount, setTrashCount] = React.useState(0);
  React.useEffect(() => {
    fetch('/api/trash').then(r => r.json()).then(d => setTrashCount(d.total || 0)).catch(() => {});
  }, []);
  const [syncToast, setSyncToast] = React.useState<any>(null);

  React.useEffect(() => {
    if (!toast) return;
    // The pill is shortened (data/toastText.ts); keep the full text where a phone user cannot hover for the tooltip.
    if (shortToast(toast) !== toast) console.info("[toast]", toast);
    const tm = setTimeout(() => setToast(null), 3200);
    return () => clearTimeout(tm);
  }, [toast]);

  React.useEffect(() => {
    if (!syncToast || syncToast.type !== 'success') return;
    const id = setTimeout(() => setSyncToast(null), 3000);
    return () => clearTimeout(id);
  }, [syncToast]);

  // --- hooks ---
  const { recentReads, setRecentReads } = useRecentReads();
  const recentReadsRef = React.useRef(recentReads);
  React.useEffect(() => { recentReadsRef.current = recentReads; }, [recentReads]);

  const ann = useAnnotations({ setToast });
  useOpQueuedToast(setToast, screen === "management");
  useAppBars(screen === "reader");

  const lib = useLibrary({
    starredIds: ann.starredIds,
    unstarredIds: ann.unstarredIds,
    ratings: ann.ratings,
    recentReads,
    setRecentReads,
    setReadChapters: ann.setReadChapters,
    setHighlights: ann.setHighlights,
    setNotes: ann.setNotes,
    setSyncToast,
    setToast,
    pushUndo: ann.pushUndo,
    setSelectedBook,
    onServerTweaks: applyServerTweaks,
    onOpenReader: (book, idx, focus) => {
      setSelectedBook(book);
      setChapterIndex(idx);
      setReaderFocus(focus ?? null);
      if (screen !== "reader") setReaderBackTarget(screen);
      go("reader", "push");
    },
    onOpenDetail: (book) => { setSelectedBook(book); go("detail", "push"); },
    onCloseBook: () => { setSelectedBook(null); go("library", "pop"); },
  });

  // Trigger initial load
  React.useEffect(() => { lib.refreshLibrary(); }, []);

  // Deep-link bootstrap: a cold load at /library/book?id=<file_id> opens
  // straight to that book -- reuses openBook() as-is (hydrate + detail nav
  // already handled there) rather than adding a second fetch/nav path, so
  // this stays a one-effect addition. Currently the only producer of such a
  // link is the extension's "이미 추출된 파일입니다" notice
  // (chrome.tabs.create), see devlogs/TODO.md's extension feature entry.
  // Minimal-slice tradeoff, accepted: initialScreen still resolves to
  // "library" for this path (screenFromPath() has no id-aware branch), so
  // there's a brief library-list flash before openBook's own go("detail")
  // lands -- not worth a second router concept for a first version. A
  // missing/bad id surfaces via openBook's existing catch (같은 "책을 열 수
  // 없음"/"삭제된 책입니다" toast + fall back to library), not a crash.
  React.useEffect(() => {
    const id = deepLinkBookIdFromSearch(window.location.search);
    if (id) lib.openBook({ id }, false);
  }, []);

  // Listen for admin save broadcasts → refresh book list
  useBroadcastRefresh(lib.refreshLibrary);

  // Save last-read position when chapter changes in reader
  React.useEffect(() => {
    if (screen !== "reader" || !selectedBook) return;
    try {
      const saved = JSON.parse(localStorage.getItem("bc_lastread") || "{}");
      saved[selectedBook.id] = chapterIndex;
      localStorage.setItem("bc_lastread", JSON.stringify(saved));
    } catch {}
    const entry = recentReadEntry(selectedBook, chapterIndex);
    const nextReads = mergeRecentRead(recentReadsRef.current, entry);
    saveRecentReads(nextReads);
    setRecentReads(() => nextReads);
    // Keep the Home screen's "이어읽기" hero (sorted/shown from booksRaw) live
    // while reading -- hydrateBook() only sets progress once per session.
    if (entry) lib.updateReadProgress(selectedBook.id, entry.progress, entry.last_read_at);
    // Debounce server POST — avoids hammering on rapid chapter navigation
    const tm = setTimeout(() => {
      fetch("/reader/api/state", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          current: { book_id: selectedBook.id, chapter: chapterIndex },
          recentReads: nextReads
        })
      }).catch(() => {});
    }, 500);
    return () => clearTimeout(tm);
  }, [screen, selectedBook?.id, chapterIndex]);

  // Apply theme
  React.useEffect(() => {
    let effective = tweaks.theme;
    if (tweaks.autoDark) {
      const hour = new Date().getHours();
      effective = (hour >= 18 || hour < 6) ? "dark" : "light";
    }
    document.documentElement.dataset.theme = effective;
    setCssVars(document.documentElement, { "--accent": tweaks.accent });
    document.documentElement.dataset.density = tweaks.density;
    document.documentElement.dataset.readerFont = tweaks.readerFont || "gothic";
    applyAdultImagesMode(tweaks.adultImages);
    applyAutoplayGifs(tweaks.autoplayGifs);
    document.documentElement.dataset.lang = "en";
    if (!tweaks.autoDark) return;
    const id = setInterval(() => {
      const hr = new Date().getHours();
      const next = (hr >= 18 || hr < 6) ? "dark" : "light";
      if (document.documentElement.dataset.theme !== next) document.documentElement.dataset.theme = next;
    }, 60 * 1000);
    return () => clearInterval(id);
  }, [tweaks.theme, tweaks.accent, tweaks.density, tweaks.readerFont, tweaks.autoDark, tweaks.adultImages, tweaks.autoplayGifs]);

  React.useEffect(() => {
    const root = document.documentElement;
    const standaloneQuery = window.matchMedia("(display-mode: standalone)");
    const applyAppMode = () => {
      const standalone = standaloneQuery.matches || (navigator as any).standalone === true;
      root.dataset.appMode = standalone ? "standalone" : "browser";
      if (appBridge()) root.dataset.nativeApp = "1";             // the Android app (its WebView is not "standalone")
    };
    applyAppMode();
    standaloneQuery.addEventListener("change", applyAppMode);
    return () => {
      standaloneQuery.removeEventListener("change", applyAppMode);
    };
  }, []);

  // Library-card excerpt: the reader's own newest highlight beats the static
  // "chapter 1 opening" backend excerpt (user decision 2026-10-12). Threads
  // and image books keep their own quote/strip.
  const highlightExcerpts = React.useMemo(() => highlightExcerptByBook(ann.highlights as any), [ann.highlights]);

  const annotationsOf = React.useCallback((ids: string[]) => annotationCountOf(ids, ann.highlights, ann.notes), [ann.highlights, ann.notes]);

  // Derived book list with merged overlay state
  const books = React.useMemo(() => lib.booksRaw.map(b => {
    const recent = recentReads.find(r => r.book_id === b.id);
    const ownExcerpt = b.contentKind === "thread" || b.contentKind === "image" ? undefined : highlightExcerpts.get(b.id);
    return {
      ...b,
      excerpt: ownExcerpt ?? b.excerpt,
      starred: resolveStarred(b.id, b.starred, ann.starredIds, ann.unstarredIds),
      rating: ann.ratings[b.id] ?? b.rating ?? 0,
      lastRead: recent?.last_read_at || b.lastRead,
      progress: progressFromRead(b.id, b.chapterCount, ann.readChapters) || recent?.progress || b.progress || 0
    };
  }), [lib.booksRaw, ann.starredIds, ann.unstarredIds, ann.ratings, ann.readChapters, recentReads, highlightExcerpts]);
  const searchHint = useSearchHint(books);
  // A Notes card opens the book's own page (a thread too: the reader is one press away from there).
  const openFromNotes = React.useCallback(async (book: any) => {
    if (!book) return;
    try {
      const hydrated = await lib.hydrateBook(book);
      setNotesEntryId(hydrated.id);
      setSelectedBook(hydrated);
      go("detail", "push");
    } catch { /* the book could not be loaded: stay on Notes */ }
  }, [lib.hydrateBook]);
  // anywhere but a book page (or what opens from it) forgets that the page came from Notes
  React.useEffect(() => {
    if (!["detail", "reader", "edit", "notes"].includes(screen)) setNotesEntryId(null);
  }, [screen]);

  // Rate a book = rate its whole series (a one-shot is a series of one): every loaded file of the series shows the new
  // value at once, and a single request goes out -- the server writes all members.
  const rateBook = React.useCallback((bookId: string, value: number) => {
    ann.setBookRating(bookId, value, seriesIdsOf(lib.booksRaw, bookId));
  }, [lib.booksRaw, ann.setBookRating]);
  // Star / unstar what the list SHOWS: the toggle must start from the displayed state (a book the server starred is in no
  // local set), so it is read from the merged list here. A book not in the list (never the case once every page is loaded)
  // falls back to this device's own set inside the hook.
  const toggleStarred = React.useCallback((bookId: string) => {
    ann.toggleStarred(bookId, books.find(b => b.id === bookId)?.starred);
  }, [books, ann.toggleStarred]);
  // Settings > Search > Search history: switching it off also clears what was saved (nothing is kept "just in case").
  const setSearchHistory = React.useCallback((value: string) => {
    if (value === "off") clearRecentSearches();
    setTweak("saveSearchHistory", value);
  }, [setTweak]);
  // The comments (한줄평) are series-wide too, and a series holds a LIST of them: the list rides on every library row
  // (`book.comments`), saving it shows the new list on every file of the series at once and sends one request.
  const setComments = useBookComments({
    booksRaw: lib.booksRaw, setBooksRaw: lib.setBooksRaw, setSelectedBook, setToast,
  });

  // Edit ONE file of the series the detail page shows (its "..." menu): select that file, then open the edit page.
  const editBookFile = React.useCallback(async (book: any) => {
    try {
      if (book.id !== selectedBook?.id) setSelectedBook(await lib.hydrateBook(book));
      go("edit", "push");
    } catch (err) {
      console.error(err);
      setToast("Could not open this file.");
    }
  }, [selectedBook?.id, lib.hydrateBook]);

  // selectedBook holds hydrated chapters; fresh books entry has up-to-date reactive fields
  const activeBook = React.useMemo(() => {
    if (!selectedBook) return null;
    const fresh = books.find(b => b.id === selectedBook.id);
    if (!fresh) return selectedBook;
    return { ...selectedBook, starred: fresh.starred, rating: fresh.rating, comments: fresh.comments, progress: fresh.progress };
  }, [selectedBook, books]);
  // Prev/next volume of the open book's series, from the library list alone
  // (seriesId + seriesOrder): works on the phone, where /api/series/detail
  // does not exist.
  const seriesNeighbors = React.useMemo(
    () => (activeBook ? seriesNeighborsFor(books, activeBook) : { prev: null, next: null, position: null }),
    [books, activeBook?.id],
  );
  const crossSeries = (dir: "next" | "prev", neighbor: { id: string; chapterCount: number }) => {
    const row = books.find(b => b.id === neighbor.id) || { id: neighbor.id };
    lib.openReader(row, dir === "next" ? 0 : Math.max(0, neighbor.chapterCount - 1));
  };
  const inReader = screen === "reader";
  // Full search page owns its own PageBar/back button (see SearchScreen's
  // `!compact` branch), so the outer app-header would just duplicate it.
  const inSearch = screen === "search";
  // Management owns its own AppHeader (breadcrumb + tab switcher merged
  // into one bar -- see AdminScreen) instead of sitting under this one
  // plus its own separate .adm-topbar stacked below it.
  const inManagement = screen === "management";

  const screenEl = (() => {
    switch (screen) {
      case "management":
        return <AdminScreen
          onNav={navTo} breadcrumbOpen={breadcrumbOpen} setBreadcrumbOpen={setBreadcrumbOpen}
          libraryBooks={books} onDeleteBooks={lib.bulkDelete}
          settingsPanel={<SettingsScreen books={books} fontScale={fontScale} setFontScale={setFontScale}
            theme={tweaks.theme} setTheme={(v: string) => setTweak("theme", v)}
            pageMode={tweaks.pageMode} setPageMode={(v: string) => setTweak("pageMode", v)}
            adultImages={tweaks.adultImages} setAdultImages={(v: string) => setTweak("adultImages", v)}
            autoplayGifs={tweaks.autoplayGifs} setAutoplayGifs={(v: string) => setTweak("autoplayGifs", v)}
            searchHistory={tweaks.saveSearchHistory} setSearchHistory={setSearchHistory}
            trashCount={trashCount} onTrashOpen={() => setTrashOpen(true)} />}
        />;
      case "library":
        return <LibraryScreen
          books={books}
          homeTick={libraryHomeTick}
          openBook={lib.openBook}
          toggleStarred={toggleStarred}
          sortKey={tweaks.sortKey} setSortKey={(v: string) => setTweak("sortKey", v)}
          activeCategory={tweaks.activeCategory || "All"} setActiveCategory={(v: string) => setTweak("activeCategory", v)}
          ratingFilter={tweaks.ratingFilter || "all"} setRatingFilter={(v: string) => setTweak("ratingFilter", v)} loading={lib.loading}
          onDelete={lib.bulkDelete}
          onGrouped={lib.refreshLibrary}
          isDesktop={isDesktop}
          annotationsOf={annotationsOf}
          onTagSearch={(tag: string) => openSearch(tag, "tags")}
          onAuthor={(name: string, book?: any) => {
            // Each thread is now its own book (see DEVLOG per-thread
            // migration) — an author with threads always has an author
            // page worth seeing, so always route there instead of guessing
            // whether to skip straight into a single book.
            openAuthor(name, book);
          }}
          setRating={rateBook}
          setComments={setComments}
        />;
      case "author":
        return <AuthorScreen
          author={authorView?.name} authorKey={authorView?.key} books={books}
          openBook={lib.openBook}
          toggleStarred={toggleStarred}
          onDelete={lib.bulkDelete}
          annotationsOf={annotationsOf}
          setRating={rateBook}
          setComments={setComments}
        />;
      case "detail":
        return <BookDetailScreen
          book={activeBook} openReader={lib.openReader}
          toggleStarred={toggleStarred} setRating={rateBook}
          setComments={setComments}
          onEditBook={() => go("edit", "push")} onBack={() => goBack("library")}
          highlights={ann.highlights} notes={ann.notes} deleteHighlight={ann.deleteHighlight} deleteNote={ann.deleteNote}
          updateHighlightNote={ann.updateHighlightNote} hydrateBook={lib.hydrateBook}
          fromNotes={!!activeBook && notesEntryId === activeBook.id}
          onEditFile={editBookFile}
          onDeleteBook={(b: any) => { lib.bulkDelete([b.id]); if (b.id === activeBook?.id) goBack("library") }}
          onAuthor={(name: string, book?: any) => openAuthor(name, book)}
          books={books} openBook={lib.openBook}
          onTagSearch={(tag: string) => openSearch(tag, "tags")}
        />;
      case "edit":
        return activeBook ? <BookEditPage
          bookId={activeBook.id}
          comments={activeBook.comments ?? []}
          onCommentsChange={next => setComments(activeBook.id, next)}
          onHome={() => go("library", "pop")}
          onBack={() => goBack("detail")}
          onChanged={lib.handleFullMetaUpdate}
        /> : null;
      case "reader":
        return <ReaderScreen book={activeBook} chapterIndex={chapterIndex} setChapterIndex={setChapterIndex}
          focus={readerFocus} onFocusDone={() => setReaderFocus(null)}
          annotationsOf={annotationsOf}
          onBack={() => goBack(readerBackTarget)} readChapters={ann.readChapters} toggleRead={ann.toggleRead} markRead={ann.markRead}
          onNav={navTo} breadcrumbOpen={breadcrumbOpen} setBreadcrumbOpen={setBreadcrumbOpen}
          refetchBook={lib.refetchBook}
          isDesktop={isDesktop}
          toggleStarred={toggleStarred} fontScale={fontScale} setFontScale={setFontScale}
          pageMode={tweaks.pageMode} setPageMode={(v: string) => setTweak("pageMode", v)}
          theme={tweaks.theme} setTheme={(v: string) => setTweak("theme", v)}
          readerFont={tweaks.readerFont || "gothic"} setReaderFont={(v: string) => setTweak("readerFont", v)}
          highlights={ann.highlights}
          addHighlight={ann.addHighlight} deleteHighlight={ann.deleteHighlight} addNote={ann.addNote}
          updateHighlightNote={ann.updateHighlightNote}
          setToast={setToast}
          onChapterUpdate={lib.handleChapterUpdate}
          deleteChapter={(idx: number) => lib.deleteChapter(activeBook?.id, idx)}
          deleteBook={() => lib.deleteBook(activeBook?.id)}
          deleteTweet={(idx: number) => lib.deleteTweet(activeBook?.id, idx)}
          openBook={lib.openBook}
          libraryBooks={books} setRating={rateBook} setComments={setComments} onDeleteBook={(b: any) => lib.bulkDelete([b.id])}
          seriesNeighbors={seriesNeighbors} onCrossSeries={crossSeries}
          onAuthor={(name: string, book?: any) => openAuthor(name, book)}
          onEditBook={() => go("edit", "push")}
          recentReads={recentReads}
          readerPad={tweaks.readerPad} setReaderPad={(v: number) => setTweak("readerPad", v)}
          readerParaGap={tweaks.readerParaGap} setReaderParaGap={(v: number) => setTweak("readerParaGap", v)}
          readerLineHeight={tweaks.readerLineHeight} setReaderLineHeight={(v: number) => setTweak("readerLineHeight", v)}
          readerLetterSpacing={tweaks.readerLetterSpacing} setReaderLetterSpacing={(v: number) => setTweak("readerLetterSpacing", v)}
          readerAlign={tweaks.readerAlign || "left"} setReaderAlign={(v: string) => setTweak("readerAlign", v)}
        />;
      case "notes":
        return <NotesScreen books={books} highlights={ann.highlights} notes={ann.notes}
          ratings={ann.ratings} loading={lib.loading}
          openReader={lib.openReader} deleteHighlight={ann.deleteHighlight} deleteNote={ann.deleteNote}
          updateHighlightNote={ann.updateHighlightNote}
          openBook={openFromNotes}
          hydrateBook={lib.hydrateBook} />;
      case "search":
        // Full search page -- reached via the compact inline preview's
        // "더보기" button (design/screens/panels/index.tsx). Reuses the same
        // searchQuery/setSearchQuery the header's inline input owns, so the
        // query carries over instead of resetting.
        return <SearchScreen
          saveHistory={tweaks.saveSearchHistory !== "off"}
          q={searchQuery} setQ={setSearchQuery} initialScope={searchScope}
          books={books}
          openBook={(b: any, jump?: boolean) => lib.openBook(b, jump)}
          openReader={lib.openReader}
          fetchBooks={lib.fetchBooks}
          fetchFulltext={lib.fetchFulltext}
          toggleStarred={toggleStarred}
          setRating={rateBook} setComments={setComments} onDelete={lib.bulkDelete}
          onBack={() => { closeSearch(); goBack("library"); }} />;
      default:
        return null;
    }
  })();

  const visibleLongOps = Object.values(lib.longOps).filter((op: any) => op.id !== "refresh");

  // Every hook (useMemo included) must run BEFORE the login early return below: this one used to sit after it, so the
  // render that flips needsLogin to true ran one hook fewer than the render before it -- React error #300 ("Rendered
  // fewer hooks than expected") -- and any 401 (an unauthenticated visit to /management, an expired token) showed
  // "App error" instead of the login form.
  const rootScreen =
    screen === "notes" ? "notes" :
    screen === "management" ? "management" :
    "library";

  const breadcrumbItems: BreadcrumbItem[] = React.useMemo(() => {
    const rootLabel =
      rootScreen === "notes" ? "Notes" :
      rootScreen === "management" ? "Manage" :
      "Library";
    const rootPath = pathForScreen(rootScreen);
    const items: BreadcrumbItem[] = [{ label: rootLabel, path: rootPath, screen: rootScreen }];
    if (screen === "author" && authorView) {
      items.push({ label: authorView.name, path: "/library/author", screen: "author" });
    } else if (screen === "detail" && activeBook) {
      // The detail page is the SERIES (when the work has one), so the crumb names the series, not the open file.
      const seriesName = activeBook.seriesId ? (activeBook.series?.title || activeBook.seriesTitle) : "";
      items.push({ label: seriesName || displayTitle(activeBook), path: "/library/book", screen: "detail" });
    }
    return items;
  }, [rootScreen, screen, authorView, activeBook]);

  if (needsLogin) {
    return (
      <div className="phone phone--default phone--login">
        <div className="phone-screen login-center">
          <div className="login-form">
            <div className="login-title">BookChive</div>
            <div className="login-subtitle">Your session has expired</div>
            {/* Cloudflare Access owns the sign-in: a reload sends the browser to its login page. */}
            <button className="login-btn" type="button" onClick={() => window.location.reload()}>
              Sign in again
            </button>
          </div>
        </div>
      </div>
    );
  }

  const tabbed = hasBottomNav(screen);

  function navTo(s: string) {
    // The header's Library is "home": page 1 from anywhere. (In-app "back" keeps using go("library") and returns to the page it left.)
    if (s === "library") setLibraryHomeTick(t => t + 1);
    go(s, s === "library" && screen !== "library" ? "pop" : "push", true, s === "library");
  }

  return (
    <div className={`phone${inReader ? " phone--reader" : ""}${tabbed ? " phone--tabbed" : ""}`} data-screen-label={screen}>
      {!inReader && !inSearch && !inManagement && screen !== "detail" && (
        // The book page has its own top (picture with back arrow and menu), so no header there.
        // In the app the search button lives in the bottom bar, so the header need not stay: Notes' hides on scroll down.
        <AppHeader ref={navHeaderRef} pinned={!tabbed || rootScreen === "library"}>
          {/* Mobile: the header itself becomes the search bar while searching
              (nav-toggle/spacer hidden) so the input can take the full row
              width instead of the header growing to two lines -- see
              .app-header__search in design/css/1-layout.css. Desktop
              keeps nav-toggle/spacer visible (small pill instead) via the
              isDesktop check. */}
          {!(headerMode === "search" && !isDesktop) && (
            <>
              {tabbed && screen === "library" ? (
                <ScrollTabs
                  label="Library kinds"
                  tabs={LIBRARY_KINDS.map(k => ({ id: k.id, label: k.en }))}
                  active={tweaks.activeCategory || "All"}
                  onSelect={(id: string) => setTweak("activeCategory", id)}
                />
              ) : (
                <>
                  <AppBreadcrumb
                    items={breadcrumbItems}
                    rootScreen={rootScreen}
                    open={breadcrumbOpen}
                    setOpen={setBreadcrumbOpen}
                    onNav={navTo}
                  />
                  <span className="app-header__spacer" />
                </>
              )}
            </>
          )}
          {headerMode === "idle" && !tabbed && (
            <button className="icon-btn" aria-label="Search" onClick={() => openSearch()}><IconSearch size={16} /></button>
          )}
          {headerMode === "search" && (
            <div className="search-field app-header__search">
              <IconSearch size={16} className="search-field__icon" />
              <input
                id="inline-search"
                ref={inlineSearchRef}
                className="search-field__input"
                aria-label="Search"
                placeholder={searchHint || "Search"}
                value={searchQuery}
                onChange={e => setSearchQuery(e.target.value)}
                autoComplete="off"
              />
              <button
                className="icon-btn icon-btn--sm"
                aria-label={searchQuery ? "Clear" : "Close"}
                onClick={() => {
                  if (searchQuery) { setSearchQuery(""); inlineSearchRef.current?.focus(); }
                  else closeSearch();
                }}
              >
                <IconClose size={16} />
              </button>
            </div>
          )}
        </AppHeader>
      )}
      {!inReader && headerMode !== "idle" && (searchQuery.trim() !== "" || (tweaks.saveSearchHistory !== "off" && loadRecentSearches().length > 0)) && (
        <div className="nav-toggle-panel" ref={navPanelRef}>
          <SearchScreen
          saveHistory={tweaks.saveSearchHistory !== "off"}
            compact
            q={searchQuery} setQ={setSearchQuery} initialScope={searchScope}
            books={books}
            openBook={(b: any, jump?: boolean) => { closeSearch(); lib.openBook(b, jump); }}
            openReader={lib.openReader}
            fetchBooks={lib.fetchBooks}
            fetchFulltext={lib.fetchFulltext}
            toggleStarred={toggleStarred}
            setRating={rateBook} setComments={setComments} onDelete={lib.bulkDelete}
            onSeeAll={(scope: string) => { const keep = searchQuery; go("search", "push"); setSearchQuery(keep); setSearchScope(scope); }} />
        </div>
      )}
      <OfflineBar hidden={inReader} />
      <div className="app-shell">
        <main className="app-main">
          <div className="screen-scroll" key={screen} data-nav-dir={navDir ?? undefined}
            onAnimationEnd={(e) => { if (e.animationName === 'screen-push' || e.animationName === 'screen-pop') setNavDir(null); }}>
            {screenEl}
          </div>
        </main>
      </div>
      {/* Not over a reader, an editor or half-typed Management input: a reload would drop it. */}
      {(screen === "library" || screen === "notes") && <PullToRefresh />}
      {tabbed && <BottomNav section={rootScreen} onNav={navTo} onSearch={() => openSearch()} />}
      {toast && <div className="toast" title={toast}>{shortToast(toast)}</div>}
      {syncToast && <SyncToast toast={syncToast} onDismiss={() => setSyncToast(null)} />}
      {trashOpen && (
        <TrashSheet
          onClose={() => setTrashOpen(false)}
          onRestored={() => { setTrashCount(c => Math.max(0, c - 1)); setToast('Restored'); }}
          onPurged={() => { setTrashCount(0); setToast('Trash emptied'); }}
        />
      )}
      {visibleLongOps.length > 0 && <LongOpChip ops={visibleLongOps as any} />}
    </div>
  );
}
