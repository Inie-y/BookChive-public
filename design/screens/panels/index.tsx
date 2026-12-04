import { IconChevron, IconClose, IconSearch } from "../../icons"
import { clearRecentSearches, loadRecentSearches, saveRecentSearches } from "../../data/recentSearches"
import React from "react"
import { PageBar } from "../../components/PageBar"
import { useSearchHint } from "../../hooks/useSearchHint"
import { StarredButton } from "../../components/StarredButton"
import { FeedCardMoreMenu } from "../../components/FeedCardMoreMenu"
import { Pager } from "../../components/Pager"
import { BookCover } from "../../components/BookCover"
import { Card } from "../../components/Card"
import { numericOptions, numKey } from "../../components/SettingField"
import { SettingRow } from "../../components/SettingRow"
import { DisplaySizeRow } from "../../components/DisplaySizeRow"
import { displayTitle } from "../../utils"
import { chapterCountText } from "../../components/LibraryCommon"
import { announceQueued, isQueuedResponse } from "../../data/queuedOps";
import { QueuedOpsSection } from "./QueuedOpsSection";
import { SystemStatusSection } from "./SystemStatusSection";
import { ADULT_IMAGES_OPTIONS } from "../../adultImages";

// Search, Settings — English UI chrome only.


// title_author scope was removed because "전체" already searches title+author
// server-side (core/library_index.py's "all" mode haystack is a strict
// superset of "title" mode's [title, author]), so a dedicated title+author
// button was redundant. Body/full-text search is restored here using the
// dedicated fulltext API path, which searches chapter body text and returns
// highlighted snippet previews.
type SearchScope = "all" | "title" | "author" | "tags" | "body";
const SCOPE_MODE: Record<SearchScope, string> = {
  all: "all",
  title: "title_only",
  author: "author",
  tags: "tag",
  body: "all",
};
const SCOPE_LABELS: { key: SearchScope; label: string }[] = [
  { key: "all",    label: "All" },
  { key: "title",  label: "Title" },
  { key: "author", label: "Author" },
  { key: "tags",   label: "Tags" },
  { key: "body",   label: "Body" },
];


// SearchScreen has two hosts (design/app.tsx):
// - compact=true: docked inline right under the top nav header while the
//   user types in #inline-search. Deliberately shows LESS than the full
//   page -- no tags facet, a short recent list -- and smaller type/controls
//   (.search-screen--compact CSS), because a header dropdown that renders
//   everything the full page does just reads as overwhelming. `onSeeAll`
//   routes to the full "search" screen with the same query.
// - compact=false (or omitted): the full "search" screen (reachable via
//   go("search")), with its own PageBar + input (`onBack` required) and no
//   content trimmed -- tags/authors facets included, no recent-list cap.
// `q`/`setQ` are owned by the caller either way (the header's inline input
// in compact mode; this component's own PageBar input in full mode).
const COMPACT_RECENT_LIMIT = 5;
const COMPACT_RESULT_LIMIT = 5;   // the header dropdown shows a taste of the matches; "See all" opens the page
// Results per numbered page on the full search page: a body hit carries a long preview, a title row is one line.
const BODY_PAGE_SIZE = 20;
const TITLE_PAGE_SIZE = 30;
const TAGS_FIRST_PAGE = 24;   // tags shown at first; "Show more" adds TAGS_MORE_STEP at a time
const TAGS_MORE_STEP = 25;

// The Recent list store lives in data/recentSearches.ts (shared with Settings, which clears it when history is switched off).

