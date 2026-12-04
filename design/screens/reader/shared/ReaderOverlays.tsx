import { ConfirmSheet } from "../../../components/ConfirmSheet"
import { ReadingSettingsSheet } from "../../../reader-settings"
import { ImgLightbox } from "../../../reader-media"
import { SelectionToolbar, HighlightNotePopup } from "./useSelectionHighlight"
import { HighlightNoteHover } from "./HighlightNoteHover"
import { NoteSheet } from "./NoteSheet"
import { AudioResumeSheet } from "./AudioResumeSheet"

interface Props {
  // selection toolbar
  selBar: any
  selBarRef: any
  commitHighlight: (withNote?: boolean) => void

  // existing-highlight popup
  hlTarget: any
  hlBarRef: any
  editingNote: any
  setEditingNote: (v: any) => void
  startEditingNote: () => void
  cancelEditingNote: () => void
  saveEditingNote: () => void
  deleteActiveHighlight: () => void
  openFullNoteSheet: () => void

  // note sheet
  noteSheet: any
  setNoteSheet: (v: any) => void
  updateHighlightNote: (bookId: string, idx: number, id: string, note: string) => void
  bookId: string
  idx: number

  // reading settings sheet
  settingsOpen: boolean
  setSettingsOpen: (v: boolean) => void
  fontScale: number
  setFontScale: (v: number) => void
  pageMode: string
  setPageMode: (v: string) => void
  readerPad: number
  setReaderPad: (v: number) => void
  readerParaGap: number
  setReaderParaGap: (v: number) => void
  readerLineHeight: number
  setReaderLineHeight: (v: number) => void
  readerLetterSpacing: number
  setReaderLetterSpacing: (v: number) => void
  readerAlign: string
  setReaderAlign: (v: string) => void
  theme: string
  setTheme: (v: string) => void
  readerFont: string
  setReaderFont: (v: string) => void
  audio: any

  // lightbox
  lightboxSrc: string | null
  setLightboxSrc: (v: string | null) => void


  // resume banner -- article-only (a thread is always one chapter, so
  // there's never a "resume where you left off" chapter to jump back to).
  resumePrompt?: any
  setResumePrompt?: (v: any) => void
  setChapterIndex?: (i: number) => void

  // tweet-delete confirm -- thread-only (articles delete chapters through
  // the TOC sheet instead, a different flow with its own confirm).
  tweetDeleteIdx?: number | null
  setTweetDeleteIdx?: (v: number | null) => void
  hasAnnotationsAfterTweet?: (idx: number) => boolean
  deletingTweet?: boolean
  setDeletingTweet?: (v: boolean) => void
  deleteTweet?: (tweetIdx: number) => Promise<unknown>
}

