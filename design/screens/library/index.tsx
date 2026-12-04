import React from "react"
import { ConfirmSheet } from "../../components/ConfirmSheet"
import { FeedCard } from "../../components/LibraryCards"
import { BookDetailScreen } from "../../components/BookDetailScreen"
import { AuthorScreen } from "../../components/AuthorScreen"
import { contentCategoryOf } from "../../components/LibraryCommon"
import { GroupSeriesModal } from "./GroupSeriesModal"
import { planGroup } from "../../data/seriesGroupClient"
import { useRowDragGroup } from "./useRowDragGroup"
import { useLibraryPage } from "../../hooks/useLibraryPage"
import { annotationDeleteNotice } from "../../data/annotationScope"
import { Popover } from "../../components/Popover"
import { SeriesMembersContext, SeriesSortContext } from "../../components/seriesMembers"
import { SORT_OPTIONS, latestReleaseBySeries, normalizeSortKey, ratingBucket, sortBooks } from "../../components/bookSort"
import { Pager } from "../../components/Pager"
import { dedupeSeriesForList } from "../../components/seriesDedupe"
import { ContinueRows, pickContinueBooks } from "./ContinueRows"
import { LoadingPrimitive } from "../../components/LoadingPrimitive"
import { IconStar, IconSort, IconClose, IconCheck, IconMore } from "../../icons"

import { LIBRARY_KINDS as CATEGORIES } from "../../data/libraryKinds"

// Rating filter menu: one entry per rating value that exists in the library (exact
// half-star bucket, "0" = not rated), highest first, each with its book count.
// Counted per series row (after the dedupe) so the number matches the list length.
function ratingFilterOptions(books: any[]) {
  const groups = new Map<number, any[]>();
  for (const b of books) {
    const k = ratingBucket(b);
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k)!.push(b);
  }
  return [...groups.keys()]
    .sort((a, b) => (a === 0 ? 1 : b === 0 ? -1 : b - a))
    .map(k => ({
      value: String(k),
      label: k === 0 ? "Not rated" : k.toFixed(1),
      count: dedupeSeriesForList(groups.get(k)!).length,
    }));
}

function ratingGroupLabel(bucket: any, _lang?: any) {
  if (!bucket) return "Not rated";
  return `${bucket} stars`;
}

// When the reader was last opened, as a time. Parsed instead of string-compared so
// a date-only value and an ISO one still order correctly; junk counts as "never".

