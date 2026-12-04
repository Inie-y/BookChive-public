import { useUnsaved } from "../data/offline";
import React from "react"
import { authorKeyOf, authorAvatarOf } from "../authorIdentity"
import { platformLabel } from "../icons"
import { BookHero } from "./BookHero"
import { continueCoverOf } from "../screens/library/ContinueRows"
import { BookHighlights } from "../screens/notes"
import { displayTitle, displayedViewCount, formatViewCount, formatWrittenDate } from "../utils"
import { SourceBadge, hasSourceTrouble, isThreadBook } from "./LibraryCommon"
import { normalizeBook } from "../data/libraryClient"
import { FeedCardMoreMenu } from "./FeedCardMoreMenu"
import { CommentList } from "./CommentList"
import { Popover } from "./Popover"
import { AuthorAvatar } from "./AuthorAvatar"
import { IconBack, IconMore } from "../icons"
import { useBackLayer } from "../data/backLayers"

// Work detail page. SERIES-based since 2026-10-20 (user: "judging by the file is confusing"): a work with several files shows the
// SERIES -- its title, rating and comment (both series-wide), totals, and its files as the list -- and everything that belongs
// to one file (tags, views, size, written date, URL, star / download / edit that file) sits behind the "..." of that file's
// row (the shared "..." popup). A work with ONE file is its own series: it keeps the file info and the star / download / edit buttons
// inline. Layout (redesigned 2026-10-12, user spec): one centered column --
// cover, title (.h2), author and rating (.h3, gray), the reader's own
// comment, the read buttons -- then three sections (File info, Series, More
// from this author) that share one heading style (.h3). Built from
// primitives only (design/DESIGN-primitives.md); the Series / author lists
// keep just title, subtitle and views.

// Minimal row for the Series / More from this author / Similar lists: title,
// then one faint line with the subtitle and views. No author, date, tags,
// avatar or excerpt (user spec 2026-10-12).
function DetListRow({ book, isCurrent, onOpen, ownViews = false }: any) {
  // `ownViews`: the series list shows each FILE's own count (displayedViewCount would repeat the series total on every row).
  const views = ownViews ? (book.views || 0) : displayedViewCount(book);
  const meta = [book.subtitle, views > 0 ? `Views ${formatViewCount(views)}` : ""].filter(Boolean).join(" · ");
  const unsaved = useUnsaved(book.id);
  // A thread has no title of its own (every one carries the series name): it is told apart by its first tweet's text.
  const label = book.contentKind === "thread"
    ? (String(book.excerpt || "").replace(/\s+/g, " ").trim() || String(book.title || "").trim() || displayTitle(book))
    : displayTitle(book);
  return (
    <button type="button" className={`compact-list-row${isCurrent ? " is-current" : ""}${unsaved ? " is-unsaved" : ""}`} onClick={() => onOpen(book)}>
      <span className="compact-list-row__title">{label}</span>
      {meta && <span className="p p--faint p--sm compact-list-row__meta">{meta}</span>}
    </button>
  );
}

// Other files sharing this book's series_name, ordered by addedAt (no
// explicit chapter-order field exists yet -- see devlogs/TODO.md's
// series_registry migration item), current file highlighted. Renders
// nothing for a lone file (series of 1) or when the book has no series_name
// at all -- "Series section absent, not empty" for standalone works.
// seriesBooks is computed once by the parent (BookDetailScreen), since
// DetReadBlock's CTA shape also depends on whether series siblings exist.
// One book of a detail-page list: its row, and the shared "..." popup (rating, star, comments, Edit, Delete). The row comes
// from the live library list when it is there, so a star or rating just set shows at once.
function DetRow({ book, current, ownViews, books, openBook, menu }: any) {
  const live = books?.find((b: any) => b.id === book.id) ?? book;
  return (
    <div className="det-ep-row">
      <DetListRow book={live} isCurrent={current} ownViews={ownViews} onOpen={() => openBook?.(live, true)} />
      <FeedCardMoreMenu book={live} {...menu} />
    </div>
  );
}