function SearchScreen({ books = [], openBook, fetchBooks, openReader, fetchFulltext, toggleStarred, setRating, setComments, onDelete, q, setQ, compact = false, onSeeAll, onBack, saveHistory = true, initialScope = "all" }: any) {
  const [scope, setScope] = React.useState<SearchScope>(initialScope);
  const hint = useSearchHint(books);
  const [recent, setRecent] = React.useState<string[]>(loadRecentSearches);
  const [serverResults, setServerResults] = React.useState<any[]>([]);
  const [facets, setFacets] = React.useState<{ authors: {name:string,count:number}[]; tags: string[]; tag_counts?: {name:string,count:number}[]; tag_singles?: number } | null>(null);
  const [tagsShown, setTagsShown] = React.useState(TAGS_FIRST_PAGE);
  // The sliding underline of the scope tabs: its x / width are CSS variables measured from the selected tab.
  const tabsRef = React.useRef<HTMLDivElement>(null);
  React.useLayoutEffect(() => {
    const bar = tabsRef.current;
    if (!bar) return;
    const place = () => {
      const on = bar.querySelector<HTMLElement>(".search-tab.is-on");
      if (!on) return;
      bar.style.setProperty("--tab-x", `${on.offsetLeft}px`);
      bar.style.setProperty("--tab-w", `${on.offsetWidth}px`);
    };
    place();
    const watch = new ResizeObserver(place);
    watch.observe(bar);
    return () => watch.disconnect();
  }, [scope, compact]);
  // Distinguishes "no answer back yet for this query" from "answer came
  // back and it's genuinely zero results" -- devlogs/TODO.md [Bug, 새로
  // 발견됨] "No matching titles." used to render instantly on every
  // keystroke (for the 300ms debounce window plus real fetch latency)
  // regardless of whether the search would actually find something,
  // because `results.length === 0` was true by default before any real
  // response existed. True from the moment a query starts debouncing/
  // fetching until that fetch resolves, is cancelled, or throws.
  const [searching, setSearching] = React.useState(false);

  // Numbered pages on the full page (same Pager and slide transition as the Library list), so the WHOLE match set can be
  // read instead of a capped first slice. The page lives with the query+scope it was chosen for: a new query or scope is
  // page 1 without any reset effect racing the fetch. The compact header dropdown stays a one-shot preview.
  const [pageState, setPageState] = React.useState({ key: "", page: 1 });
  const [serverTotal, setServerTotal] = React.useState(0);
  const [loadedPage, setLoadedPage] = React.useState(1);
  const [pageDir, setPageDir] = React.useState<"" | "next" | "prev">("");
  const resultsTopRef = React.useRef<HTMLDivElement>(null);
  const pageSize = scope === "body" ? BODY_PAGE_SIZE : TITLE_PAGE_SIZE;
  const pageKey = `${q.trim()}|${scope}`;
  const page = !compact && pageState.key === pageKey ? pageState.page : 1;
  React.useEffect(() => { setPageDir(""); }, [pageKey]);

  React.useEffect(() => {
    fetch('/api/meta/facets').then(r => r.ok ? r.json() : null).then(d => { if (d) setFacets(d); }).catch(() => {});
  }, []);

  React.useEffect(() => {
    const query = q.trim();
    if (!query) { setServerResults([]); setSearching(false); return; }
    setSearching(true);
    // `cancelled` guards against out-of-order responses: switching scope
    // (e.g. 본문 -> 제목) starts a second request while the first (often
    // slower -- fulltext scans chapter bodies) is still in flight. Without
    // this guard, whichever request happened to resolve LAST won regardless
    // of which scope was still selected, so a fast 제목-scope response could
    // get silently overwritten by a stale 본문-scope response a moment
    // later -- see devlogs/TODO.md [Bug] 검색 스코프 전환 시 이전 스코프
    // 결과가 늦게 도착해 최신 결과를 덮어씀 (사용자 신고, "이지메" 제목
    // 검색에 무관한 본문-매치 결과가 섞여 나옴). The same guard also covers
    // `searching`: a superseded request's own callback must not flip it
    // back to false after a newer request already resolved and did so
    // itself -- each effect run only ever reports on its own request.
    let cancelled = false;
    const timer = setTimeout(async () => {
      try {
        const offset = (page - 1) * pageSize;
        const raw = scope === "body"
          ? (compact ? await fetchFulltext?.(query, COMPACT_RESULT_LIMIT, "body") : await fetchFulltext?.(query, pageSize, "body", offset))
          : (compact ? await fetchBooks?.(query, SCOPE_MODE[scope], COMPACT_RESULT_LIMIT) : await fetchBooks?.(query, SCOPE_MODE[scope], pageSize, offset));
        // The hooks answer { items, total }; an array (older host / test double) means "everything, no more pages".
        const items = Array.isArray(raw) ? raw : (raw?.items ?? []);
        const total = Array.isArray(raw) ? raw.length : Number(raw?.total ?? items.length);
        if (!cancelled) { setServerResults(items); setServerTotal(total); setLoadedPage(page); setSearching(false); }
      } catch {
        if (!cancelled) setSearching(false);
      }
    }, 300);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [q, scope, page, compact]);

  // The tag list, in the server's order (newest-added first; the count only shades the chip, it does not sort).
  const allTags = React.useMemo(() => {
    const rows = facets?.tag_counts ?? (facets?.tags ?? []).map(name => ({ name, count: 0 }));
    // Shade tier 0-4 on a log scale over ALL tags (so "Show more" never recolours a chip already on screen); darker = more works.
    const counts = rows.map(r => r.count).filter(n => n > 0);
    const hi = Math.log(Math.max(1, ...counts));
    const lo = Math.log(Math.max(1, Math.min(...counts, Infinity)));
    return rows.map(t => ({
      ...t,
      tier: hi > lo && t.count > 0 ? Math.min(4, Math.floor((5 * (Math.log(t.count) - lo)) / (hi - lo))) : 0,
    }));
  }, [facets]);
  const topTags = allTags.slice(0, tagsShown);
  const tagsLeft = allTags.length - topTags.length;

  const query = q.trim().toLowerCase();
  const results = query ? serverResults : [];
  // The rows are a snapshot from the server: a mark made from this list must show on the row at once (and animate), so the
  // live state of the library is read for it instead of the snapshot's own `starred`.
  const liveStarred = React.useMemo(() => new Map<string, boolean>(books.map((b: any) => [b.id, !!b.starred])), [books]);
  const withLiveStar = (b: any) => (liveStarred.has(b.id) ? { ...b, starred: liveStarred.get(b.id) } : b);

  // The same "..." menu a Library row has (rating, note, star, Read, Edit, Download, Delete) on every search result, so a
  // book can be starred / rated / removed from the results without opening it first. `onRead` lets a body-text hit open
  // the reader at the chapter that matched.
  const totalCount = serverTotal;
  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize));
  function goToPage(next: number) {
    const target = Math.min(Math.max(next, 1), totalPages);
    if (target === page) return;
    setPageDir(target > page ? "next" : "prev");
    setPageState({ key: pageKey, page: target });
    resultsTopRef.current?.scrollIntoView?.({ block: "start", behavior: "smooth" });
  }
  const pager = !compact && totalPages > 1
    ? <Pager page={page} totalPages={totalPages} onPage={goToPage} label="Search pages" />
    : null;

  // In the compact header dropdown (a scrolling, clipping panel) the menu opens as a bottom sheet instead of a popup.
  const resultMenu = (book: any, onRead?: () => void) => (
    <FeedCardMoreMenu
      book={book}
      asSheet={compact}
      onOpen={(b: any) => { recordRecent(q); if (onRead) onRead(); else openBook?.(b, true); }}
      onFix={(b: any) => openBook?.(b, false)}
      onDeleteBook={(b: any) => onDelete?.([b.id])}
      setRating={setRating} setComments={setComments} toggleStarred={toggleStarred}
    />
  );
  const visibleRecent = compact ? recent.slice(0, COMPACT_RECENT_LIMIT) : recent;

  // Records a term into Recent without touching the input value -- used when
  // opening a result for the CURRENT query (already in `q`), as opposed to
  // commit() which is for re-running a PAST term the user taps on (that one
  // also needs to refill the input). Previously only commit() ever wrote to
  // Recent, and it was only ever wired to tapping an existing recent/tag/
  // author chip -- typing a query and opening a book from the results (the
  // ordinary way anyone actually searches) never recorded anything, so
  // Recent could never gain its first entry from real usage (user report:
  // "최근 검색한 검색어나 최근 검색해서 들어간 글이 안뜬다").
  function recordRecent(qq: string) {
    const trimmed = qq.trim();
    if (!trimmed || !saveHistory) return;           // Settings > Search history can switch saving off
    setRecent(r => {
      const next = [trimmed, ...r.filter(x => x !== trimmed)].slice(0, 6);
      saveRecentSearches(next);
      return next;
    });
  }

  function removeRecent(term: string) {
    setRecent(r => {
      const next = r.filter(x => x !== term);
      saveRecentSearches(next);
      return next;
    });
  }

  function clearRecent() {
    clearRecentSearches();
    setRecent([]);
  }

  function commit(qq: string) {
    setQ(qq);
    recordRecent(qq);
  }

  return (
    <div className={`screen search-screen${compact ? " search-screen--compact" : ""}`}>
      {!compact && (
        <PageBar onBack={onBack}>
          <div className="search-field search-field--page">
            <IconSearch size={16} className="search-field__icon" />
            <input
              className="search-field__input"
              aria-label="Search"
              placeholder={hint || "Search"}
              value={q}
              onChange={e => setQ(e.target.value)}
              autoFocus
              autoComplete="off"
            />
            {q && (
              <button type="button" className="icon-btn icon-btn--sm" aria-label="Clear" onClick={() => setQ("")}>
                <IconClose size={16} />
              </button>
            )}
          </div>
        </PageBar>
      )}

      <div className={compact ? undefined : "col col--narrow search-scope-wrap"}>
        <div className="search-tabs" role="tablist" aria-label="Search scope" ref={tabsRef}>
          {SCOPE_LABELS.map((s, i) => (
            <React.Fragment key={s.key}>
              {i > 0 && <span className="search-tabs__sep" aria-hidden="true" />}
              <button type="button" role="tab" aria-selected={scope === s.key} className={`search-tab${scope === s.key ? " is-on" : ""}`} onClick={() => setScope(s.key)}>
                {s.label}
              </button>
            </React.Fragment>
          ))}
        </div>
      </div>

      <div className="col-scroll">
        <div className="col col--narrow">
          {!query && (
            <>
              {saveHistory && visibleRecent.length > 0 && (
                <section className="search-section">
                  <div className="h4 h4--row">
                    <span>Recent</span>
                    <span className="recent-head-actions">
                      <button type="button" className="recent-clear" onClick={clearRecent}>Clear all</button>
                      <span className="muted-tiny tnum">{String(visibleRecent.length).padStart(2,"0")}</span>
                    </span>
                  </div>
                  <div className="recent-list">
                    {visibleRecent.map(r => (
                      <div key={r} className="recent-row">
                        <button className="recent-chip" onClick={() => commit(r)}>
                          <span>{r}</span>
                        </button>
                        <button type="button" className="recent-remove" aria-label="Remove from recent searches" onClick={() => removeRecent(r)}>
                          <IconClose size={14} />
                        </button>
                      </div>
                    ))}
                  </div>
                </section>
              )}

              {/* Tags facet: full page only -- a raw dump of every tag in the
                  library is exactly what made the compact dropdown feel
                  overwhelming (user report), and it duplicates the "Tags"
                  scope button above anyway. */}
              {!compact && topTags.length > 0 && (
                <section className="search-section">
                  <div className="h4 h4--row">
                    <span>Tags</span>
                    <span className="muted-tiny tnum">{topTags.length} of {allTags.length}</span>
                  </div>
                  <div className="chip-row chip-row--wrap">
                    {topTags.map((t, i) => (
                      // chips past the first page only mount on "Show more", so only they play the fade-in
                      <button key={t.name} className={`tag tag--link${i >= TAGS_FIRST_PAGE ? " tag--fresh" : ""}`} data-tier={t.tier} onClick={() => commit(t.name)}>
                        {t.name}
                        {t.count > 0 && <span className="tag__count tnum">{t.count}</span>}
                      </button>
                    ))}
                  </div>
                  {tagsLeft > 0 && (
                    <button type="button" className="search-tags-more" onClick={() => setTagsShown(n => n + TAGS_MORE_STEP)}>
                      Show more ({tagsLeft})
                    </button>
                  )}
                  {(facets?.tag_singles ?? 0) > 0 && (
                    <p className="search-tags-hint">{facets?.tag_singles} tags used by only one work are hidden. Type a name above to find them.</p>
                  )}
                </section>
              )}
            </>
          )}

          {query && (
            <section className="search-section">
              <div ref={resultsTopRef} className="h4 h4--row">
                <span>Results</span>
                <span className="muted-tiny tnum">{String(totalCount).padStart(2,"0")}</span>
              </div>
              {results.length === 0 ? (
                <p className="empty-note">{searching ? "Searching…" : "No matching titles."}</p>
              ) : scope === "body" ? (
                <ul className="search-ft-list page-slide" key={loadedPage} data-dir={pageDir}>
                  {results.map((r: any) => {
                    const bookObj = books?.find((b: any) => b.id === r.bookId) || { id: r.bookId, title: r.title, author: r.author };
                    // A thread's chapterIndex is always 0 by construction
                    // (server/mobile_reader.py merges the whole thread into
                    // one chapter) -- r.chapterIndex can't say which tweet
                    // actually matched. Tag the book object with the FTS
                    // result's own plain-text preview snippet instead;
                    // ThreadReader.tsx looks for it and scrolls to the
                    // first tweet whose text contains it. Harmless no-op
                    // for a non-thread book (ArticleReader never reads it).
                    const bookWithHint = { ...bookObj, _searchMatchText: r.preview };
                    return (
                      <li key={r.id} className="search-ft-item" onClick={() => { recordRecent(q); openReader?.(bookWithHint, r.chapterIndex); }}>
                        <span className="search-ft-more">{resultMenu(bookObj, () => openReader?.(bookWithHint, r.chapterIndex))}</span>
                        <div className="search-ft-title">{r.title}</div>
                        <div className="search-ft-chapter">{r.chapterTitle}</div>
                        <div className="search-ft-preview" dangerouslySetInnerHTML={{ __html: r.previewHtml ?? "" }} />
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <ul className="book-list page-slide" key={loadedPage} data-dir={pageDir}>
                  {results.map(row => {
                    const b = withLiveStar(row);
                    return (
                      <li key={b.id}>
                        <div className="book-row" onClick={() => { recordRecent(q); openBook(b, false); }}>
                          <BookCover book={b} variant="note" className="book-row-cover" decorative hidePlaceholder />
                          <div className="book-row-body">
                            <div className="book-row-title">{displayTitle(b)}</div>
                            {b.subtitle && <div className="p p--faint book-row-subtitle">{b.subtitle}</div>}
                            <div className="book-row-meta">
                              <span>{b.author}</span>
                              {b.author_handle && <span className="dot">·</span>}
                              {b.author_handle && <span className="p p--faint book-row-handle">@{b.author_handle}</span>}
                              <span className="dot">·</span>
                              <span className="tnum">{chapterCountText(b)}</span>
                            </div>
                          </div>
                          <div className="book-row-tail">
                            <StarredButton
                              className="book-row-starred icon-btn icon-btn--sm"
                              icon
                              starred={b.starred}
                              ariaLabel={b.starred ? "Unmark" : "Mark"}
                              onToggle={() => toggleStarred?.(b.id)}
                            />
                            {resultMenu(b)}
                          </div>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
              {pager}
              {compact && onSeeAll && (
                <button className="search-see-all" onClick={() => onSeeAll(scope)}>
                  <span>{results.length > 0 ? `See all ${totalCount} results` : "See more on the search page"}</span>
                </button>
              )}
            </section>
          )}
        </div>
      </div>
    </div>
  );
}


export async function postJson(url: string, body: any) {
  // Mock mode: simulate a 900ms desktop round-trip with a success response
  if ((window as any).__bcMockMode) {
    await new Promise(r => setTimeout(r, 1600));
    return { ok: true, mock: true };
  }
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {})
  });
  const payload = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(payload.error || `${res.status} ${res.statusText}`);
  }
  if (isQueuedResponse(res)) announceQueued(url);
  return payload;
}

// Settings

function SettingsScreen({ fontScale, setFontScale, theme, setTheme, pageMode, setPageMode, adultImages = "cover", setAdultImages, autoplayGifs = "on", setAutoplayGifs, searchHistory = "on", setSearchHistory, trashCount = 0, onTrashOpen, books }: any) {
  return (
    <div className="screen settings-screen">
      <div className="col-scroll"><div className="col col--narrow">

      <QueuedOpsSection books={books} />

      <SystemStatusSection />

      <section className="util-section">
        <div className="h4 h4--row"><span>{"Reading"}</span></div>
        <Card>
          <div className="settings-rows">
            <DisplaySizeRow />
            <SettingRow label="Font size" value={numKey(fontScale)}
              options={numericOptions({ min: 0.82, max: 1.42, step: 0.08, anchor: 1, current: fontScale, format: n => `${Math.round(n * 100)}%` })}
              onChange={v => setFontScale(parseFloat(v))} />
            <SettingRow label="Layout" value={pageMode}
              options={[["scroll", "Scroll"], ["page", "Pages"]]}
              onChange={setPageMode} />
            <SettingRow label="Theme" value={theme}
              options={[["light", "Light"], ["dark", "Dark"]]}
              onChange={setTheme} />
            <SettingRow label="Adult images" value={adultImages}
              options={ADULT_IMAGES_OPTIONS}
              onChange={v => setAdultImages?.(v)} />
            <SettingRow label="Autoplay GIFs" value={autoplayGifs}
              options={[["on", "On"], ["off", "Off"]]}
              onChange={v => setAutoplayGifs?.(v)} />
          </div>
        </Card>
      </section>

      <section className="util-section">
        <div className="h4 h4--row"><span>{"Search"}</span></div>
        <Card>
          <div className="settings-rows">
            <SettingRow label="Search history" value={searchHistory}
              options={[["on", "Save"], ["off", "Clear"]]}
              onChange={v => setSearchHistory?.(v)} />
          </div>
        </Card>
      </section>

      <section className="util-section">
        <div className="h4 h4--row"><span>{"Library"}</span></div>
        <Card>
          <button type="button" className="setting-row" onClick={onTrashOpen}>
            <span className="setting-row__label">{"Trash"}</span>
            {trashCount > 0 && <span className="setting-row__value">{`${trashCount} item${trashCount > 1 ? "s" : ""}`}</span>}
            <IconChevron size={14} className="setting-row__chevron" />
          </button>
        </Card>
      </section>

      </div></div>
    </div>
  );
}

export { SearchScreen, SettingsScreen }

