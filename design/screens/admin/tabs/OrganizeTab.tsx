import type { AdminOperation } from "../adminApi"
import { BookPanel } from "../components/BookPanel"
import { LoadingPrimitive } from "../../../components/LoadingPrimitive"
import { AdultMark } from "../../../components/LibraryCommon"
import type { BookItem } from "../adminApi"
import React from "react"
import { NoAuthorBulk, noAuthorBooks } from "../components/NoAuthorBulk"
import { PairingReview } from "../components/PairingReview"
import type { SeriesChange } from "../seriesMembership"

// Shown when browsing with no search query and no book open. `books` here
// is the full (up to 5000-item) list AdminScreen fetches once -- rendering
// every one of those was the "search engine feels mobile-scale" complaint
// (user request, 2026-08-27), unrelated to the actual search endpoint's own
// power. `/api/files/output` already sorts by `modified` descending
// server-side (server/api/library_cache.py), so the first N of the
// un-searched `books` array are already "recently added/changed" with no
// extra client-side sort needed.
const RECENT_BOOKS_COUNT = 8

// Extracted out of OrganizeTab's own JSX (lint:size:ts complexity gate --
// each row's own conditionals no longer count against the parent
// function's complexity score).
function BookRow({ book, isActive, onSelect }: { book: BookItem; isActive: boolean; onSelect: () => void }) {
  return (
    <button
      className={`adm-book-row${isActive ? " is-active" : ""}`}
      onClick={onSelect}
    >
      <div className="p p--compact adm-book-row-title">
        {book.adult && <AdultMark />}
        {book.title}
      </div>
      <div className="p p--faint p--sm adm-book-row-meta">
        {book.author}
        {book.chapterCount ? <span className="adm-ch-count"> · {book.chapterCount}</span> : null}
      </div>
    </button>
  )
}

// The all-files list: what this tab is while no book is open (search, "Recently added", the no-author shortcut).
function FileListColumn({ books, loading, search, setSearch, selectedId, onOpen, onBookChanged }: {
  books: BookItem[]
  loading: boolean
  search: string
  setSearch: (v: string) => void
  selectedId: string | null
  onOpen: (id: string) => void
  onBookChanged?: (id: string, patch: Partial<BookItem>) => void
}) {
  const isSearching = search.trim().length > 0
  const listBooks = isSearching ? books : books.slice(0, RECENT_BOOKS_COUNT)
  // Works with no known author, listed together so one name can be set for several (see NoAuthorBulk).
  const missingAuthor = React.useMemo(() => noAuthorBooks(books), [books])
  const [showNoAuthor, setShowNoAuthor] = React.useState(false)
  const noAuthorMode = showNoAuthor && !isSearching

  return (
    <div className="adm-list-col">
      <div className="adm-search-wrap">
        <input
          className="adm-search"
          placeholder={"Search title or author…"}
          value={search}
          onChange={e => setSearch(e.target.value)}
        />
      </div>

      {loading && <LoadingPrimitive />}
      {!isSearching && !noAuthorMode && <PairingReview />}
      {!isSearching && !loading && (missingAuthor.length > 0 || showNoAuthor) && (
        <button type="button" className="adm-btn adm-btn--ghost adm-btn--sm adm-noauthor-toggle" aria-pressed={showNoAuthor}
          onClick={() => setShowNoAuthor(v => !v)}>
          {showNoAuthor ? "Back to recent" : `No author (${missingAuthor.length})`}
        </button>
      )}
      {noAuthorMode ? (
        <NoAuthorBulk books={missingAuthor} activeId={selectedId} onOpen={onOpen}
          onApplied={(id, patch) => onBookChanged?.(id, patch)} />
      ) : (
        <>
          {!isSearching && !loading && listBooks.length > 0 && (
            <div className="p p--faint p--sm adm-list-section-label">{"Recently added"}</div>
          )}
          <div className="adm-book-list">
            {listBooks.map(b => (
              <BookRow key={b.id} book={b} isActive={selectedId === b.id} onSelect={() => onOpen(b.id)} />
            ))}
            {!loading && listBooks.length === 0 && <div className="p p--faint p--compact adm-empty">{"No results"}</div>}
          </div>
        </>
      )}
    </div>
  )
}

export function OrganizeTab({ books, allBooks, loading, search, setSearch, selectedId, setSelectedId, runOp, onBookChanged, onSeriesChange, setToast }: {
  /** what the list shows (the search result while searching) */
  books: BookItem[]
  /** the whole file list: the open file's series is read from it, whatever the search box says */
  allBooks?: BookItem[]
  loading: boolean
  search: string
  setSearch: (v: string) => void
  selectedId: string | null
  setSelectedId: (v: string | null) => void
  runOp: (op: AdminOperation, extraArg?: string) => void
  onBookChanged?: (id: string, patch: Partial<BookItem>) => void
  /** a series write succeeded: the owner patches its file list */
  onSeriesChange?: (change: SeriesChange) => void
  setToast?: (message: string) => void
}) {
  const showPanel = selectedId !== null
  const isSearching = search.trim().length > 0

  return (
    <div className={`adm-books-layout${showPanel ? " has-panel" : ""}`}>
      {/* Series first (user request 2026-10-31, reversing the 2026-09-03 "always-visible master-detail list"): with a
          book open, the sidebar is the SERIES the book belongs to (BookPanel > SeriesPanel) and the all-files list is
          gone -- other files are reached through the "Search other books" box at the top of that sidebar, or the
          back arrow. With no book open this tab is the list, full width. */}
      {!showPanel && (
        <FileListColumn
          books={books} loading={loading} search={search} setSearch={setSearch} selectedId={selectedId}
          onOpen={setSelectedId} onBookChanged={onBookChanged}
        />
      )}

      {showPanel ? (
        <div className="adm-panel-col">
          <BookPanel
            key={selectedId}
            bookId={selectedId!}
            onClose={() => setSelectedId(null)}
            onChanged={patch => onBookChanged?.(selectedId!, patch)}
            onRunOp={runOp}
            search={search}
            setSearch={setSearch}
            switchResults={isSearching ? books : []}
            onSelectBook={setSelectedId}
            allBooks={allBooks ?? books}
            booksLoading={loading}
            onSeriesChange={onSeriesChange}
            setToast={setToast}
          />
        </div>
      ) : (
        <div className="adm-panel-placeholder">
          <p className="adm-panel-placeholder__title">
            {"Select a document to edit"}
          </p>
          <p className="p p--faint adm-panel-placeholder__caption">
            {"Select an item from the list on the left. New works are added from the Import section on the Crawl tab."}
          </p>
        </div>
      )}
    </div>
  )
}