// Series section: the other files sharing this book's series, current one highlighted. Renders nothing for a lone
// file -- "Series section absent, not empty" for standalone works. seriesBooks is computed once by the parent
// (BookDetailScreen), since DetReadBlock's CTA shape also depends on whether series siblings exist.
function DetSeriesSection({ book, seriesBooks, seriesTitle, books, openBook, menu }: any) {
  const [all, setAll] = React.useState(false);
  if (!seriesBooks.length) return null;
  const at = Math.max(0, seriesBooks.findIndex((b: any) => b.id === book.id));
  const from = Math.min(Math.max(0, at - 2), Math.max(0, seriesBooks.length - SERIES_SHOWN));
  const shown = all || seriesBooks.length <= SERIES_SHOWN ? seriesBooks : seriesBooks.slice(from, from + SERIES_SHOWN);

  return (
    <section className="det-section det-series-section">
      <div className="det-series-head">
        <h2 className="det-sec-title">
          {`Series · ${seriesTitle}`}
          <sup className="tnum">{seriesBooks.length}</sup>
        </h2>
      </div>
      <div>
        {shown.map((b: any) => (
          <DetRow key={b.id} book={b} current={b.id === book.id} ownViews books={books} openBook={openBook} menu={menu} />
        ))}
      </div>
      {seriesBooks.length > SERIES_SHOWN && (
        <button type="button" className="det-show-all" onClick={() => setAll(v => !v)}>
          {all ? "Show fewer" : `Show all (${seriesBooks.length})`}
        </button>
      )}
    </section>
  );
}

// A long series shows five files around the one you are on; "Show all" opens the rest.
const SERIES_SHOWN = 5;

// Details: the synopsis in full (when the source gave one), then ONE line of facts split by "|": views, characters, tags, written
// date (a series: episodes, views, characters, tags). The address is not repeated: the source tag above the title links to it.
function DetDetails({ book, hasSeries, seriesBooks, onTagSearch }: any) {
  const info = book.workInfo || {};
  const synopsis = String(info.ko?.introduction || info.introduction || book.blurb || "").trim();
  const sum = (f: (b: any) => number) => seriesBooks.reduce((n: number, b: any) => n + (f(b) || 0), 0);
  const views = hasSeries ? sum((b: any) => b.views) : displayedViewCount(book);
  const chars = hasSeries ? sum((b: any) => b.charCount) : (book.charCount || 0);
  const written = hasSeries ? "" : formatWrittenDate(book.publishedAt);
  const tags: string[] = Array.isArray(book.tags) ? book.tags.filter((t: any) => typeof t === "string" && t) : [];
  const facts: React.ReactNode[] = [
    hasSeries ? `${seriesBooks.length} eps` : null,
    views > 0 ? `Views ${formatViewCount(views)}` : null,
    chars > 0 ? `${formatViewCount(chars)} chars` : null,
    tags.length ? tags.map((t, i) => (
      <React.Fragment key={t}>
        {i > 0 && ", "}
        <button type="button" className="det-tag-link" onClick={() => onTagSearch?.(t)}>{t}</button>
      </React.Fragment>
    )) : null,
    written || null,
  ].filter(Boolean);
  if (!synopsis && !facts.length) return null;
  return (
    <section className="det-section det-file">
      <h2 className="det-sec-title">Details</h2>
      {synopsis && <p className="det-synopsis">{synopsis}</p>}
      {facts.length > 0 && (
        <div className="det-facts">
          {facts.map((f, i) => (
            <React.Fragment key={i}>
              {i > 0 && <span className="det-facts__sep" aria-hidden="true">|</span>}
              <span>{f}</span>
            </React.Fragment>
          ))}
        </div>
      )}
    </section>
  );
}

// "Similar works": the author's other works (never a file of this series: the Series list above has those), then works that read
// alike. One list, one heading. (The author part used to be its own "More from this author" section.)
function DetSimilarSection({ book, authorBooks, seriesIds, books, openBook, menu }: any) {
  const [similar, setSimilar] = React.useState<any[]>([]);

  React.useEffect(() => {
    setSimilar([]);
    fetch(`/api/similar/${encodeURIComponent(book.id)}?limit=7`)
      .then(r => r.ok ? r.json() : { items: [] })
      // Run each result through the SAME normalizeBook() the main library list uses (design/data/libraryClient.ts) instead of
      // using the raw API record directly, so views/subtitle fields are populated.
      .then(d => setSimilar((d.items || []).map((it: any) => normalizeBook(it))))
      .catch(() => {});
  }, [book.id]);

  const list = React.useMemo(() => {
    const seen = new Set<string>([book.id, ...seriesIds, ...authorBooks.map((b: any) => b.id)]);
    return [...authorBooks, ...similar.filter(s => !seen.has(s.id))];
  }, [similar, authorBooks, seriesIds, book.id]);

  if (!list.length) return null;

  return (
    <section className="det-section det-other-works">
      <h2 className="det-sec-title">{"Similar works"}<sup className="tnum">{list.length}</sup></h2>
      <div>
        {list.map(s => <DetRow key={s.id} book={s} books={books} openBook={openBook} menu={menu} />)}
      </div>
    </section>
  );
}

