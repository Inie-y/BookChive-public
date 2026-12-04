import React from "react"
import { TocSheet } from "../../../reader-settings"
import { displayTitle } from "../../../utils"
import { chapterLabel, cleanAdultLabel } from "../../../components/LibraryCommon"
import { useReaderAudio } from "../../../hooks/useReaderAudio"
import { computeHighlightBlockIndices, blockIndexOf, allBlockIndices } from "../../../reader-utils"
import { useSelectionHighlight, useHighlightNotePopup, selectionBarSpot, useSelectionEvents } from "../shared/useSelectionHighlight"
import { BodyText } from "../shared/BodyText"
import { ArticleHeader } from "./ArticleHeader"
import { ReaderChrome } from "../shared/ReaderChrome"
import { AudioBar } from "../shared/AudioBar"
import { noticePictures } from "../shared/noticePictures"
import { AuthorWorksSection } from "../../../reader-author-works"
import { SourceStatusBanner } from "./SourceStatusBanner"
import { ReaderOverlays } from "../shared/ReaderOverlays"
import { TocDesktopPanel } from "./TocDesktopPanel"
import { useReaderNavigation } from "./useReaderNavigation"
import { useFocusHighlight } from "../shared/useFocusHighlight"
import { useImageHighlight, ImageHighlightBar } from "../shared/useImageHighlight"
import { useResumePrompt } from "./useResumePrompt"
import { useReadingPosition } from "../shared/useReadingPosition"
import { useAuthorWorks } from "../shared/useAuthorWorks"
import { anchorHighlights } from "../../../data/highlightQuoteMatch"
import { useRecrawl } from "../../../hooks/useRecrawl"
import { useMarkChapterRead } from "../../../hooks/useMarkChapterRead"
import { TranslatedNotice } from "./TranslatedNotice"
import { seriesMembersFor } from "../shared/seriesChapterResolver"
import { ThreadSeriesSheet } from "../thread/ThreadSeriesSheet"

