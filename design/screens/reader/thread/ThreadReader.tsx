import React from "react"
import { useRecrawl } from "../../../hooks/useRecrawl"
import { ArticleHeaderMeta } from "../article/ArticleHeaderMeta"
import { TweetCard } from "../../../reader-thread"
import { computeHighlightBlockIndices, blockIndexOf, allBlockIndices } from "../../../reader-utils"
import { AuthorWorksSection } from "../../../reader-author-works"
import { cleanAdultLabel } from "../../../components/LibraryCommon"
import { setCssVars } from "../../../dom-vars"
import { useAuthorWorks } from "../shared/useAuthorWorks"
import { useReaderAudio } from "../../../hooks/useReaderAudio"
import { useReadingPosition } from "../shared/useReadingPosition"
import { useMarkChapterRead } from "../../../hooks/useMarkChapterRead"
import { AudioBar } from "../shared/AudioBar"
import { noticePictures } from "../shared/noticePictures"
import { useSelectionHighlight, useHighlightNotePopup, selectionBarSpot, useSelectionEvents } from "../shared/useSelectionHighlight"
import { ReaderOverlays } from "../shared/ReaderOverlays"
import { ReaderChrome } from "../shared/ReaderChrome"
import { useFocusHighlight } from "../shared/useFocusHighlight"
import { useImageHighlight, ImageHighlightBar } from "../shared/useImageHighlight"
import { seriesMembersFor } from "../shared/seriesChapterResolver"
import { ThreadSeriesSheet } from "./ThreadSeriesSheet"
import { ThreadSeriesRail } from "./ThreadSeriesRail"
import { useScrollHide } from "../shared/useScrollHide"
import { useMediaQuery } from "../../../hooks/useIsDesktop"

const THREAD_RECRAWL_TIMEOUT_MS = 180_000     // a long thread is read in a browser, post page by post page
const _THREAD_IMG_VIEW_KEY = "bookchive:thread-img-view"
const _SERIES_RAIL_KEY = "bookchive:thread-series-rail"   // "off" once closed with Contents