// CTA row: a book with series siblings gets TWO buttons ("Read from Ep.1"
// jump-to-first + a contextual resume/start primary button); a standalone
// book gets the ONE contextual button, full width. No arrow glyph (user
// spec 2026-10-12).
function DetReadBlock({ book, hasSeries, isThread, openReader, safeNext }: any) {
  const primaryLabel = book.progress > 0 && book.progress < 1
    ? (isThread ? "Resume" : `Resume ${String(safeNext + 1).padStart(2, "0")}`)
    : book.progress >= 1 ? "Read again" : "Start reading";
  return (
    <div className="det-cta-row">
      {hasSeries && (
        <button className="btn btn--ghost det-cta-btn" onClick={() => openReader(book, 0)}>
          {"Read from Ep.1"}
        </button>
      )}
      <button className="btn btn--primary det-cta-btn" onClick={() => openReader(book, safeNext)}>
        {primaryLabel}
      </button>
    </div>
  );
}

// The head: the shared big-picture hero (components/BookHero.tsx) -- series picture, else the book's, else grey -- with the back
// arrow and the shared "..." menu (rating, star, comments, Edit, Delete) on it, then the source line and the reader's own
// comment. (Remodelled 2026-12: the separate star / download / edit buttons and the centred cover are gone; the menu has them.)
function DetHero({
  book, books, onOpenComments, setRating, onAuthor, onBack, menu, hasSeries, seriesTitle, seriesBooks }: any) {
  const firstTag = Array.isArray(book.tags) ? String(book.tags.find((t: any) => typeof t === "string" && t) || "") : "";
  const chars = hasSeries
    ? seriesBooks.reduce((n: number, b: any) => n + (b.charCount || 0), 0)
    : (book.charCount || 0);
  // the site it came from: a platform's own label, else the gallery name, else the address's host
  const host = (() => { try { return new URL(book.sourceUrl).hostname.replace(/^www\./, ""); } catch { return ""; } })();
  const sourceLabel = platformLabel(book.source || book.sourceType) || book.galleryName || host;
  // from X: "X (@account)", the bracket part kept quiet
  const handle = String(book.author_handle || "").replace(/^@+/, "");
  const sourceTag = { label: sourceLabel, sub: sourceLabel === "X" && handle ? `(@${handle})` : "", href: book.sourceUrl || undefined };
  const meta = [
    book.author || "Unknown",
    hasSeries ? `${seriesBooks.length} eps` : "",
    chars > 0 ? formatViewCount(chars) : "",
    firstTag,
  ].filter(Boolean).join(" · ");
  return (
    <>
      <BookHero
        toneKey={String(book.title || "")}
        // the same picture the Home "Continue" banner picks: the series cover, this file's, another file's, one inside the book
        src={continueCoverOf(book, books)} adult={!!book.adult}
        avatar={authorAvatarOf(book, books)}
        title={hasSeries && seriesTitle ? seriesTitle : displayTitle(book)}
        source={sourceTag}
        meta={meta} rating={book.rating || 0} onRate={(v: number) => setRating?.(book.id, v)} onBack={onBack}
        menu={<FeedCardMoreMenu book={book} {...menu} />}
        // the in-app author page, never book.author_url (the original platform's profile): the File info URL row covers the source
        onWho={() => onAuthor?.(book.author, book)}
      />
      {hasSourceTrouble(book.sourceStatus) && (
        <div className="p p--faint p--sm det-eyebrow">
          <SourceBadge sourceUrl={book.sourceUrl} sourceStatus={book.sourceStatus} sourceStatusMsg={book.sourceStatusMsg} />
        </div>
      )}
      {/* the comments as plain text, no box and no buttons: pressing them opens the comments page (edit / delete / add there) */}
      <h2 className="det-sec-title det-sec-title--bare">
        My comment
        {(book.comments ?? []).filter((c: any) => c.text?.trim()).length >= 2 && <sup>{(book.comments ?? []).filter((c: any) => c.text?.trim()).length}</sup>}
      </h2>
      <button type="button" className="det-comment-peek" onClick={onOpenComments}>
        {(book.comments ?? []).filter((c: any) => c.text?.trim()).length > 0
          ? (book.comments ?? []).filter((c: any) => c.text?.trim()).map((c: any) => (
              <span className="det-comment-peek__text" key={c.id}>{String(c.text).replace(/\s+/g, " ").trim()}</span>
            ))
          : <span className="det-comment-peek__empty">{book.contentKind === "thread" ? "Add a note about this thread…" : hasSeries ? "Add a comment about this series…" : "Add a comment…"}</span>}
      </button>
    </>
  );
}