// LibraryScreen's select-mode state + bulk delete.
function useLibrarySelectMode(sorted: any[], onDelete: ((ids: string[]) => void) | undefined) {
  const [selectMode, setSelectMode] = React.useState(false);
  const [selected, setSelected] = React.useState(new Set());
  const [bulkDeleteOpen, setBulkDeleteOpen] = React.useState(false);

  function toggleSelected(id: any) {
    setSelected(prev => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  }
  function selectAll() {
    if (selected.size === sorted.length) setSelected(new Set());
    else setSelected(new Set(sorted.map((b: any) => b.id)));
  }
  function exitSelect() {
    setSelectMode(false);
    setSelected(new Set());
    setBulkDeleteOpen(false);
  }
  function confirmDelete() {
    if (!selected.size) return;
    setBulkDeleteOpen(true);
  }
  function runBulkDelete() {
    onDelete?.([...selected] as string[]);
    exitSelect();
  }

  return {
    selectMode, setSelectMode, selected, bulkDeleteOpen, setBulkDeleteOpen,
    toggleSelected, selectAll, exitSelect, confirmDelete, runBulkDelete,
  };
}

// Phone: the three rarely-used controls collapse into one labelled "..." menu (Select, rating filter); the sort stays a button.
function LibraryMoreMenu({ selectMode, exitSelect, setSelectMode, ratingFilter, setRatingFilter, ratingOptions }: any) {
  const active = selectMode || ratingFilter !== "all";
  return (
    <Popover
      label="More"
      align="end"
      variant="menu"
      renderTrigger={p => (
        <button {...p} className={`lib-filter-btn lib-icon-btn lib-more-btn${active ? " is-on" : ""}`} aria-label="Select and filter" title="Select and filter">
          <IconMore size={16} />
        </button>
      )}
    >
      {close => (
        <>
          <button className="dropdown__item" onClick={() => { close(); if (selectMode) exitSelect(); else setSelectMode(true); }}>
            {selectMode ? "Cancel select" : "Select"}
          </button>
          <div className="dropdown__label">Rating</div>
          <button
            className={`dropdown__item dropdown__item--check${ratingFilter === "all" ? " is-on" : ""}`}
            onClick={() => { setRatingFilter("all"); close(); }}
          >
            <span>All ratings</span>
            {ratingFilter === "all" && <IconCheck size={13} />}
          </button>
          {ratingOptions.map((o: any) => (
            <button key={o.value}
              className={`dropdown__item dropdown__item--check${ratingFilter === o.value ? " is-on" : ""}`}
              onClick={() => { setRatingFilter(o.value); close(); }}
            >
              <span>{o.label}</span>
              <span className="lib-rating-count">{o.count}</span>
            </button>
          ))}
        </>
      )}
    </Popover>
  );
}

function LibraryToolbar({
  isDesktop, shownCount,
  kindCounts, activeCategory, setActiveCategory,
  ratingFilter, setRatingFilter, ratingOptions,
  selectMode, exitSelect, setSelectMode,
  sortKey, setSortKey,
}: any) {
  return (
    <div className="lib-toolbar">
      <div className="lib-kind-pills">
        {CATEGORIES.map((c: any, i: number) => {
          const count = (kindCounts as Record<string, any>)[c.id];
          const isOn = (activeCategory || "All") === c.id;
          return (
            <React.Fragment key={c.id}>
              {/* Same "/" the header breadcrumb puts between its segments. */}
              {i > 0 && <span className="app-breadcrumb__sep" aria-hidden="true">/</span>}
              <button
                className={`filter-pill lib-kind-pill${isOn ? " is-on" : ""}`}
                onClick={() => setActiveCategory(c.id)}
              >
                {c.en}
                <span className="lib-kind-pill__count">{count}</span>
              </button>
            </React.Fragment>
          );
        })}
      </div>
      {!isDesktop && <span className="lib-toolbar__count tnum">{shownCount} {shownCount === 1 ? "work" : "works"}</span>}
      <div className="lib-toolbar__actions">
        {isDesktop && <button className={`lib-filter-btn lib-icon-btn lib-select-btn ${selectMode ? "is-on" : ""}`} onClick={() => selectMode ? exitSelect() : setSelectMode(true)} aria-label={selectMode ? "Cancel select" : "Select"} title={selectMode ? "Cancel select" : "Select"}>
          {selectMode ? <IconClose size={15} /> : <IconCheck size={15} />}
        </button>}
        {isDesktop && <Popover
          label={"Rating filter"}
          align="end"
          variant="menu"
          renderTrigger={p => (
            <button
              {...p}
              className={`lib-filter-btn lib-icon-btn lib-rating-btn${ratingFilter !== "all" ? " is-on" : ""}`}
              aria-label="Rating filter"
              title="Rating filter"
            >
              <IconStar size={15} />
            </button>
          )}
        >
          {close => (
            <>
              <button
                className={`dropdown__item dropdown__item--check${ratingFilter === "all" ? " is-on" : ""}`}
                onClick={() => { setRatingFilter("all"); close(); }}
              >
                <span>All ratings</span>
                {ratingFilter === "all" && <IconCheck size={13} />}
              </button>
              {ratingOptions.map((o: any) => (
                <button key={o.value}
                  className={`dropdown__item dropdown__item--check${ratingFilter === o.value ? " is-on" : ""}`}
                  onClick={() => { setRatingFilter(o.value); close(); }}
                >
                  <span>{o.label}</span>
                  <span className="lib-rating-count">{o.count}</span>
                </button>
              ))}
            </>
          )}
        </Popover>}
        <Popover
          label={"Sort"}
          align="end"
          variant="menu"
          renderTrigger={p => (
            <button
              {...p}
              className="lib-filter-btn lib-icon-btn lib-sort-btn"
              aria-label={SORT_OPTIONS.find(o => o.value === (sortKey || "recent"))?.["en"] ?? "Sort"}
              title={SORT_OPTIONS.find(o => o.value === (sortKey || "recent"))?.["en"] ?? "Sort"}
            >
              <IconSort size={15} /><span>{SORT_OPTIONS.find(o => o.value === (sortKey || "recent"))?.en ?? "Sort"}</span>
            </button>
          )}
        >
          {close => SORT_OPTIONS.map(o => (
            <button key={o.value}
              className={`dropdown__item dropdown__item--check${(sortKey || "recent") === o.value ? " is-on" : ""}`}
              onClick={() => { setSortKey(o.value); close(); }}
            >
              <span>{o.en}</span>
              {(sortKey || "recent") === o.value && <IconCheck size={13} />}
            </button>
          ))}
        </Popover>
        {!isDesktop && <LibraryMoreMenu selectMode={selectMode} exitSelect={exitSelect} setSelectMode={setSelectMode} ratingFilter={ratingFilter} setRatingFilter={setRatingFilter} ratingOptions={ratingOptions} />}
      </div>
    </div>
  );
}

function LibrarySelectBar({ selected, sortedLength, selectAll, confirmDelete, groupPlan, onGroup }: any) {
  return (
    <div className="select-bar library-select-bar">
      <span className="select-bar__count">
        {`${selected.size} selected`}
      </span>
      <button className="btn btn--sm" onClick={selectAll}>
        {selected.size === sortedLength ? ("Clear") : ("Select all")}
      </button>
      <button
        className="btn btn--sm"
        disabled={groupPlan.mode === "blocked"}
        title={groupPlan.mode === "blocked" ? groupPlan.reason : "Put the selected books into one series"}
        onClick={onGroup}
      >
        {"Group"}
      </button>
      <button className="btn btn--sm btn--danger" disabled={!selected.size} onClick={confirmDelete}>
        {"Delete"}
      </button>
    </div>
  );
}

function LibraryEmptyState({ loading, filtered }: any) {
  return (
    loading ? <LoadingPrimitive /> : (
      <div className="library-empty">
        {filtered ? ("No matching books") : ("No books yet")}
      </div>
    )
  );
}

function LibraryBookList({
  displayItems, selected, selectMode,
  openBook, toggleSelected, onAuthor, toggleStarred,
  onDelete, setRating, setComments, onTagSearch, dndFor, page, pageDir,
}: any) {
  return (
    <>
      {/* key = page: the list remounts on a page change, which restarts the shared `page-slide` animation (Pager.css) */}
      <div className="feed-list page-slide" key={page} data-dir={pageDir}>
        {displayItems.map((item: any) => item.type === "rating-group" ? (
          <div key={item.key} className="library-rating-group">{item.label}</div>
        ) : (
          <FeedCard
            key={item.key}
            book={item.book}
            selected={selected.has(item.book.id)}
            selectMode={selectMode}
            onOpen={(book: any) => openBook(book, true)}
            onOpenBook={(id: string) => openBook({ id }, false)}
            onFix={(book: any) => openBook(book, false)}
            onDeleteBook={(book: any) => onDelete?.([book.id])}
            onSelect={toggleSelected}
            onAuthor={(name: any, book: any) => onAuthor?.(name, book)}
            toggleStarred={toggleStarred}
            setRating={setRating}
            setComments={setComments}
            onTagSearch={onTagSearch}
            dnd={dndFor(item.book)}
          />
        ))}
      </div>
    </>
  );
}

function LibraryModals({
  bulkDeleteOpen, selected, setBulkDeleteOpen, runBulkDelete, annotationCount,
}: any) {
  return (
    <>
      <ConfirmSheet
        open={bulkDeleteOpen}
        title={"Delete selected"}
        message={`Move ${selected.size} selected item${selected.size === 1 ? "" : "s"} to trash?`}
        detail={`${annotationDeleteNotice(annotationCount)} Library entries and raw sidecar state will be updated together. Server errors will be shown if a delete fails.`.trim()}
        confirmLabel={"Delete"}
        cancelLabel={"Cancel"}
        onCancel={() => setBulkDeleteOpen(false)}
        onConfirm={runBulkDelete}
      />
    </>
  );
}

// Books per page of the numbered library list.
const LIBRARY_PAGE_SIZE = 30;

function LibraryScreen({
  books, openBook,
  toggleStarred,
  sortKey: savedSortKey, setSortKey,
  activeCategory, setActiveCategory,
  ratingFilter = "all", setRatingFilter,
  loading = false,
  onDelete, onGrouped,
  isDesktop = false, onAuthor, onTagSearch,
  setRating, setComments, annotationsOf,
  homeTick = 0,
}: any) {
  const sortKey = normalizeSortKey(savedSortKey);
  // Page lives in the URL (?page=N) so back / refresh restore it; a new filter / sort is a new list -> page 1.
  // homeTick (header Library button) counts as a new list too, so it lands on page 1.
  const { page, setPage, pageDir, setPageDir } = useLibraryPage(`${activeCategory}|${sortKey}|${ratingFilter}|${homeTick}`);
  const lastHomeTick = React.useRef(homeTick);
  React.useEffect(() => {
    if (lastHomeTick.current === homeTick) return;
    lastHomeTick.current = homeTick;
    window.scrollTo({ top: 0, left: 0, behavior: "auto" });
  }, [homeTick]);
  const listTopRef = React.useRef<HTMLDivElement>(null);
  // Derived from the recent sort itself, so it can never diverge from what
  // Derived from the recent sort itself -- see pickContinueBooks above.
  // The tab filters the Continue rows too: Thread shows the threads read last, Marked the marked ones read last, and so on.
  const recentBooks = React.useMemo(() => {
    const kind = activeCategory || "All";
    const pool = kind === "All" ? books
      : kind === "starred" ? books.filter((b: any) => b.starred)
      : books.filter((b: any) => contentCategoryOf(b) === kind);
    return pickContinueBooks(pool);
  }, [books, activeCategory]);

  const { kindCounts, sorted } = React.useMemo(() => {
    // Rating filter first, on raw books (before the series dedupe, like Starred): a
    // series row is kept when the volume that has that rating is not the representative.
    const pool = ratingFilter === "all" ? books : books.filter((b: any) => String(ratingBucket(b)) === ratingFilter);
    // One row per series (see dedupeSeriesForList's own comment).
    const byTag = dedupeSeriesForList(pool);

    // Kind counts — single pass instead of 3 separate filter() calls
    // Starred filters BEFORE the series dedupe: a single starred volume must keep
    // its series visible even when the representative volume is not the starred one.
    const starred = dedupeSeriesForList(pool.filter((b: any) => b.starred));
    const kindCounts = { All: byTag.length, text: 0, image: 0, thread: 0, starred: starred.length };
    for (const b of byTag) {
      const k = contentCategoryOf(b);
      if (k === "text")        kindCounts.text++;
      else if (k === "image")  kindCounts.image++;
      else if (k === "thread") kindCounts.thread++;
    }

    // Category filter
    let filtered = byTag;
    if (activeCategory === "starred") filtered = starred;
    else if (activeCategory && activeCategory !== "All") filtered = byTag.filter((b: any) => contentCategoryOf(b) === activeCategory);

    // Sort
    const sorted = sortBooks(filtered, sortKey, { seriesRelease: sortKey === "released" ? latestReleaseBySeries(pool) : undefined });

    return { kindCounts, sorted };
  }, [books, activeCategory, sortKey, ratingFilter]);

  const totalPages = Math.max(1, Math.ceil(sorted.length / LIBRARY_PAGE_SIZE));
  const currentPage = Math.min(page, totalPages);
  const pageBooks = React.useMemo(
    () => sorted.slice((currentPage - 1) * LIBRARY_PAGE_SIZE, currentPage * LIBRARY_PAGE_SIZE),
    [sorted, currentPage],
  );
  // Rating group headers are built per page, so a page that starts mid-group still says which group it is in.
  const displayItems = React.useMemo(() => {
    const showRatingGroups = (sortKey || "recent") === "rating";
    const items: any[] = [];
    let lastBucket: any = null;
    for (const book of pageBooks) {
      const bucket = ratingBucket(book);
      if (showRatingGroups && bucket !== lastBucket) {
        items.push({ type: "rating-group", key: `rating-${bucket}`, label: ratingGroupLabel(bucket) });
        lastBucket = bucket;
      }
      items.push({ type: "book", key: book.id, book });
    }
    return items;
  }, [pageBooks, sortKey]);

  // A list shorter than `page` (delete / still loading) shows its last page via currentPage; `page` itself is never
  // clamped, or a page restored from the URL would be lost while the library is still arriving.

  function goToPage(next: number) {
    const target = Math.min(Math.max(next, 1), totalPages);
    if (target === currentPage) return;
    setPageDir(target > currentPage ? "next" : "prev");
    setPage(target);
    listTopRef.current?.scrollIntoView?.({ block: "start", behavior: "smooth" });
  }

  const ratingOptions = React.useMemo(() => ratingFilterOptions(books), [books]);

  const {
    selectMode, setSelectMode, selected, bulkDeleteOpen, setBulkDeleteOpen,
    toggleSelected, selectAll, exitSelect, confirmDelete, runBulkDelete,
  } = useLibrarySelectMode(sorted, onDelete);

  // Books being grouped: the select-bar selection, or the pair/selection from a row drag.
  const [groupBooks, setGroupBooks] = React.useState<any[] | null>(null);
  const selectedPlan = React.useMemo(() => planGroup(books.filter((b: any) => selected.has(b.id))), [books, selected]);
  const groupPlan = React.useMemo(() => (groupBooks ? planGroup(groupBooks) : selectedPlan), [groupBooks, selectedPlan]);
  const { dndFor } = useRowDragGroup({ books, selected, enabled: isDesktop, onGroup: setGroupBooks });

  return (
    <SeriesMembersContext.Provider value={books}>
    <SeriesSortContext.Provider value={sortKey || "recent"}>
    <div className="screen library-screen">
      <div className="lib-body">
        {/* Center content */}
        <div className="col-scroll">
          <div className="col col--narrow">

            {/* Hero — continue reading */}
            <ContinueRows books={recentBooks} allBooks={books} openBook={openBook} />

            {/* Main — all books controls + list */}
            <div className="library-main" ref={listTopRef}>

            {/* Toolbar: kind-filter pills + view controls. There is no "My Library" heading: the app bar already says Library. */}
            <LibraryToolbar
              isDesktop={isDesktop}
              shownCount={sorted.length}
              kindCounts={kindCounts}
              activeCategory={activeCategory}
              setActiveCategory={setActiveCategory}
              ratingFilter={ratingFilter}
              setRatingFilter={setRatingFilter}
              ratingOptions={ratingOptions}
              selectMode={selectMode}
              exitSelect={exitSelect}
              setSelectMode={setSelectMode}
              sortKey={sortKey}
              setSortKey={setSortKey}
            />

            {selectMode && (
              <LibrarySelectBar
                selected={selected}
                sortedLength={sorted.length}
                selectAll={selectAll}
                confirmDelete={confirmDelete}
                groupPlan={selectedPlan}
                onGroup={() => setGroupBooks(books.filter((b: any) => selected.has(b.id)))}
              />
            )}

            {sorted.length === 0 && (
              <LibraryEmptyState loading={loading} filtered={(Boolean(activeCategory) && activeCategory !== "All") || ratingFilter !== "all"} />
            )}

            <LibraryBookList
              displayItems={displayItems}
              selected={selected}
              selectMode={selectMode}
              openBook={openBook}
              toggleSelected={toggleSelected}
              onAuthor={onAuthor}
              toggleStarred={toggleStarred}
              onDelete={onDelete}
              setRating={setRating}
              setComments={setComments}
              onTagSearch={onTagSearch}
              dndFor={dndFor}
              page={currentPage}
              pageDir={pageDir}
            />
            <Pager page={currentPage} totalPages={totalPages} onPage={goToPage} label="Library pages" />
            </div>{/* /library-main */}
          </div>
        </div>

      </div>
      <LibraryModals
        bulkDeleteOpen={bulkDeleteOpen}
        selected={selected}
        setBulkDeleteOpen={setBulkDeleteOpen}
        runBulkDelete={runBulkDelete}
        annotationCount={bulkDeleteOpen ? (annotationsOf?.([...selected]) ?? 0) : 0}
      />
      {groupBooks && groupPlan.mode !== "blocked" && (
        <GroupSeriesModal
          plan={groupPlan}
          onClose={() => setGroupBooks(null)}
          onDone={(queued: boolean) => { setGroupBooks(null); exitSelect(); if (!queued) onGrouped?.(); }}
        />
      )}
    </div>
    </SeriesSortContext.Provider>
    </SeriesMembersContext.Provider>
  );
}

export { LibraryScreen, BookDetailScreen, AuthorScreen, sortBooks, pickContinueBooks, dedupeSeriesForList }
