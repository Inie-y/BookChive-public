import { annotationDeleteNotice } from "../../../data/annotationScope"
import { IconBack, IconChevron, IconEdit, IconImages, IconList, IconMore, IconSliders, IconTrash } from "../../../icons"
import React from "react"
import { BookCommentDialog, BookOpinionItems } from "./BookOpinion"
import { ActionBtn } from "../../../components/ActionBtn"
import { AppHeader } from "../../../components/AppHeader"
import { AppBreadcrumb, type BreadcrumbItem } from "../../../components/AppNav"
import { AudioMenuItem } from "./AudioBar"
import { Popover } from "../../../components/Popover"
import { ConfirmSheet } from "../../../components/ConfirmSheet"

type ReaderChromeProps = {
  bookTitle: string
  /** Highlights + notes of the open book, named in the delete warning. */
  annotationCount?: number
  onNav: (screen: string) => void
  breadcrumbOpen: boolean
  setBreadcrumbOpen: React.Dispatch<React.SetStateAction<boolean>>
  /** <Popover> owns the "…" menu's open state; article mode mirrors it up
   *  to suppress keyboard page-turn while the menu is open. Thread mode
   *  has no keyboard page-turn, so it doesn't pass this. */
  setReaderMenuOpen?: (open: boolean) => void
  setSettingsOpen: React.Dispatch<React.SetStateAction<boolean>>
  audio: any
  onEditBook?: () => void
  /** The open book's rating and comments, given from the "…" menu. */
  book?: any
  setRating?: (id: string, value: number) => void
  setComments?: (id: string, comments: any[]) => void
  /** Moves the open book to the trash. The "…" menu shows Delete only when the host passes this; a confirm sheet comes first. */
  onDeleteBook?: () => void

  // Chapter nav -- article-only (a thread is one continuous scroll, no
  // chapter list, no page/scroll mode, no prev/next). Every prop in this
  // group is optional and the TOC button, page indicator, and footer nav
  // each render only when their own inputs are present; ThreadReader
  // simply never passes any of them.
  idx?: number
  total?: number
  pageMode?: string
  pageInfo?: { current: number; total: number }
  tocOpen?: boolean
  setTocOpen?: React.Dispatch<React.SetStateAction<boolean>>
  audioState?: string
  chromeHidden?: boolean
  handlePrevClick?: () => void
  handleNextClick?: () => void
  /** A neighboring volume of the same series exists: keep the boundary button enabled. */
  canCrossPrev?: boolean
  canCrossNext?: boolean
  /** The open book's place in its series: the footer then reads "3/12" instead of the chapter number. */
  seriesPos?: { at: number; total: number } | null
  /** The footer's number opens the list it counts (the series' files, or the chapters). */
  onPosClick?: () => void
  posLabel?: string
  sourceUrl?: string
  recrawlStatus?: string
  onRecrawl?: () => void

  // Image view toggle -- thread-only (articles have no gallery view).
  imgView?: "grid" | "column"
  toggleImgView?: () => void
}