export function ThreadReader({
  book,
  onNav, breadcrumbOpen, setBreadcrumbOpen,
  markRead, readChapters,
  focus, onFocusDone, annotationsOf,
  fontScale, setFontScale,
  pageMode, setPageMode,
  theme, setTheme,
  readerFont, setReaderFont,
  highlights, addHighlight, deleteHighlight, updateHighlightNote,
  readerPad = 32, setReaderPad,
  readerParaGap = 0.5, setReaderParaGap,
  readerLineHeight = 1.95, setReaderLineHeight,
  readerLetterSpacing = -0.003, setReaderLetterSpacing,
  readerAlign = "left", setReaderAlign,
  deleteBook,
  deleteTweet,
  openBook,
  onAuthor,
  onEditBook,
  onCrossSeries,
  libraryBooks, toggleStarred, setRating, setComments, onDeleteBook,
  isDesktop = false,
  refetchBook,
  setToast,
}: any) {
  // ── Each book is exactly ONE thread now (one merged, deduped reading
  // unit -- see mobile_reader.list_thread_groups()/parse_single_thread()).
  // There is no more "chapter N of this book is a different thread by the
  // same author" to switch between -- that's now a different book entirely,
  // reached via the author's page. tweetCount (not chapterCount, which is
  // always 1) is the real per-thread tweet count for display.
  const tweetTotal = book.tweetCount || book.chapterCount || 0
  const recrawl = useRecrawl(book.id, refetchBook, THREAD_RECRAWL_TIMEOUT_MS)
  const prevRecrawlStatus = React.useRef(recrawl.status)
  React.useEffect(() => {
    if (prevRecrawlStatus.current === recrawl.status) return
    prevRecrawlStatus.current = recrawl.status
    if (recrawl.status === "done") setToast(recrawl.message || "Recrawl complete")
    else if (recrawl.status === "error") setToast(recrawl.message || "Recrawl failed")
    else if (recrawl.status === "timeout") setToast(recrawl.message || "Timed out waiting for recrawl")
  }, [recrawl.status, recrawl.message, setToast])

  // a translated thread opens in the translation; the text as written is one tap away
  const [asWritten, setAsWritten] = React.useState(false)
  React.useEffect(() => setAsWritten(false), [book.id])
  const translated = Boolean(book.chapters?.[0]?.original)

  const threadBody = React.useMemo(() => {
    const ch = book.chapters?.[0]
    const body = (asWritten && ch?.original) || ch?.body || ''
    return { title: ch?.title || '', body, date: ch?.date || '', tweetId: ch?.tweet_id || '1' }
  }, [book.id, book.chapters, asWritten])

  // ── activeIdx is always 0 -- kept only because highlight keys
  // and useMarkChapterRead are chapter-indexed the same way ArticleReader's
  // are (`${book.id}::0`), not because there's anything else to switch to.
  // No resume-prompt here (unlike ArticleReader): with one chapter per book,
  // recentReads for a thread book never has chapter > 0 to resume to.
  const activeIdx = 0
  // All of a thread's highlights live under this single key (per the comment
  // above) -- individual tweets are disambiguated by each highlight's own
  // `.chapter` field (set to tweetIdx at creation), not by separate storage
  // keys. TweetCardRow filters this same flat array per-row.
  const threadHighlights = highlights[`${book.id}::${activeIdx}`] || []

  // ── TTS — useReaderAudio() parses `chapterBody` itself (parseBodyBlocks)
  // to build both the spoken text and the currentAudioPara index, the exact
  // same parse TweetCard below runs on this same `threadBody.body` to render
  // the screen. That parser already drops [tweet_date:]/[tweet_id:] marker
  // lines and turns divider lines into non-text `hr` blocks on its own, so
  // passing the raw body straight through (no separate pre-stripped
  // "audioBody" variant) keeps currentAudioPara's block index aligned with
  // what TweetCard actually renders at that index -- a hand-stripped variant
  // here used to make this parser see a different block sequence than
  // TweetCard's (no `hr` where a divider used to be, etc.), see
  // devlogs/TODO.md [Thread Reader P2].
  // set further down, where the series members are known
  const nextInSeries = React.useRef<(() => void) | null>(null)
  const audio = useReaderAudio({
    chapterBody: threadBody.body, bookId: book.id, idx: 0, total: 1, title: book.title, author: book.author,
    ...noticePictures(book),
    onNextBook: () => {
      const next = nextInSeries.current
      if (next) next()
      return !!next
    },
    onAdvanceChapter: () => {},
  })
  const { audioState, rate } = audio

  // ── Scroll position (0..1) -- mirrors useReaderNavigation's scrollPct for
  // ArticleReader and feeds read tracking below (window-scroll based:
  // .col-scroll only clips overflow, the document/window is the actual
  // scroll container). There is no visible progress bar any more.
  const [scrollPct, setScrollPct] = React.useState(0)
  React.useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'instant' })
    setScrollPct(0)
  }, [activeIdx])

  React.useEffect(() => {
    function onScroll() {
      const top = window.scrollY
      const scrollable = document.documentElement.scrollHeight - window.innerHeight
      setScrollPct(scrollable > 0 ? Math.min(1, top / scrollable) : 0)
    }
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  // ── Read tracking — auto-mark on scroll-to-end ([Reader P1]) ────────────────
  useMarkChapterRead(`${book.id}::${activeIdx}`, scrollPct, markRead)

  // ── Author works — shared hook (same one ArticleReader uses) ────────────────
  const { authorWorks } = useAuthorWorks(book)

  // ── Series — each thread of a series is its own book; the footer's Prev / Next and "Contents" move between them ──
  const members = React.useMemo(() => seriesMembersFor(libraryBooks, book), [libraryBooks, book.id])
  const at = members.findIndex(m => m.id === book.id)
  const inSeries = at >= 0 && members.length > 1
  // A wide window keeps the series beside the thread (Contents shows / hides it, remembered); otherwise Contents opens a sheet.
  const wide = useMediaQuery("(min-width: 1024px)")
  const [sheetOpen, setSheetOpen] = React.useState(false)
  const [railOn, setRailOn] = React.useState(() => localStorage.getItem(_SERIES_RAIL_KEY) !== "off")
  React.useEffect(() => { localStorage.setItem(_SERIES_RAIL_KEY, railOn ? "on" : "off") }, [railOn])
  const showRail = inSeries && wide && railOn
  const chromeHidden = useScrollHide()
  // chapterCount 1: a thread is one chapter, so either direction opens it from the top
  const openMember = (id: string, dir: "next" | "prev" = "next") => onCrossSeries?.(dir, { id, chapterCount: 1 })
  nextInSeries.current = inSeries && at < members.length - 1 ? () => openMember(members[at + 1].id) : null

  // ── UI state ────────────────────────────────────────────────────────────────
  const [settingsOpen,   setSettingsOpen]   = React.useState(false)
  const [lightboxSrc, setLightboxSrc] = React.useState<string | null>(null)
  const [imgView, setImgView] = React.useState<"grid" | "column">(
    // whole pictures by default: threads are often screenshots of text or comics, which the square grid crops
    () => (localStorage.getItem(_THREAD_IMG_VIEW_KEY) as "grid" | "column") || "column"
  )
  function toggleImgView() {
    setImgView(v => {
      const next = v === "grid" ? "column" : "grid"
      localStorage.setItem(_THREAD_IMG_VIEW_KEY, next)
      return next
    })
  }
  const pageRef    = React.useRef<HTMLDivElement>(null)
  const readBodyRef  = React.useRef<HTMLDivElement>(null)
  useReadingPosition({
    bookId: book.id, chapter: 0, bodyRef: readBodyRef, ready: !!threadBody.body, suppress: !!focus, setToast,
  })
  const [tweetDeleteIdx, setTweetDeleteIdx] = React.useState<number | null>(null)
  const [deletingTweet, setDeletingTweet] = React.useState(false)

  // ── Jump to the matched tweet when opened from a body-search result
  // ([UX] "Thread body-search results always open at chapterIndex=0") --
  // design/screens/panels/index.tsx tags the book object with
  // `_searchMatchText` (the FTS result's own plain-text preview snippet)
  // before calling openReader, since a thread's chapterIndex can't express
  // which tweet matched. Find the first tweet whose rendered text contains
  // it and scroll there -- once per opened book, guarded so this doesn't
  // re-fire on every unrelated re-render.
  const searchJumpDoneRef = React.useRef<string | null>(null)
  React.useEffect(() => {
    const matchText = (book as any)._searchMatchText as string | undefined
    const needle = matchText ? matchText.replace(/\s+/g, ' ').trim() : ''
    if (!needle || !pageRef.current) return
    const doneKey = `${book.id}::${needle}`
    if (searchJumpDoneRef.current === doneKey) return
    searchJumpDoneRef.current = doneKey
    const cards = pageRef.current.querySelectorAll<HTMLElement>('[data-tweet-idx]')
    for (const card of cards) {
      const text = (card.textContent || '').replace(/\s+/g, ' ')
      if (text.includes(needle)) {
        card.scrollIntoView({ block: 'center', behavior: 'smooth' })
        card.classList.add('reader-search-jump-flash')
        setTimeout(() => card.classList.remove('reader-search-jump-flash'), 2000)
        break
      }
    }
  }, [book])

  // Opened from Notes > Open in reader: scroll to that highlight. A thread is one scroll column, never paged.
  useFocusHighlight({
    focus, onDone: onFocusDone ?? (() => {}),
    bodyRef: readBodyRef, scrollRef: pageRef, pageMode: "scroll", ready: !!threadBody.body,
  })

  // ── Click an existing highlight → note preview/edit + delete popup
  // ([Highlight Click P2] -- ports ArticleReader.tsx's [Highlight Click P1]
  // to the thread reader. Extended 2026-08-03 with instant note preview +
  // inline edit -- see useSelectionHighlight.tsx::useHighlightNotePopup) ────
  const {
    hlBarRef, hlTarget, openHighlightPopup, dismissHighlightPopup,
    editingNote, setEditingNote, startEditingNote, cancelEditingNote, saveEditingNote,
    deleteActiveHighlight,
    noteSheet, setNoteSheet, openFullNoteSheet,
  } = useHighlightNotePopup({
    storageIndex: activeIdx,
    bookId: book.id,
    deleteHighlight, updateHighlightNote,
  })

  const imageHl = useImageHighlight({
    bookId: book.id, bookTitle: book.title, bookAuthor: book.author, storageIndex: activeIdx,
    highlights: threadHighlights, addHighlight, openHighlightPopup,
  })

  function handleBodyClickForMarks(e: React.MouseEvent) {
    const t = e.target as HTMLElement
    const markEl = t?.closest?.('mark.reader-mark') as HTMLElement | null
    if (markEl) {
      e.stopPropagation()
      const id = markEl.getAttribute('data-id')
      const h = threadHighlights.find((x: any) => x.id === id)
      if (!h) return
      openHighlightPopup(h, markEl.getBoundingClientRect())
      return
    }
    if (hlTarget) dismissHighlightPopup()
  }

  // See DEVLOG [UX] tweetIdx-is-positional-not-stable TODO: deleting tweetIdx N
  // shifts every tweetIdx > N down by one, so a highlight/note already keyed
  // (via its .chapter field within threadHighlights) to one of those later
  // indices would silently misattach. Used only to decide whether to show an
  // extra warning in the delete-confirm sheet below.
  function hasAnnotationsAfterTweet(deleteIdx: number): boolean {
    return threadHighlights.some((h: any) => (h.chapter ?? 0) > deleteIdx)
  }

  // ── CSS vars ────────────────────────────────────────────────────────────────
  React.useEffect(() => {
    // Base 16 desktop / 15 mobile (was a flat 17), matching
    // useReaderNavigation.ts's own reader -- user request 2026-09-04,
    // Postype's own reader spec then nudged smaller on mobile specifically
    // in the same session. `isDesktop` here is the existing prop this
    // component already receives (app.tsx's own useIsDesktop()), not a
    // new computation.
    const baseFontSize = isDesktop ? 16 : 15
    setCssVars(pageRef.current, {
      "--reader-font-size": `${baseFontSize * fontScale}px`,
      "--reader-pad":       `${readerPad}px`,
    })
  }, [isDesktop, fontScale, readerPad])

  // ── Selection → highlight bar (tweet-aware) — see useSelectionHighlight.tsx
  // for what's shared with ArticleReader.tsx. storageIndex is activeIdx (not
  // the real tweetIdx computed in handleSelection below): every read path
  // for thread highlights only ever looks up the single
  // `${book.id}::${activeIdx}` key, so storing under tweetIdx would make a
  // highlight saved on any tweet but the first silently unreadable. Escape
  // here intentionally does NOT also clear hlTarget (unlike ArticleReader) --
  // matches this reader's pre-existing behavior, not carried over as a bonus
  // fix.
  const {
    selBarRef, selBar, setSelBar,
    commitHighlight, dismissIfIdle,
  } = useSelectionHighlight({
    storageIndex: activeIdx,
    bookId: book.id, bookTitle: book.title, bookAuthor: book.author,
    addHighlight,
    onSaved: (h, rect) => openHighlightPopup(h, rect, true),
  })

  // ── Selection → highlight bar (tweet-aware) ─────────────────────────────────
  function handleSelection() {
    const sel = window.getSelection()
    if (!sel || sel.isCollapsed) { dismissIfIdle(); return }
    const text = sel.toString().trim()
    if (!text || text.length < 2) { dismissIfIdle(); return }
    const anchor = sel.anchorNode
    if (!anchor) return
    const node = (anchor.nodeType === 1 ? anchor : anchor.parentElement) as Element | null
    const card = node?.closest?.('[data-tweet-idx]') as HTMLElement | null
    if (!card) { dismissIfIdle(); return }
    const tweetIdx = Number(card.dataset.tweetIdx ?? 0)
    // [UX] tweetIdx-is-positional-not-stable migration step ④: `.chapter`
    // (tweetIdx) is kept as-is -- hasAnnotationsAfterTweet still needs a
    // positional order to compare against a delete target, which a stable id
    // alone can't give it. `.tweetId` is the new, stable field TweetCardRow's
    // matching filter now prefers when present (see reader-thread.tsx).
    const tweetId = card.dataset.tweetId || ''
    const range = sel.getRangeAt(0)
    const rect = range.getBoundingClientRect()
    // [Highlight Position P3] -- same reasoning as ArticleReader.tsx's
    // handleSelection(): record which block(s) within this tweet the
    // selection actually spans, so a duplicate line elsewhere in the same
    // tweet never lights up just because its text happens to match.
    const blockIndices = computeHighlightBlockIndices(
      text,
      blockIndexOf(range.startContainer),
      blockIndexOf(range.endContainer),
      allBlockIndices(card),
    )
    setSelBar({
      ...selectionBarSpot(rect),
      highlight: {
        id: `hl_${Date.now()}`, chapter_id: `${book.id}::${tweetIdx}`,
        chapter: tweetIdx, tweetId, selected_text: text, text, color: "yellow", note: "",
        ...(blockIndices ? { blockIndices } : {}),
      },
    })
  }

  useSelectionEvents(handleSelection, typeof addHighlight === "function")

  function handleBodyClick(e: React.MouseEvent) {
    if (selBar) {
      const t = e.target as HTMLElement
      if (t?.closest?.("button, a, .sel-panel, .sheet, .reader-bar")) return
    }
  }

  return (
    <div className={`screen reader-screen reader-mode-scroll${showRail ? " reader-screen--rail" : ""}`}>

      <ReaderChrome
        book={book} setRating={setRating} setComments={setComments}
        bookTitle={cleanAdultLabel(book.title)} annotationCount={annotationsOf?.([book.id]) ?? 0}
        onNav={onNav} breadcrumbOpen={breadcrumbOpen} setBreadcrumbOpen={setBreadcrumbOpen}
        imgView={imgView} toggleImgView={toggleImgView}
        audio={audio} setSettingsOpen={setSettingsOpen}
        onEditBook={onEditBook}
        onDeleteBook={deleteBook}
        sourceUrl={book.sourceUrl} recrawlStatus={recrawl.status}
        onRecrawl={() => recrawl.trigger(book.chapters)}
        chromeHidden={chromeHidden}
        {...(inSeries ? {
          // no Contents button on top: the footer's "3/12" opens the series (a wide window shows / hides the rail)
          posLabel: "Series", onPosClick: () => { if (wide) setRailOn(on => !on); else setSheetOpen(true) },
          idx: at, total: members.length, seriesPos: { at, total: members.length }, pageMode: "scroll", audioState,
          handlePrevClick: () => { if (at > 0) openMember(members[at - 1].id, "prev") },
          handleNextClick: () => { if (at < members.length - 1) openMember(members[at + 1].id) },
        } : {})}
      />

      {showRail && (
        <ThreadSeriesRail members={members} currentId={book.id} readChapters={readChapters} onOpen={openMember} />
      )}
      {inSeries && !wide && sheetOpen && (
        <ThreadSeriesSheet members={members} currentId={book.id} onOpen={openMember} onClose={() => setSheetOpen(false)} />
      )}

      {/* Audio mini-player bar */}
      <AudioBar audio={audio} audioState={audioState} rate={rate} title={cleanAdultLabel(book.title)}
        author={book.displayName || book.author} />

      {/* Reader body */}
      <div className="reader-body">
        <div className="col-scroll reader-pref-scroll" ref={pageRef} tabIndex={-1}
          onMouseUp={handleSelection} onTouchEnd={handleSelection} onClick={handleBodyClick}>
          <div className="col col--narrow">

            <h2 className="read-title read-title--thread">{cleanAdultLabel(book.title)}</h2>
            <ArticleHeaderMeta
              book={book}
              name={book.displayName || book.author}
              handle={book.authorHandle || book.author_handle}
              sourceUrl={book.sourceUrl || ""} sourceLabel="" dateStr={threadBody.date} views={0}
              onAuthor={onAuthor}
            />
            {book.author_bio && (
              <p className="p p--soft reader-author-bio">{book.author_bio}</p>
            )}
            <hr className="read-divider" />
            <div className="read-meta tnum">{`${tweetTotal} tweets`}</div>

            {translated && (
              <p className="tr-note" role="note">
                <span>{asWritten ? "Original text" : "Auto-translated by X"}</span>
                <button type="button" className="tr-note__toggle" onClick={() => setAsWritten(v => !v)}>
                  {asWritten ? "Show translation" : "Show original"}
                </button>
              </p>
            )}

            <div className="read-body" ref={readBodyRef}>
              {!threadBody.body ? (
                <div className="p p--faint thread-loading">(empty thread)</div>
              ) : (
                <div className={`thread-feed${imgView === "column" ? " thread-view-column" : ""}`} onClick={handleBodyClickForMarks}>
                  <TweetCard
                    body={threadBody.body}
                    bookId={book.id}
                    imageBase={book.imageBase || ''}
                    date={threadBody.date}
                    tweetId={threadBody.tweetId}
                    highlights={threadHighlights}
                    onImageLongPress={typeof addHighlight === "function" ? imageHl.onImageLongPress : undefined}
                    onSetLightboxSrc={setLightboxSrc}
                    onDeleteTweet={deleteTweet ? (tweetIdx: number) => setTweetDeleteIdx(tweetIdx) : null}
                    audio={audio}
                  />
                </div>
              )}
            </div>

            {/* End-of-thread "more from this author" -- always renders here
                now (a thread has no chapter pagination, so there's no
                "last chapter" gate the way ArticleReader.tsx needs).
                Replaces the old menu-toggled sidebar (2026-09-04, see
                reader-author-works.tsx's own comment). */}
            <AuthorWorksSection works={authorWorks} libraryBooks={libraryBooks} onOpenBook={openBook} onAuthor={onAuthor}
              toggleStarred={toggleStarred} setRating={setRating} setComments={setComments} onDeleteBook={onDeleteBook} />
          </div>
        </div>
      </div>

      <ImageHighlightBar hl={imageHl} />
      <ReaderOverlays
        selBar={selBar} selBarRef={selBarRef} commitHighlight={commitHighlight}
        hlTarget={hlTarget} hlBarRef={hlBarRef}
        editingNote={editingNote} setEditingNote={setEditingNote}
        startEditingNote={startEditingNote} cancelEditingNote={cancelEditingNote}
        saveEditingNote={saveEditingNote} deleteActiveHighlight={deleteActiveHighlight}
        openFullNoteSheet={openFullNoteSheet}
        noteSheet={noteSheet} setNoteSheet={setNoteSheet}
        updateHighlightNote={updateHighlightNote} bookId={book.id} idx={activeIdx}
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
        lightboxSrc={lightboxSrc} setLightboxSrc={setLightboxSrc}
        
        tweetDeleteIdx={tweetDeleteIdx} setTweetDeleteIdx={setTweetDeleteIdx}
        hasAnnotationsAfterTweet={hasAnnotationsAfterTweet}
        deletingTweet={deletingTweet} setDeletingTweet={setDeletingTweet} deleteTweet={deleteTweet}
      />
    </div>
  )
}