// Everything that floats above the main reading surface -- selection
// toolbar, highlight popup, note editor, settings sheet, image lightbox,
// text-fix sheet, plus each reader's own one-off overlay (article's resume
// banner, thread's tweet-delete confirm). Shared by ArticleReader and
// ThreadReader (was two near-identical files, ReaderOverlays.tsx/
// ThreadOverlays.tsx, merged 2026-09-17 -- everything below except the
// resume-banner and tweet-delete blocks was byte-identical between them).
export function ReaderOverlays({
  selBar, selBarRef, commitHighlight,
  hlTarget, hlBarRef, editingNote, setEditingNote, startEditingNote, cancelEditingNote,
  saveEditingNote, deleteActiveHighlight, openFullNoteSheet,
  noteSheet, setNoteSheet, updateHighlightNote, bookId, idx,
  settingsOpen, setSettingsOpen,
  fontScale, setFontScale, pageMode, setPageMode,
  readerPad, setReaderPad, readerParaGap, setReaderParaGap,
  readerLineHeight, setReaderLineHeight, readerLetterSpacing, setReaderLetterSpacing,
  readerAlign, setReaderAlign, theme, setTheme, readerFont, setReaderFont,
  audio,
  lightboxSrc, setLightboxSrc,
  resumePrompt, setResumePrompt, setChapterIndex,
  tweetDeleteIdx, setTweetDeleteIdx, hasAnnotationsAfterTweet, deletingTweet, setDeletingTweet, deleteTweet,
}: Props) {
  return (
    <>
      {/* Selection toolbar */}
      {selBar && (
        <SelectionToolbar
          selBarRef={selBarRef}
          onHighlight={() => commitHighlight()}
          onNote={() => commitHighlight(true)}
          placement={selBar.placement}
        />
      )}

      {/* Pointing at a highlight that has a memo shows the memo (mouse only; touch gets a dot, see reader.css) */}
      <HighlightNoteHover />

      {/* Existing-highlight popup — click a saved <mark> to preview/edit its note or delete it */}
      {hlTarget && (
        <HighlightNotePopup
          hlBarRef={hlBarRef}
          highlight={hlTarget.highlight}
          editingNote={editingNote}
          onChangeEdit={setEditingNote}
          onStartEdit={startEditingNote}
          onCancelEdit={cancelEditingNote}
          onSaveEdit={saveEditingNote}
          onDelete={deleteActiveHighlight}
          onOpenFull={openFullNoteSheet}
        />
      )}

      {noteSheet && (
        <NoteSheet
          quote={noteSheet.highlight.selected_text}
          draft={noteSheet.highlight.note || ""}
          onClose={() => setNoteSheet(null)}
          onSave={(note: string) => {
            updateHighlightNote(bookId, idx, noteSheet.highlight.id, note)
            setNoteSheet(null)
          }}
        />
      )}

      {settingsOpen && (
        <ReadingSettingsSheet
          onClose={() => setSettingsOpen(false)}
          fontScale={fontScale} setFontScale={setFontScale}
          pageMode={pageMode} setPageMode={setPageMode}
          readerPad={readerPad} setReaderPad={setReaderPad}
          readerParaGap={readerParaGap} setReaderParaGap={setReaderParaGap}
          readerLineHeight={readerLineHeight} setReaderLineHeight={setReaderLineHeight}
          readerLetterSpacing={readerLetterSpacing} setReaderLetterSpacing={setReaderLetterSpacing}
          readerAlign={readerAlign} setReaderAlign={setReaderAlign}
          theme={theme} setTheme={setTheme}
          readerFont={readerFont} setReaderFont={setReaderFont}
        />
      )}

      {resumePrompt && (
        <div className="resume-banner">
          <span className="resume-banner__msg">
            {`Continue where you left off ${resumePrompt.daysAgo} day${resumePrompt.daysAgo === 1 ? "" : "s"} ago? (${resumePrompt.chapter + 1})`}
          </span>
          <button className="resume-banner__btn resume-banner__btn--yes" onClick={() => { setChapterIndex?.(resumePrompt.chapter); setResumePrompt?.(null) }}>{"Resume"}</button>
          <button className="resume-banner__btn" onClick={() => setResumePrompt?.(null)}>{"Restart"}</button>
        </div>
      )}

      {audio?.resumeAsk && <AudioResumeSheet ask={audio.resumeAsk} chapter={idx} onChoose={audio.startFrom} />}

      {lightboxSrc && <ImgLightbox src={lightboxSrc} onClose={() => setLightboxSrc(null)} />}

      {tweetDeleteIdx != null && (
        <ConfirmSheet
          open
          title={"Delete tweet"}
          message={"Delete this tweet?"}
          detail={
            // [Cleaning] tweetIdx is a positional index, not a stable tweet_id --
            // deleting a tweet shifts every later tweet's index down by one, so
            // any highlight/note already keyed to a later tweetIdx would
            // silently attach to the wrong tweet after this delete. Root fix
            // (tweet_id-keyed annotations) is out of scope here -- this warning
            // is the smaller mitigation the DEVLOG TODO called out instead.
            hasAnnotationsAfterTweet?.(tweetDeleteIdx)
              ? ("This cannot be undone. Highlights or notes on later tweets may shift and appear on the wrong tweet after this delete.")
              : ("This cannot be undone.")
          }
          confirmLabel={"Delete"}
          cancelLabel={"Cancel"}
          busy={deletingTweet}
          onCancel={() => setTweetDeleteIdx?.(null)}
          onConfirm={() => {
            setDeletingTweet?.(true)
            // deleteTweet() (design/hooks/useLibrary.ts) already refetches the
            // book on success -- no second refetchBook() call needed here.
            // app.tsx binds the book id, as for deleteChapter: pass the index only.
            deleteTweet?.(tweetDeleteIdx)
              .finally(() => { setDeletingTweet?.(false); setTweetDeleteIdx?.(null) })
          }}
        />
      )}
    </>
  )
}
