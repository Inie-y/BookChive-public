import { displayTitle } from "../../../utils"
import { ArticleHeaderEditForm } from "./ArticleHeaderEditForm"
import { ArticleHeaderMeta } from "./ArticleHeaderMeta"

interface Props {
  book: any
  idx: number
  total: number
  chapterAdult: boolean
  // Edit mode props
  editMode?: boolean
  draftTitle?: string
  draftSubtitle?: string
  draftTags?: string
  onDraftTitleChange?: (v: string) => void
  onDraftSubtitleChange?: (v: string) => void
  onDraftTagsChange?: (v: string) => void
  onAuthor?: (name: string, book?: any) => void
}

// These are crawler-produced tag VALUES (Korean-source posts carry them
// verbatim), not UI copy -- the app-wide English migration wrongly
// translated them, so STATUS_TAGS.has(t) stopped matching any real tag:
// the status badge vanished and 완결/연재중 leaked into the regular chip
// row. Keep the data literals; only how they're displayed is UI.
const STATUS_TAGS = new Set(["완결", "연재중", "휴재", "연재완결", "단편"])

export function ArticleHeader({
  book, idx, total, editMode, draftTitle, draftSubtitle, draftTags,
  onDraftTitleChange, onDraftSubtitleChange, onDraftTagsChange,
  onAuthor,
}: Props) {
  const allTags     = book.tags || []
  const statusTag   = allTags.find((t: string) => STATUS_TAGS.has(t))
  const seriesTitle = displayTitle(book)
  const seriesName  = book.series_name || ""
  const subSuffix   = book.subtitle || ""
  const displaySub  = seriesName && seriesName !== seriesTitle
    ? (subSuffix ? `${seriesName} ${subSuffix}` : seriesName)
    : subSuffix
  const sourceUrl = book.sourceUrl || ""
  const views     = book.stats?.views || book.stats?.view_count || 0
  const dateStr   = book.stats?.date  || book.stats?.published_at || ""
  const sourceLabel = book.galleryName || ""

  return (
    <>
      {!editMode && statusTag && (
        <div className="read-status-row"><span className="read-status-tag">{statusTag}</span></div>
      )}

      {editMode ? (
        <ArticleHeaderEditForm seriesTitle={seriesTitle}
          draftTitle={draftTitle} onDraftTitleChange={onDraftTitleChange}
          displaySub={displaySub} draftSubtitle={draftSubtitle} onDraftSubtitleChange={onDraftSubtitleChange}
          allTags={allTags} draftTags={draftTags} onDraftTagsChange={onDraftTagsChange}
        />
      ) : (
        <>
          <h2 className="read-title">
            {seriesTitle}
          </h2>
          {displaySub && <div className="read-subtitle">{displaySub}</div>}
        </>
      )}

      <ArticleHeaderMeta book={book} sourceUrl={sourceUrl} sourceLabel={sourceLabel} dateStr={dateStr} views={views} onAuthor={onAuthor} />
      <hr className="read-divider" />
      {total > 1 && (
        <div className="read-meta tnum">
          {`${String(idx + 1).padStart(2, "0")} / ${String(total).padStart(2, "0")}`}
          {book.chapterChars?.[idx] > 0 && (
            <span className="reader-char-count"> · {book.chapterChars[idx].toLocaleString()} chars</span>
          )}
        </div>
      )}
    </>
  )
}