// The comments page: back arrow left, "..." right (Add comment), a divider, then who the work is by, then the comments with
// their edit / delete buttons. Opened by pressing the comments on the book page.
function DetCommentsPage({ book, books, title, hasSeries, setComments, onClose, startAdding }: any) {
  const [adding, setAdding] = React.useState(!!startAdding);
  useBackLayer(onClose, true);
  return (
    <div className="screen detail-screen det-cpage">
      <div className="det-body">
        <div className="col col--narrow">
          <div className="det-cpage__bar">
            <button type="button" className="icon-btn" aria-label="Back" onClick={onClose}><IconBack size={18} /></button>
            <Popover
              label="Comments" align="end" variant="menu"
              renderTrigger={p => (
                <button {...p} type="button" className="icon-btn" aria-label="Comment actions"><IconMore size={16} /></button>
              )}
            >
              {close => (
                <button type="button" className="dropdown__item" onClick={() => { close(); setAdding(true); }}>Add comment</button>
              )}
            </Popover>
          </div>
          <div className="det-cpage__who">
            <AuthorAvatar src={authorAvatarOf(book, books)} name={book.author || ""} size={48} />
            <div className="det-cpage__text">
              <div className="det-cpage__author">{book.author || "Unknown"}</div>
              <div className="p p--faint p--sm">{title}</div>
            </div>
          </div>
          <h2 className="det-sec-title det-sec-title--bare">
            My comment
            {(book.comments ?? []).length >= 2 && <sup>{(book.comments ?? []).length}</sup>}
          </h2>
          <CommentList
            className="det-comments"
            comments={book.comments ?? []}
            onChange={next => setComments(book.id, next)}
            hideAdd
            adding={adding}
            onAddingChange={setAdding}
            placeholder={book.contentKind === "thread" ? "Notes about this thread…" : hasSeries ? "Notes about this series…" : "Notes about this book…"}
          />
        </div>
      </div>
    </div>
  );
}

