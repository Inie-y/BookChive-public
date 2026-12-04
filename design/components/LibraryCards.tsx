import { IconCheck, IconBookmarkFill } from "../icons"
import React from "react"
import { AuthorAvatar } from "./AuthorAvatar"
import { displayTitle, formatPostDateCompact, formatViewCount, displayedViewCount } from "../utils"
import { FeedImageStrip } from "./FeedImageStrip"
import { fetchJson } from "../api"
import { SeriesMembersContext, seriesEpisodesFromList } from "./seriesMembers"
import { ThreadSeriesDigest, ThreadPreview } from "./ThreadSeriesDigest"
import { useHoldForMenu } from "../hooks/useHoldForMenu"
import { useIsDesktop } from "../hooks/useIsDesktop"
import { Popover } from "./Popover"
import { BottomSheet } from "./BottomSheet"
import { FeedCardMoreMenu } from "./FeedCardMoreMenu"
import { LoadingPrimitive } from "./LoadingPrimitive"
import { FeedCardRatingMemo } from "./FeedCardMemo"
import { useUnsaved } from "../data/offline"

// displayedViewCount (series-aggregate-aware view count) moved to
// design/utils.ts 2026-09-06 -- the library "인기순" sort comparator needs
// it too, and importing a helper from a card component into the screen's
// sort logic was backwards. Imported from ../utils above.