// Top app-bar + (article-only) footer chapter-nav. Shared by ArticleReader
// and ThreadReader (was two separate files, ReaderChrome.tsx/
// ThreadTopBar.tsx, merged 2026-09-17 -- both wrapped the same
// AppHeader/breadcrumb/bookmark/Popover-menu-with-Audio+Settings+Edit
// shell; only the extra chrome around it differed: article adds a TOC
// toggle, page indicator, recrawl menu item, and the footer nav; thread
// adds the grid/column image-view toggle instead).
export function ReaderChrome({
  bookTitle, annotationCount = 0, onNav, breadcrumbOpen, setBreadcrumbOpen,
  setReaderMenuOpen, setSettingsOpen,
  audio, onEditBook, onDeleteBook, book, setRating, setComments,
  idx, total, pageMode, pageInfo,
  tocOpen, setTocOpen,
  audioState, chromeHidden,
  handlePrevClick, handleNextClick, canCrossPrev, canCrossNext, seriesPos, onPosClick, posLabel,
 
  imgView, toggleImgView,
}: ReaderChromeProps) {
  const [confirmDelete, setConfirmDelete] = React.useState(false)
  const [commentsOpen, setCommentsOpen] = React.useState(false)

  // The Android app's navigation bar follows the footer (hooks/useAppBars.ts).
  React.useEffect(() => {
    const root = document.documentElement
    root.dataset.readerChrome = chromeHidden ? "hidden" : "shown"
    return () => { delete root.dataset.readerChrome }
  }, [chromeHidden])

  const place = seriesPos ? `${seriesPos.at + 1}/${seriesPos.total}` : (idx ?? 0) + 1

  const breadcrumbItems: BreadcrumbItem[] = [
    { label: "Library", path: "/library", screen: "library" },
    { label: bookTitle, path: "/library/book", screen: "detail" },
  ]

  return (
    <>
      {/* Top bar — same shared AppHeader/breadcrumb every other screen uses */}
      <AppHeader>
        <AppBreadcrumb
          items={breadcrumbItems}
          rootScreen="library"
          open={breadcrumbOpen}
          setOpen={setBreadcrumbOpen}
          onNav={onNav}
        />
        <span className="app-header__spacer" />
        {pageMode === "page" && pageInfo && pageInfo.total > 1 && (
          <span className="reader-head-page">
            {`Pg ${pageInfo.current + 1}/${pageInfo.total}`}
          </span>
        )}
        {total !== undefined && total > 1 && setTocOpen && (
          <button
            className={`icon-btn ${tocOpen ? "is-on" : ""}`}
            onClick={() => setTocOpen(v => !v)}
            aria-label={"Contents"}
            aria-expanded={tocOpen}
            title="Contents"
          >
            <IconList size={18} />
          </button>
        )}
        <Popover
          label="Menu"
          align="end"
          variant="menu"
          className="reader-menu"
          onOpenChange={setReaderMenuOpen}
          renderTrigger={p => (
            <button {...p} className={`icon-btn ${p["aria-expanded"] ? "is-on" : ""}`} aria-label="Reader actions">
              <IconMore size={17} />
            </button>
          )}
        >
          {close => (
            <>
              {book && (
                <BookOpinionItems book={book} setRating={setRating} onDone={close}
                  onComment={setComments ? () => setCommentsOpen(true) : undefined} />
              )}
              <AudioMenuItem audio={audio} onDone={close} />
              {toggleImgView && (
                <button className="dropdown__item" role="menuitem"
                  onClick={() => { toggleImgView(); close() }}>
                  <IconImages size={18} />
                  <span>{imgView === "grid" ? "Show full images" : "Show images as a grid"}</span>
                </button>
              )}
              {onEditBook && (
                <button className="dropdown__item" role="menuitem"
                  onClick={() => { close(); onEditBook(); }}>
                  <IconEdit size={18} />
                  <span>Edit file</span>
                </button>
              )}
              <button className="dropdown__item" role="menuitem" onClick={() => { setSettingsOpen(v => !v); close() }}>
                <IconSliders size={18} />
                <span>Settings</span>
              </button>
              {onDeleteBook && (
                <button className="dropdown__item dropdown__item--danger" role="menuitem"
                  onClick={() => { close(); setConfirmDelete(true) }}>
                  <IconTrash size={18} />
                  <span>Delete</span>
                </button>
              )}
            </>
          )}
        </Popover>
      </AppHeader>

      {commentsOpen && book && setComments && (
        <BookCommentDialog book={book} setComments={setComments} onClose={() => setCommentsOpen(false)} />
      )}

      {onDeleteBook && (
        <ConfirmSheet
          open={confirmDelete}
          title="Delete book"
          message={`Delete "${bookTitle}"?`}
          detail={`The book moves to the trash. ${annotationDeleteNotice(annotationCount)}`.trim()}
          confirmLabel="Delete"
          onCancel={() => setConfirmDelete(false)}
          onConfirm={() => { setConfirmDelete(false); onDeleteBook() }}
        />
      )}

      {/* Footer nav, gated on handlePrevClick/handleNextClick being provided:
          chapters for an article, the series' threads for a thread in a series. */}
      {handlePrevClick && handleNextClick && (
        <div className={`read-foot${(audioState !== "idle" || chromeHidden) ? " read-foot--hidden" : ""}`}>
          <ActionBtn
            onClick={handlePrevClick}
            disabled={idx === 0 && (pageMode === "scroll" || pageInfo?.current === 0) && !canCrossPrev}
            aria-label={"Previous chapter"}
          >
            <IconBack size={18} />
          </ActionBtn>
          {/* A one-chapter file of a series shows its place in the series ("3/12", user request 2026-11-29); otherwise
              the current chapter number alone (user request 2026-08-27). */}
          {onPosClick
            ? <button type="button" className="read-foot__pos read-foot__pos--open tnum" onClick={onPosClick}
                aria-label={`${posLabel || "Contents"}: ${place}`}>{place}</button>
            : <span className="read-foot__pos tnum">{place}</span>}
          <ActionBtn
            onClick={handleNextClick}
            disabled={idx === (total ?? 0) - 1 && (pageMode === "scroll" || (pageInfo && pageInfo.current >= pageInfo.total - 1)) && !canCrossNext}
            aria-label={"Next chapter"}
          >
            <IconChevron size={18} />
          </ActionBtn>
        </div>
      )}
    </>
  )
}