export function BookDetailScreen({ book, openReader, toggleStarred, setRating, setComments, onEditFile, onDeleteBook, onAuthor, books, openBook, onTagSearch, onBack, highlights, notes, deleteHighlight, deleteNote, updateHighlightNote, hydrateBook, fromNotes = false }: any) {
  const menu = { onFix: onEditFile, onDeleteBook, setRating, setComments, toggleStarred };
  const effectiveCount = book.chapters?.length ?? book.chapterCount;
  const nextIndex = Math.max(0, Math.round(effectiveCount * book.progress));
  const safeNext = Math.min(nextIndex, effectiveCount - 1);

  const isThread = isThreadBook(book);

  // core.series_registry-based grouping (book.series, from
  // mobile_reader.load_book_detail()) is preferred again as of 2026-08-27,
  // re-enabled after crawl-time auto-registration into the registry was
  // permanently disabled the same day it was reverted
  // (crawl_helpers/raw_store.py::register_series_best_effort() is now a
  // no-op) -- every registry membership reaching this component from here
  // on only exists because a human explicitly confirmed it via the Admin
  // merge tab, not silent auto-registration, closing the exact failure
  // mode that caused the 2026-08-26 revert. Falls back to the older
  // series_name string-match when book.series is absent, or resolves to
  // fewer than 2 members that are actually in the currently-loaded `books`
  // list (a registered member not yet loaded/crawled shouldn't silently
  // collapse the section for the ones that are) -- so books not yet
  // migrated onto the registry keep working exactly as before.
  const seriesInfo = React.useMemo(() => {
    const members = book.series?.members || [];
    if (members.length >= 2) {
      const orderById = new Map<string, number>(members.map((m: any, i: number) => [m.file_id, i]));
      const resolved = (books || []).filter((b: any) => orderById.has(b.id));
      if (resolved.length >= 2) {
        // Non-null: `resolved` was just filtered to ids present in orderById
        // (line above), but Map#get()'s return type can't carry that filter's
        // narrowing across the closure boundary.
        const sorted = [...resolved].sort((a: any, b: any) => orderById.get(a.id)! - orderById.get(b.id)!);
        // The registry's own title is more trustworthy than this book's own
        // series_name field, which may be empty or platform-noisy for a
        // registry-only member.
        return { books: sorted, title: book.series?.title || book.series_name };
      }
    }
    // The phone's cached book body has no `series` payload: take the same series from the list rows.
    const sid = book.series?.id || book.seriesId;
    if (sid) {
      const rows = (books || [])
        .filter((b: any) => b.seriesId === sid && typeof b.seriesOrder === "number" && b.seriesOrder >= 0)
        .sort((a: any, b: any) => a.seriesOrder - b.seriesOrder);
      if (rows.length >= 2) return { books: rows, title: rows[0].seriesTitle || book.series?.title || book.seriesTitle || book.series_name };
    }
    if (!book.series_name) return { books: [], title: "" };
    const siblings = (books || []).filter((b: any) => b.series_name === book.series_name);
    if (siblings.length < 2) return { books: [], title: "" };
    const sorted = [...siblings].sort((a: any, b: any) => String(a.addedAt || "").localeCompare(String(b.addedAt || "")));
    return { books: sorted, title: book.series_name };
  }, [books, book.series, book.series_name, book.seriesId]);
  const seriesBooks = seriesInfo.books;
  const seriesTitle = seriesInfo.title;
  const hasSeries = seriesBooks.length > 0;
  // Same author by identity (profile/handle), not by name: unrelated authors can share a name (bug 2026-10-12). Files of THIS
  // series are not "more": the Series list above already has them.
  const myAuthorKey = authorKeyOf(book);
  const authorBooks = React.useMemo(() => {
    const inSeries = new Set<string>([book.id, ...seriesBooks.map((b: any) => b.id)]);
    return (books || []).filter((b: any) =>
      !inSeries.has(b.id) && !(book.seriesId && b.seriesId === book.seriesId) && authorKeyOf(b) === myAuthorKey).slice(0, 6);
  }, [books, book.id, book.seriesId, seriesBooks, myAuthorKey]);
  const authorSkip = React.useMemo(() => [book.id, ...seriesBooks.map((b: any) => b.id)], [book.id, seriesBooks]);

  const [commentsOpen, setCommentsOpen] = React.useState(false);
  // a different book (opened from a list on this page) starts closed
  React.useEffect(() => { setCommentsOpen(false); }, [book.id]);
  if (commentsOpen) {
    return (
      <DetCommentsPage
        book={book} books={books} setComments={setComments} hasSeries={hasSeries}
        title={hasSeries && seriesTitle ? seriesTitle : displayTitle(book)}
        startAdding={!(book.comments ?? []).some((c: any) => c.text?.trim())}
        onClose={() => setCommentsOpen(false)}
      />
    );
  }

  return (
    <div className="screen detail-screen">
      <div className="det-body">
        <div className="col col--narrow">
          <DetHero
            book={book} books={books} onOpenComments={() => setCommentsOpen(true)} setRating={setRating} onAuthor={onAuthor} onBack={onBack} menu={menu}
            hasSeries={hasSeries} seriesTitle={seriesTitle} seriesBooks={seriesBooks}
          />

          <DetReadBlock
            book={book} hasSeries={hasSeries} isThread={isThread} openReader={openReader} safeNext={safeNext}
          />

          {/* the highlights: all of them when the page was opened from Notes, else the first three */}
          <BookHighlights
            book={book} books={books} highlights={highlights} notes={notes} hydrateBook={hydrateBook}
            openReader={openReader} deleteHighlight={deleteHighlight} deleteNote={deleteNote} updateHighlightNote={updateHighlightNote}
            limit={fromNotes ? 0 : 3}
          />

          <DetSeriesSection
            book={book} seriesBooks={seriesBooks} seriesTitle={seriesTitle}
            books={books} openBook={openBook} menu={menu}
          />

          <DetDetails book={book} hasSeries={hasSeries} seriesBooks={seriesBooks} onTagSearch={onTagSearch} />

          <DetSimilarSection book={book} authorBooks={authorBooks} seriesIds={authorSkip} books={books} openBook={openBook} menu={menu} />
        </div>
      </div>
    </div>
  );
}
