import { AuthorAvatar } from "../../../components/AuthorAvatar"
import { SourceBadge, hasSourceTrouble } from "../../../components/LibraryCommon"
import { SourceLogo, platformLabel } from "../../../icons"
import { formatViewCount } from "../../../utils"

interface Props {
  book: any
  sourceUrl: string
  sourceLabel: string
  dateStr: string
  views: number
  onAuthor?: (name: string, book?: any) => void
  /** Shown instead of book.author (threads: display name). */
  name?: string
  handle?: string
}

// Author avatar + name + source logo/label/date/views/status-badge row.
// Split out because it is 4 separately-conditional "· " meta fragments
// packed into one block, not because it shares state with the rest of
// ArticleHeader.
//
// Avatar/name are real buttons (not the plain <div>s they used to be) --
// this was the only place in the whole app an author's name showed up
// with no way to reach their author page (Library's .feed-card__author
// and BookDetailScreen's .author-link both already worked). 2026-09-04,
// user report.
export function ArticleHeaderMeta({ book, sourceUrl, sourceLabel, dateStr, views, onAuthor, name, handle }: Props) {
  const authorName = name || book.author || ("Unknown");
  const source = book.source || book.sourceType;
  return (
    <div className="reader-author-block">
      <button
        className="reader-author-avatar-btn"
        onClick={() => onAuthor?.(book.author, book)}
        aria-label={authorName}
      >
        <AuthorAvatar author={book} size={36} />
      </button>
      <div className="reader-author-info">
        <button className="reader-author-name" onClick={() => onAuthor?.(book.author, book)}>
          {authorName}
        </button>
        <div className="reader-author-meta">
          <SourceLogo source={source} name={sourceLabel} size={12} href={sourceUrl || undefined} />
          {handle && <span>@{handle}</span>}
          {/* a platform's own tag leaves room for the name inside it (a DC gallery); otherwise the name IS the tag */}
          {sourceLabel && platformLabel(source) && <><span className="reader-meta-sep">·</span><span>{sourceLabel}</span></>}
          {dateStr && <><span className="reader-meta-sep">·</span><span>{dateStr}</span></>}
          {views > 0 && (
            <><span className="reader-meta-sep">·</span>
            <span>Views {formatViewCount(views)}</span></>
          )}
          {hasSourceTrouble(book.sourceStatus) && (
            <><span className="reader-meta-sep">·</span>
            <SourceBadge
              sourceUrl={sourceUrl}
              sourceStatus={book.sourceStatus}
              sourceStatusMsg={book.sourceStatusMsg}
            /></>
          )}
        </div>
      </div>
    </div>
  )
}