// Presentational episode list for a Series card's "외 N편" panel (2026-08-27
// ask). Pure -- fetch state lives in SeriesEpisodesBadge (which stays mounted
// while the card does, so re-opening the popover/sheet never refetches). Each
// row navigates via onOpenBook(file_id): a real book detail page, not the
// reader. (The "Details" button was removed 2026-10-13, user ask.)
function FeedCardEpisodePanel({ episodes, loading, error, onOpenEpisode }: any) {
  const busy = loading || (episodes == null && !error);
  return (
    <div className="feed-card__episode-panel" onClick={e => e.stopPropagation()}>
      {busy && <LoadingPrimitive inline />}
      {!busy && error && <p className="p p--faint feed-card__episode-status">Could not load</p>}
      {!busy && !error && episodes && (
        <ul className="feed-card__episode-list">
          {episodes.map((ep: any) => (
            <li key={ep.file_id}>
              <button
                type="button"
                className="feed-card__episode-row"
                onClick={() => onOpenEpisode?.(ep.file_id)}
              >
                <span className="feed-card__episode-title">{ep.excerpt || ep.title}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// The "외 N편" badge is the trigger for a series card's episode list --
// anchored <Popover> on desktop, <BottomSheet> on a phone (both non-inline,
// so the card row never reflows). Replaces the old ▼ toggle + inline panel.
// Fetches GET /api/series/detail?id=<seriesId> lazily, once, on first open;
// the result is held here for the life of the card so re-opening is instant
// (2026-09-09 bug: "불러오는데 시간이 너무 많이 걸림"). onOpenBook(fileId)
// opens a book's detail page -- used both by each episode row and by
// "Details" (which passes the representative book.id).
function SeriesEpisodesBadge({ book, count, onOpenBook, triggerClassName }: {
  book: any; count: number; onOpenBook: (fileId: string) => void; triggerClassName?: string;
}) {
  const isDesktop = useIsDesktop();
  const [sheetOpen, setSheetOpen] = React.useState(false);
  const [episodes, setEpisodes] = React.useState<any[] | null>(null);
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState(false);
  const label = `${displayTitle(book)} chapters`;
  const btnClass = triggerClassName || "feed-card__series-badge feed-card__series-badge--btn";

  // Members come from the loaded library list first, so the popup works with the
  // PC off (the Worker answers 503 for /api/series/detail). The API is only a
  // fallback for a list that does not hold the whole series.
  const listBooks = React.useContext(SeriesMembersContext);
  const fromList = React.useMemo(() => seriesEpisodesFromList(listBooks, book.seriesId), [listBooks, book.seriesId]);
  const listEpisodes = fromList.length > 1 ? fromList : null;

  const loadOnce = React.useCallback(() => {
    if (listEpisodes || episodes !== null || loading) return;
    setLoading(true);
    setError(false);
    fetchJson(`/api/series/detail?id=${encodeURIComponent(book.seriesId)}`)
      .then((d: any) => setEpisodes(Array.isArray(d?.books) ? d.books : []))
      .catch(() => setError(true))
      .finally(() => setLoading(false));
  }, [book.seriesId, episodes, loading, listEpisodes]);

  const renderPanel = (dismiss: () => void) => (
    <FeedCardEpisodePanel
      episodes={listEpisodes ?? episodes}
      loading={!listEpisodes && loading}
      error={!listEpisodes && error}
      onOpenEpisode={(fid: string) => { dismiss(); onOpenBook?.(fid); }}
    />
  );

  if (isDesktop) {
    return (
      <Popover
        label={label}
        align="start"
        renderTrigger={(p) => (
          <button
            type="button"
            className={btnClass}
            {...p}
            onClick={(e) => { p.onClick(e); loadOnce(); }}
          >
            +{count} more
          </button>
        )}
      >
        {(close) => renderPanel(close)}
      </Popover>
    );
  }

  return (
    <>
      <button
        type="button"
        className={btnClass}
        aria-haspopup="dialog"
        aria-expanded={sheetOpen}
        onClick={(e) => { e.stopPropagation(); loadOnce(); setSheetOpen(true); }}
      >
        +{count} more
      </button>
      {sheetOpen && (
        <BottomSheet label={label} onClose={() => setSheetOpen(false)}>
          {renderPanel(() => setSheetOpen(false))}
        </BottomSheet>
      )}
    </>
  );
}

// Pure derived values FeedCard's badges/subtitle logic need -- pulled out so
// FeedCard's own complexity gate score (was 46, ESLint max 15) doesn't carry
// the branches inside these computations too (2026-09-15 sweep of design/'s
// TS complexity debt, devlogs/TODO.md "3/N done" tracker -- FeedCard was the
// new worst offender as of the 2026-09-10 re-count).
function useFeedCardBadges(book: any) {
  const isShort = book.chapterCount === 1;
  const tweetCount = book.tweetCount || book.chapterCount || 0;
  const seriesOthers = (book.seriesCount || 0) > 1 ? book.seriesCount - 1 : 0;
  // BRIDGE, delete once "Retire physical series merging" migration is done
  // (devlogs/TODO.md) -- a still-consolidated.flag book has no series_registry
  // membership at all (seriesOthers stays 0 for it), so it showed no "외 N편"
  // equivalent despite genuinely being N sources folded into one file (user
  // report 2026-09-04: "이전 방식으로 병합된 시리즈도 외 n권으로 뜰 수 있게").
  // Sourced from its OWN chapterCount instead of seriesCount -- mutually
  // exclusive with seriesOthers by construction (a book only ever has one
  // or the other: server/core/library_index.py's `consolidated` field is
  // only true pre-migration, seriesCount only becomes >1 post-migration).
  const consolidatedOthers = seriesOthers === 0 && book.consolidated && (book.chapterCount || 0) > 1
    ? book.chapterCount - 1 : 0;
  // A Series card (2+ registered members AND a resolvable series_registry id
  // to fetch episode data from) gets the "외 N편" badge as a popover/sheet
  // trigger (SeriesEpisodesBadge). A book with a stale/legacy seriesCount but
  // no seriesId can't fetch episode data, so its badge stays a plain label.
  const isSeriesCard = seriesOthers > 0 && !!book.seriesId;
  return { isShort, tweetCount, seriesOthers, consolidatedOthers, isSeriesCard };
}

// FeedCard's top-right action: the "..." popup menu (Popover on desktop, BottomSheet
// on a phone -- FeedCardMoreMenu), or the select-mode checkbox.
function FeedCardActions({ readOnly, selectMode, selected, onSelect, book, menu, hideMenu = false }: any) {
  if (readOnly) return null;
  return (
    <div className="feed-card__actions">
      {!selectMode && !hideMenu && <FeedCardMoreMenu book={book} {...menu} />}
      {selectMode && (
        <button
          className="feed-card__select"
          onClick={e => { e.stopPropagation(); onSelect?.(book.id); }}
          aria-label={selected ? 'Deselect' : 'Select'}
        >
          {selected && <IconCheck size={14} />}
        </button>
      )}
    </div>
  );
}

// "+N more" for a card that stands for a series (opens the episode list when the series id is known).
function SeriesMoreBadge({ book, seriesOthers, isSeriesCard, onOpenBook, onOpen }: any) {
  if (seriesOthers <= 0) return null;
  return isSeriesCard
    ? <SeriesEpisodesBadge
        book={book}
        count={seriesOthers}
        onOpenBook={(fid: string) => (onOpenBook ? onOpenBook(fid) : onOpen?.(book))}
      />
    : <span className="feed-card__series-badge">+{seriesOthers} more</span>;
}

// FeedCard's title row -- the "외 N편"/consolidated-bridge badges next to the
// book title. Extracted verbatim, no JSX/behavior change.
function FeedCardTitle({ book, seriesOthers, consolidatedOthers, isSeriesCard, onOpenBook, onOpen }: any) {
  if (book.contentKind === "thread" && !(isSeriesCard && book.seriesTitle)) return null;   // a thread shows its tweet, not a title
  return (
    <h3 className="feed-card__title">
      {isSeriesCard && book.seriesTitle ? book.seriesTitle : displayTitle(book)}
      {book.contentKind === "thread"
        ? <span className="feed-card__series-count">{book.seriesCount} threads</span>
        : <SeriesMoreBadge book={book} seriesOthers={seriesOthers} isSeriesCard={isSeriesCard} onOpenBook={onOpenBook} onOpen={onOpen} />}
      {consolidatedOthers > 0 && <span className="feed-card__series-badge">+{consolidatedOthers} more</span>}
    </h3>
  );
}

// FeedCard's body -- title row + subtitle + thread/image/excerpt content +
// tags. Extracted verbatim, no JSX/behavior change.
function FeedCardBody({ book, isShort, tweetCount, seriesOthers, consolidatedOthers, isSeriesCard, onOpenBook, onOpen, menu, onTagSearch }: any) {
  const tags: string[] = [
    ...(book.adult ? ['19'] : []),
    ...(book.tags || []).filter((t: string) => !(book.adult && t === '19')),
  ];
  // A thread series has no rating / comments of its own: each thread row carries them (ThreadSeriesDigest).
  const ownRatingRow = !(isSeriesCard && book.contentKind === "thread");
  // a thread shows its rating beside its comment, as a series row does; other works show it in the tag row
  const isThread = book.contentKind === "thread";
  const ratingValue = ownRatingRow && !isThread ? Number(book.rating || 0) : 0;
  return (
    <div className="feed-card__body">
      <FeedCardTitle
        book={book}
        seriesOthers={seriesOthers}
        consolidatedOthers={consolidatedOthers}
        isSeriesCard={isSeriesCard}
        onOpenBook={onOpenBook}
        onOpen={onOpen}
      />
      {isShort && book.subtitle && (
        <p className="p p--soft feed-card__subtitle">{book.subtitle}</p>
      )}
      {book.contentKind === "thread" ? (
        isSeriesCard && book.seriesTitle ? (
          <ThreadSeriesDigest
            book={book}
            menu={menu}
            onOpenThread={(id: string) => (onOpenBook ? onOpenBook(id) : onOpen?.({ ...book, id }))}
            renderMore={(rest: number) => (
              <SeriesMoreBadge book={book} seriesOthers={rest} isSeriesCard={isSeriesCard} onOpenBook={onOpenBook} onOpen={onOpen} />
            )}
          />
        ) : (
          <>
            <ThreadPreview thread={{ ...book, tweetCount }} />
            <SeriesMoreBadge book={book} seriesOthers={seriesOthers} isSeriesCard={isSeriesCard} onOpenBook={onOpenBook} onOpen={onOpen} />
          </>
        )
      ) : book.contentKind === "image" && (book.previewImages?.length ?? 0) > 0 ? (
        <FeedImageStrip book={book} />
      ) : book.excerpt ? (
        <p className="p p--faint feed-card__excerpt">{book.excerpt}</p>
      ) : null}
      {ownRatingRow && <FeedCardRatingMemo rating={book.rating} comments={book.comments} showRating={isThread} />}
      {(ratingValue > 0 || tags.length > 0) && (
        <div className="feed-card__tags">
          {ratingValue > 0 && <span className="tag feed-card__rating-text tnum">{`★ ${ratingValue.toFixed(1)}`}</span>}
          {tags.map(t => (
            // A tag searches for itself, the "19" badge too (it keeps its amber look).
            onTagSearch ? (
              <button key={t} type="button" className={`tag tag--link${t === '19' ? ' tag--adult' : ''}`} onClick={e => { e.stopPropagation(); onTagSearch(t); }}>{t}</button>
            ) : (
              <span key={t} className={`tag${t === '19' ? ' tag--adult' : ''}`}>{t}</span>
            )
          ))}
        </div>
      )}
    </div>
  );
}

export function FeedCard({
  book,
  selected = false,
  selectMode = false,
  // Read-only row (no "더보기" action button, no select checkbox, no
  // action panel) -- used by the reader's end-of-work "More from this
  // author" list, which has no rating/memo/collection/delete wiring.
  readOnly = false,
  onOpen,
  onOpenBook,
  onFix,
  onDeleteBook,
  onSelect,
  onAuthor = undefined,
  setRating,
  setComments,
  toggleStarred,
  onTagSearch = undefined,
  dnd = {},
}: any) {
  // Both the "..." action menu (FeedCardMoreMenu) and the series episode list
  // (SeriesEpisodesBadge) are <Popover>/<BottomSheet> popups: nothing on a card
  // expands inline any more, so a card has no "expanded" state.
  const { isShort, tweetCount, seriesOthers, consolidatedOthers, isSeriesCard } = useFeedCardBadges(book);

  const open = () => {
    if (selectMode) { onSelect?.(book.id); return; }
    onOpen?.(book);
  };

  const unsaved = useUnsaved(book.id);
  const date = formatPostDateCompact(book);
  const menu = { onOpen, onFix, onDeleteBook, setRating, setComments, toggleStarred };
  // a thread series has no rating / comments / menu of its own: each thread row carries them
  const threadSeries = isSeriesCard && book.contentKind === "thread";

  const hold = useHoldForMenu(":scope > .feed-card__actions .feed-card__more", !readOnly && !selectMode && !threadSeries)

  return (
    <>
    <div className={`feed-card ${selected ? 'is-selected' : ''}${unsaved && !threadSeries ? ' is-unsaved' : ''}`} onClick={open} {...dnd} {...hold}>
      <button
        className="feed-card__avatar-btn"
        onClick={e => { e.stopPropagation(); onAuthor?.(book.author, book); }}
        aria-label={book.author}
      >
        <AuthorAvatar src={book.authorAvatar} name={book.author} size={36} />
      </button>
      <div className="feed-card__meta">
        <button
          className="feed-card__author"
          onClick={e => { e.stopPropagation(); onAuthor?.(book.author, book); }}
        >
          {book.author}
        </button>
        {book.starred && <span className="feed-card__starred" role="img" aria-label="Marked"><IconBookmarkFill size={11} /></span>}
        {date && <span className="p p--faint p--sm feed-card__date">{date}</span>}
        {displayedViewCount(book) > 0 && <span className="p p--faint p--sm feed-card__views">· Views {formatViewCount(displayedViewCount(book))}</span>}
      </div>
      <FeedCardActions
        readOnly={readOnly}
        selectMode={selectMode}
        selected={selected}
        onSelect={onSelect}
        book={book}
        menu={menu}
        hideMenu={threadSeries}
      />
      <FeedCardBody
        book={book}
        isShort={isShort}
        tweetCount={tweetCount}
        seriesOthers={seriesOthers}
        consolidatedOthers={consolidatedOthers}
        isSeriesCard={isSeriesCard}
        onOpenBook={onOpenBook}
        onOpen={onOpen}
        menu={menu}
        onTagSearch={onTagSearch}
      />
    </div>
    </>
  );
}
