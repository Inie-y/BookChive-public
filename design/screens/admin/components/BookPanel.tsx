import { IconSearch } from "../../../icons"
import React from "react"
import { notifyRefresh } from "../adminApi"
import type { AdminOperation, BookDetail, BookItem } from "../adminApi"
import { BookEditPage } from "../../../components/BookEditPage"
import { LoadingPrimitive } from "../../../components/LoadingPrimitive"
import { apiFetchBookDetail } from "../../../data/libraryClient"
import { SeriesPanel } from "./SeriesPanel"
import type { SeriesChange } from "../seriesMembership"

const DELETE_OP: AdminOperation = {
  id: 'delete-entry', kind: 'manage', danger: true, titleEn: 'Delete entry', descEn: 'Move entry to trash.',
}

// Replaces the Edit tab's own book-search sidebar (deleted entirely once a
// book is open, see OrganizeTab.tsx) -- lives in ChapterSidebar's top row
// instead, to the left of the collapse toggle (user request, 2026-08-27:
// "1번 사이드바를 삭제하고 ... 검색 탭만 2번 사이드바에 ... 넣어"). Reuses
// the SAME search/switchResults wiring OrganizeTab's own list used to
// (AdminScreen's debounced /api/files/output?q= query), just relocated.
function BookSwitcherSearch({ search, setSearch, results, onSelectBook, currentBookId }: {
  search: string
  setSearch: (v: string) => void
  results: BookItem[]
  onSelectBook: (id: string) => void
  currentBookId: string
  }) {
  const [focused, setFocused] = React.useState(false)
  const filtered = results.filter(b => b.id !== currentBookId)
  const showResults = focused && search.trim().length > 0

  function pick(id: string) {
    onSelectBook(id)
    setSearch("")
  }

  return (
    <div className="adm-toc-search">
      <IconSearch size={13} stroke={1.8} className="adm-toc-search__icon" />
      <input
        className="adm-toc-search__input"
        placeholder={"Search other books…"}
        value={search}
        onChange={e => setSearch(e.target.value)}
        onFocus={() => setFocused(true)}
        // Delayed so a click on a result (onMouseDown, fires before blur)
        // still registers before the dropdown unmounts.
        onBlur={() => setTimeout(() => setFocused(false), 150)}
      />
      {showResults && (
        <div className="adm-toc-search__results">
          {filtered.slice(0, 8).map(b => (
            <button key={b.id} className="adm-toc-search__row" onMouseDown={() => pick(b.id)}>
              <span className="p p--sm adm-toc-search__row-title">{b.title}</span>
              <span className="p p--faint adm-toc-search__row-author">{b.author}</span>
            </button>
          ))}
          {filtered.length === 0 && (
            <div className="p p--faint p--sm adm-toc-search__empty">{"No results"}</div>
          )}
        </div>
      )}
    </div>
  )
}

export function BookPanel({
  bookId, onClose, onChanged, onRunOp, search, setSearch, switchResults, onSelectBook,
  allBooks, booksLoading = false, onSeriesChange, setToast,
}: {
  bookId: string
  onClose: () => void
  onChanged?: (patch: Partial<BookItem>) => void
  onRunOp?: (op: AdminOperation, extraArg?: string) => void
  search: string
  setSearch: (v: string) => void
  switchResults: BookItem[]
  onSelectBook: (id: string) => void
  // The whole file list (not the search-filtered one) and where to report a series change: with both given, the
  // series the file belongs to is the sidebar's main panel (user request 2026-10-31). Without them (a host that
  // has no list) the sidebar stays the plain chapter list.
  allBooks?: BookItem[]
  booksLoading?: boolean
  onSeriesChange?: (change: SeriesChange) => void
  setToast?: (message: string) => void
  }) {
  const [detail, setDetail]   = React.useState<BookDetail | null>(null)
  const [loading, setLoading] = React.useState(true)

  // Kept as this panel's own fetch (separate from BookEditPage's internal
  // one below) purely for the header title/author/bad-title badge and the
  // admin-only delete action, which need book-level facts independent of
  // BookEditPage's own editing state -- see devlogs/TODO.md sub-item 2.
  React.useEffect(() => {
    setLoading(true)
    setDetail(null)
    apiFetchBookDetail(bookId)
      .then(({ data }) => setDetail({ ...data.book, chapters: data.chapters || [] }))
      .catch(() => setDetail(null))
      .finally(() => setLoading(false))
  }, [bookId])

  function handleDelete() {
    if (!detail) return
    onRunOp?.(DELETE_OP, detail.id)
  }

  if (loading) return <LoadingPrimitive />
  if (!detail) return <div className="p p--faint p--compact adm-panel-loading adm-msg--err">Load failed</div>

  return (
    <div className="adm-book-panel">
      <BookEditPage
        bookId={bookId}
        onChanged={patch => {
          // Keep this panel's own `detail` (header title/author, bad-title
          // badge) in sync -- BookEditPage owns a separate internal detail
          // state, so without this the header would show stale data until
          // the panel is closed and reopened.
          setDetail(d => d ? { ...d, ...patch } : d)
          onChanged?.(patch)
          notifyRefresh()
        }}
        onChapterSaved={() => notifyRefresh()}
        // Merged into BookEditPage's own .editor-topbar instead of a
        // second stacked header bar above it (user request, 2026-08-27 --
        // the split "분리/재크롤/재크롤" bar and the "Save" bar were once
        // separate; that bar was deleted entirely, see devlogs/TODO.md, and
        // what remains (title/author/badge, delete) now shares the one
        // remaining bar with Save).
        headerLeft={
          <div className="adm-book-panel-head">
            <button className="adm-back-btn" onClick={onClose} aria-label="Back to the file list" title="Back to the file list">←</button>
            <div className="adm-book-panel-title">
              <h2>{detail.title}</h2>
              <div className="p p--faint p--sm adm-book-panel-author">{detail.author}</div>
              {/^post_\d+$/.test(detail.title) && (
                <div className="adm-bad-title-badge">Needs a title fix — recover via recrawl</div>
              )}
            </div>
          </div>
        }
        headerActions={onRunOp && (
          <button
            className="adm-btn adm-btn--sm adm-btn--danger"
            onClick={handleDelete}
            title="Move to trash"
          >
            Delete
          </button>
        )}
        sidebarTop={
          <BookSwitcherSearch
            search={search}
            setSearch={setSearch}
            results={switchResults}
            onSelectBook={onSelectBook}
            currentBookId={bookId}
          />
        }
        seriesPanel={allBooks && onSeriesChange ? (
          <SeriesPanel
            books={allBooks}
            bookId={bookId}
            loading={booksLoading}
            onOpen={onSelectBook}
            onChange={onSeriesChange}
            setToast={setToast ?? (() => {})}
          />
        ) : undefined}
      />
    </div>
  )
}