export function ArticleReader({
  book, chapterIndex, setChapterIndex,
  onNav, breadcrumbOpen, setBreadcrumbOpen,
  refetchBook,
  readChapters, markRead,
  fontScale, setFontScale,
  pageMode, setPageMode,
  theme, setTheme,
  readerFont, setReaderFont,
  highlights, addHighlight, deleteHighlight, updateHighlightNote,
  setToast,
  recentReads = [],
  readerPad = 32, setReaderPad,
  readerParaGap = 0.5, setReaderParaGap,
  readerLineHeight = 1.95, setReaderLineHeight,
  readerLetterSpacing = -0.003, setReaderLetterSpacing,
  readerAlign = "left", setReaderAlign,
  deleteChapter,
  deleteBook,
  openBook,
  onAuthor,
  onEditBook,
  libraryBooks, toggleStarred, setRating, setComments, onDeleteBook,
  isDesktop = false,
  seriesNeighbors,
  onCrossSeries,
  focus, onFocusDone, annotationsOf,
}: any) {
  const total = book.chapterCount
  const idx = chapterIndex
  const currentChapter = book.chapters?.[idx]
  const chapterTitle   = currentChapter?.title || chapterLabel(book, idx)
  const chapterAdult   = Boolean(currentChapter?.adult || book.chapterAdult?.[idx])
  const chapterBody    = currentChapter?.body || ""
  const chapterBlocks  = currentChapter?.blocks
  const key            = `${book.id}::${idx}`
  const savedHighlights    = highlights[key] || []
  // an old highlight without positions is anchored to the one run of blocks that reads as its lines (see anchorHighlights)
  const chapterHighlights  = React.useMemo(() => anchorHighlights(chapterBlocks, savedHighlights), [chapterBlocks, savedHighlights])
  const chapterImageCount  = Number(book.chapterImages?.[idx] || 0)
  const chapterCharCount   = Number(book.chapterChars?.[idx] || chapterBody.length || 0)
  const recrawl = useRecrawl(book.id, refetchBook)
  // A book filed as images reads as one strip in every chapter; in other books only a chapter that is mostly pictures does.
  const visualMode         = book.contentKind === "image" || (chapterImageCount > 0 && chapterCharCount <= chapterImageCount * 220)

  // Toast on recrawl completion/failure — covers both the always-visible
  // menu action and the source-status-error banner button below, neither of
  // which had a toast before (the banner only shows small inline text that's
  // easy to miss).
  const prevRecrawlStatus = React.useRef(recrawl.status)
  React.useEffect(() => {
    if (prevRecrawlStatus.current === recrawl.status) return
    prevRecrawlStatus.current = recrawl.status
    if (recrawl.status === "done") {
      setToast(recrawl.message || ("Recrawl complete"))
    } else if (recrawl.status === "error") {
      setToast(recrawl.message || ("Recrawl failed"))
    } else if (recrawl.status === "timeout") {
      setToast(recrawl.message || ("Timed out waiting for recrawl"))
    }
  }, [recrawl.status, recrawl.message, setToast])

  // ── UI panel state ──────────────────────────────────────────────────────────
  const [tocOpen,        setTocOpen]        = React.useState(false)
  const [seriesOpen,     setSeriesOpen]     = React.useState(false)
  // A one-chapter file of a series: the footer counts the series' files and opens their list.
  const members = React.useMemo(() => seriesMembersFor(libraryBooks, book), [libraryBooks, book.id])
  const inFileSeries = book.chapterCount <= 1 && members.length > 1
  const [readerMenuOpen, setReaderMenuOpen] = React.useState(false)
  const [settingsOpen,   setSettingsOpen]   = React.useState(false)

  const [lightboxSrc, setLightboxSrc] = React.useState<string | null>(null)
  const readBodyRef = React.useRef<HTMLDivElement>(null)

  // ── Click an existing highlight → note preview/edit + delete popup
  // (instant note preview + inline edit -- see useSelectionHighlight.tsx::useHighlightNotePopup) ──
  const {
    hlBarRef, hlTarget, openHighlightPopup, dismissHighlightPopup,
    editingNote, setEditingNote, startEditingNote, cancelEditingNote, saveEditingNote,
    deleteActiveHighlight,
    noteSheet, setNoteSheet, openFullNoteSheet,
  } = useHighlightNotePopup({
    storageIndex: idx,
    bookId: book.id,
    deleteHighlight, updateHighlightNote,
  })

  const imageHl = useImageHighlight({
    bookId: book.id, bookTitle: book.title, bookAuthor: book.author, storageIndex: idx,
    highlights: chapterHighlights, addHighlight, openHighlightPopup,
  })

  function handleBodyClickForMarks(e: React.MouseEvent) {
    const t = e.target as HTMLElement
    const markEl = t?.closest?.('mark.reader-mark') as HTMLElement | null
    if (markEl) {
      e.stopPropagation()
      const id = markEl.getAttribute('data-id')
      const h = chapterHighlights.find((x: any) => x.id === id)
      if (!h) return
      openHighlightPopup(h, markEl.getBoundingClientRect())
      return
    }
    if (hlTarget) dismissHighlightPopup()
  }

  // ── Selection → highlight bar (unified with ThreadReader's confirm-before-save
  // model, [Reader UX P1]: was previously instant-save-on-mouseup with no undo) ──
  const {
    selBarRef, selBar, setSelBar,
    commitHighlight, dismissIfIdle,
  } = useSelectionHighlight({
    storageIndex: idx,
    bookId: book.id, bookTitle: book.title, bookAuthor: book.author,
    addHighlight,
    onEscapeExtra: () => dismissHighlightPopup(),
    onSaved: (h, rect) => openHighlightPopup(h, rect, true),
  })

  function handleSelection() {
    const el = readBodyRef.current
    if (!el) { dismissIfIdle(); return }
    const sel = window.getSelection()
    if (!sel || sel.isCollapsed) { dismissIfIdle(); return }
    const text = sel.toString().trim()
    if (!text || text.length < 2) { dismissIfIdle(); return }
    const range = sel.getRangeAt(0)
    if (!el.contains(range.commonAncestorContainer)) { dismissIfIdle(); return }
    const rect = range.getBoundingClientRect()
    // [Highlight Position P2] Part② -- record which block(s) this selection
    // actually spans, so a duplicate line elsewhere in the chapter (e.g. a
    // bare "....") never lights up just because its text happens to match.
    // computeHighlightBlockIndices() falls back to undefined (legacy
    // text-only matching) whenever the position can't be trusted.
    const blockIndices = computeHighlightBlockIndices(
      text,
      blockIndexOf(range.startContainer),
      blockIndexOf(range.endContainer),
      allBlockIndices(el),
    )
    setSelBar({
      ...selectionBarSpot(rect),
      highlight: {
        id: `hl_${Date.now()}`, chapter_id: `${book.id}::${idx}`,
        chapter: idx, selected_text: text, text, color: "yellow", note: "",
        ...(blockIndices ? { blockIndices } : {}),
      },
    })
  }

  useSelectionEvents(handleSelection, typeof addHighlight === "function")

  // ── Navigation hook ─────────────────────────────────────────────────────────
  const {
    pageRef,
    pageInfo, chromeHidden,
    handleNextClick, handlePrevClick, handleBodyClick,
    chapterPct,
  } = useReaderNavigation({
    bookId: book.id, idx, total, pageMode, setChapterIndex, setToast, fontScale, chapterHighlights,
    settingsOpen, tocOpen, readerMenuOpen,
    readerPad, readerParaGap, readerLineHeight, readerLetterSpacing,
    seriesNeighbors, onCrossSeries,
  })

  // ── Read tracking — auto-mark on scroll-to-end ([Reader P1]) ────────────────
  useMarkChapterRead(key, chapterPct, markRead)

  // ── Opened from Notes > Open in reader: scroll to that highlight, not the chapter top ──
  useFocusHighlight({
    focus, onDone: onFocusDone ?? (() => {}),
    bodyRef: readBodyRef, scrollRef: pageRef, pageMode, ready: !!currentChapter,
  })

  // ── Mini hooks ─────────────────────────────────────────────────────────────
  // A highlight jump names its own chapter: "resume where you left off" must not move or cover it.
  const { resumePrompt, setResumePrompt } = useResumePrompt({
    book, chapterIndex, recentReads, setChapterIndex, suppress: !!focus,
  })
  useReadingPosition({
    bookId: book.id, chapter: idx, bodyRef: readBodyRef, ready: !!currentChapter, suppress: !!focus, setToast,
  })
  const { authorWorks } = useAuthorWorks(book)
  const isLastChapter = idx === total - 1

  // ── Audio ───────────────────────────────────────────────────────────────────
  const audio = useReaderAudio({
    chapterBody, blocks: chapterBlocks, bookId: book.id, idx, total, title: book.title, author: book.author,
    ...noticePictures(book),
    onNextBook: () => {
      if (!seriesNeighbors?.next || !onCrossSeries) return false
      onCrossSeries("next", seriesNeighbors.next)
      return true
    },
    onAdvanceChapter: (nextIdx: number) => setChapterIndex(nextIdx),
  })
  const { audioState, rate } = audio

  return (
    <div className={`screen reader-screen reader-mode-${pageMode}${visualMode ? " reader-visual" : ""}`}
         data-adult={book.adult || chapterAdult ? "1" : undefined}>

      <ReaderChrome
        book={book} setRating={setRating} setComments={setComments}
        bookTitle={displayTitle(book)} annotationCount={annotationsOf?.([book.id]) ?? 0}
        onNav={onNav} breadcrumbOpen={breadcrumbOpen} setBreadcrumbOpen={setBreadcrumbOpen}
        idx={idx} total={total}
        pageMode={pageMode} pageInfo={pageInfo}
        tocOpen={tocOpen} setTocOpen={setTocOpen}
        setReaderMenuOpen={setReaderMenuOpen}
        setSettingsOpen={setSettingsOpen}
        audio={audio} audioState={audioState}
        chromeHidden={chromeHidden}
        handlePrevClick={handlePrevClick} handleNextClick={handleNextClick}
        canCrossPrev={!!seriesNeighbors?.prev} canCrossNext={!!seriesNeighbors?.next}
        // Several chapters: the buttons step through them, so the number stays the chapter's.
        seriesPos={total > 1 ? null : seriesNeighbors?.position}
        posLabel={inFileSeries ? "Series" : "Contents"}
        onPosClick={inFileSeries ? () => setSeriesOpen(true) : total > 1 ? () => setTocOpen(v => !v) : undefined}
        sourceUrl={book.sourceUrl} recrawlStatus={recrawl.status}
        onRecrawl={() => recrawl.trigger(book.chapters)}
        onEditBook={onEditBook}
        onDeleteBook={deleteBook}
      />

      {/* Source status banners */}
      <SourceStatusBanner
        sourceStatus={book.sourceStatus}
        sourceStatusMsg={book.sourceStatusMsg}
        recrawlStatus={recrawl.status}
        recrawlMessage={recrawl.message}
        onRecrawl={() => recrawl.trigger(book.chapters)}
        onRecrawlConfirm={() => recrawl.trigger(book.chapters, true)}
      />

      {/* Audio mini-player bar */}
      <AudioBar audio={audio} audioState={audioState} rate={rate} author={book.author}
        title={total > 1 ? `${displayTitle(book)} · ${cleanAdultLabel(chapterTitle)}` : displayTitle(book)} />

      {/* Reader body */}
      <div className={`reader-body${isDesktop && tocOpen ? " reader-body--toc" : ""}`}>
        {/* Scroll container — no onScroll handler here; native listener handles everything */}
        <div className="col-scroll reader-pref-scroll" ref={pageRef} tabIndex={0}
          onClick={handleBodyClick}>
          <div className={isDesktop ? "col" : "col col--narrow"}>
            <ArticleHeader
              book={book} idx={idx} total={total}
              chapterAdult={chapterAdult}
              onAuthor={onAuthor}
            />
            <TranslatedNotice translation={book.translation} sourceUrl={book.sourceUrl} />
            <div className="read-body" ref={readBodyRef} onClick={handleBodyClickForMarks}>
              <BodyText
                body={chapterBody} blocks={chapterBlocks}
                marks={chapterHighlights}
                bookId={book.id} imageBase={book.imageBase}
                visualMode={visualMode} readerAlign={readerAlign} idx={idx}
                audio={audio} onSetLightboxSrc={setLightboxSrc}
                onImageLongPress={typeof addHighlight === "function" ? imageHl.onImageLongPress : undefined}
              />
            </div>
            {/* End-of-work "more from this author" -- only on the actual
                last chapter (not every chapter), matching how
                BookDetailScreen's own Other-Works section only shows once
                per book. Replaces the old menu-toggled sidebar entirely
                (2026-09-04, see reader-author-works.tsx's own comment). */}
            {isLastChapter && (
              <AuthorWorksSection works={authorWorks} libraryBooks={libraryBooks} onOpenBook={openBook} onAuthor={onAuthor}
                toggleStarred={toggleStarred} setRating={setRating} setComments={setComments} onDeleteBook={onDeleteBook} />
            )}
          </div>
        </div>

        {/* TOC panel */}
        {tocOpen && (
          isDesktop ? (
            <TocDesktopPanel book={book} total={total} idx={idx}
              readChapters={readChapters}
              setChapterIndex={(i: number) => { setChapterIndex(i); setTocOpen(false) }}
              onClose={() => setTocOpen(false)}
            />
          ) : (
            <TocSheet book={book} total={total} idx={idx}
              readChapters={readChapters} recentReads={recentReads}
              setChapterIndex={(i: number) => { setChapterIndex(i); setTocOpen(false) }}
              deleteChapter={deleteChapter}
              onClose={() => setTocOpen(false)}
            />
          )
        )}
      </div>

      {seriesOpen && inFileSeries && (
        <ThreadSeriesSheet members={members} currentId={book.id} unit="files" onClose={() => setSeriesOpen(false)}
          onOpen={id => onCrossSeries?.("next", { id, chapterCount: Number(members.find((m: any) => m.id === id)?.chapterCount) || 1 })} />
      )}

      <ImageHighlightBar hl={imageHl} />
      <ReaderOverlays
        selBar={selBar} selBarRef={selBarRef} commitHighlight={commitHighlight}
        hlTarget={hlTarget} hlBarRef={hlBarRef}
        editingNote={editingNote} setEditingNote={setEditingNote}
        startEditingNote={startEditingNote} cancelEditingNote={cancelEditingNote}
        saveEditingNote={saveEditingNote} deleteActiveHighlight={deleteActiveHighlight}
        openFullNoteSheet={openFullNoteSheet}
        noteSheet={noteSheet} setNoteSheet={setNoteSheet}
        updateHighlightNote={updateHighlightNote} bookId={book.id} idx={idx}
        settingsOpen={settingsOpen} setSettingsOpen={setSettingsOpen}
        fontScale={fontScale} setFontScale={setFontScale}
        pageMode={pageMode} setPageMode={setPageMode}
        readerPad={readerPad} setReaderPad={setReaderPad}
        readerParaGap={readerParaGap} setReaderParaGap={setReaderParaGap}
        readerLineHeight={readerLineHeight} setReaderLineHeight={setReaderLineHeight}
        readerLetterSpacing={readerLetterSpacing} setReaderLetterSpacing={setReaderLetterSpacing}
        readerAlign={readerAlign} setReaderAlign={setReaderAlign}
        theme={theme} setTheme={setTheme}
        readerFont={readerFont} setReaderFont={setReaderFont}
        audio={audio}
        resumePrompt={resumePrompt} setResumePrompt={setResumePrompt} setChapterIndex={setChapterIndex}
        lightboxSrc={lightboxSrc} setLightboxSrc={setLightboxSrc}
      />
    </div>
  )
}
