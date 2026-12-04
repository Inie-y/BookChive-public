import { IconMore, IconSort, IconClose, IconCheck, IconChevron, IconPanelLeft } from "../../icons"
import { BottomSheet } from "../../components/BottomSheet"
import { useIsDesktop } from "../../hooks/useIsDesktop"
import React from "react"
import { ActionBtn } from "../../components/ActionBtn"
import { AuthorAvatar } from "../../components/AuthorAvatar"
import { Popover } from "../../components/Popover"
import { authorAvatarOf } from "../../authorIdentity";
import { relativeDate } from "../../utils"
import { LIBRARY_KINDS } from "../../data/libraryKinds"
import { contentCategoryOf } from "../../components/LibraryCommon"
import { renderInlines, renderInline } from "../../reader-utils"
import { apiFetchBookDetail } from "../../data/libraryClient"
import { highlightIdentity } from "../../data/highlightIdentity"
import { isKnownMissing, markMissing } from "../../data/orphanLookupCache"
import { blocksMatchQuote, locateHighlight } from "../../data/highlightQuoteMatch"
import { horizontalSwipe } from "../../data/swipe"
import { LoadingPrimitive } from "../../components/LoadingPrimitive"
import { NoteLargeMedia, NoteThumb } from "./NoteMedia"
import { useBackLayer } from "../../data/backLayers"
import type { BookComment } from "../../types"

function _fallbackBook(id: string) {
  return { id, title: id, author: "", authorAvatar: "", chapterCount: 0, chapters: [] } as any;
}

function _legacyStablePrefix(id: string): string {
  const parts = String(id || "").split("_");
  if (parts.length >= 3 && /^[a-f0-9]{6,}$/i.test(parts[parts.length - 1])) {
    return `${parts.slice(0, -1).join("_")}_`;
  }
  return "";
}

function _findBook(books: any[], id: string) {
  const exact = books.find(b => b.id === id || b.file_id === id);
  if (exact) return { book: exact, orphan: false };
  const prefix = _legacyStablePrefix(id);
  if (prefix) {
    const matched = books.find(b => String(b.id || b.file_id || "").startsWith(prefix));
    if (matched) return { book: matched, orphan: false };
  }
  return { book: _fallbackBook(id), orphan: true };
}

// Group by SERIES, not by individual chapter file -- a highlight saved
// against one chapter, once that chapter is absorbed into another book's
// own canonical during a series merge (consolidate_series.py), must not
// spawn its own duplicate "book" card once resolved (see
// _resolveOrphanBooks below) -- it belongs with the rest of that series'
// notes. `book` here is the EFFECTIVE book already resolved for an item
// (live directly, or via the on-demand resolve path) -- null means still
// genuinely unresolved/orphaned, keep it under its own raw id so it
// doesn't silently merge into an unrelated group. User-reported 2026-09-02,
// real case: "헤이! 라임!" -- 8 of 9 chapter ids absorbed into one
// canonical, each would otherwise show as its own "삭제됨" (deleted) card.
function _bookGroupKey(book: any, fallbackId: string): string {
  if (!book) return fallbackId || "orphan";
  if (book.seriesId) return `series:${book.seriesId}`;
  return book.id || book.file_id || fallbackId;
}

type GroupItem = {
  id: string;
  key: string;
  type: "highlight" | "note";
  chapter: number;
  text: string;
  note: string;
  imageUrl: string;
  videoUrl?: string;
  sourceBookId: string;
  book: any;
  bookTitle: string;
  bookAuthor: string;
  createdAt: string;
  _orphan: boolean;
  blockIndices?: number[];
  chapterId?: string;
  // Set when 2+ duplicate records of this highlight each carry a DIFFERENT
  // note (user request 2026-10-01: don't silently hide one). Oldest first, all
  // listed one under another (2026-10-14: the Prev/Next pager was dropped);
  // `item.note`/`item.id` stay pointed at noteVariants[0] so a single-note
  // group (the common case) renders exactly as before.
  noteVariants?: Array<{ id: string; note: string }>;
};

// Highlight quotes are saved as flat plain text (window.getSelection() has no
// concept of bold/italic), so bold/em can only be recovered by looking the
// original block back up via `blockIndices` (recorded at highlight-save
// time, see reader-utils.tsx::computeHighlightBlockIndices). Needs the book's
// chapters loaded in memory -- the hydrateBook effect below fetches them if
// they aren't cached yet. Falls back to the plain quote until that resolves.
function richHighlightQuote(item: GroupItem): React.ReactNode {
  const blocks = item.book?.chapters?.[item.chapter]?.blocks;
  const indices = item.blockIndices;
  if (!Array.isArray(blocks) || !Array.isArray(indices) || indices.length === 0) return item.text;
  const picked = indices.map(i => blocks[i]);
  if (picked.some(b => !b)) return item.text;
  if (!blocksMatchQuote(picked, item.text)) return item.text;
  return picked.map((b: any, i: number) => (
    <React.Fragment key={i}>
      {i > 0 ? '\n' : ''}
      {Array.isArray(b.inlines) ? renderInlines(b.inlines) : renderInline(b.text || '')}
    </React.Fragment>
  ));
}

type Group = {
  bookId: string;
  book: any;
  bookTitle: string;
  bookAuthor: string;
  items: GroupItem[];
  _orphan: boolean;
};

type RenderNode =
  | { kind: "single"; item: GroupItem }
  | { kind: "gallery"; chapter: number; items: GroupItem[] };

// The SAME annotation record can reach this view more than once: one stored
// highlight id lands under several `bookId::chapter` buckets after a series
// consolidation / a re-crawl that changed the file_id, so
// Object.entries(highlights).flatMap(...) emits it once per bucket (user
// report 2026-09-04: "동일한 노트가 세개" + the "⋯" toggle dead -- a React
// key collision on key={id}). Collapse by the record's own id, keep the
// first. Distinct ids are left alone: two different highlights that merely
// share a short quote across two chapters of one series stay two cards
// (notes-series-grouping-and-orphan-resolve.test.tsx). deleteHighlight now
// scrubs an id from every bucket, so deleting the shown card clears the rest.
//
// Distinct ids with the same identity (same chapter + same quote/image, see
// data/highlightIdentity.ts) also collapse to one card. deleteHighlight
// removes the whole group regardless of which record's id the card shows.
// When 2+ of the duplicates carry DIFFERENT notes, none is discarded -- the
// representative gets `noteVariants` (oldest first) and NoteCard pages
// through them instead of silently keeping only one (user request
// 2026-10-01, real case: postype_10000001_aaaaaaaa's "예시 메모" / "예시 메모,,,").
function dedupeNoteItems(items: GroupItem[]): GroupItem[] {
  const seen = new Set<string>();
  const byIdentity = new Map<string, number>();
  const groups: Array<GroupItem[] | null> = [];
  const out: GroupItem[] = [];
  for (const it of items) {
    const rid = it.key || it.id;
    if (rid && seen.has(rid)) continue;
    if (rid) seen.add(rid);
    const ident = it.type === "highlight"
      ? highlightIdentity({ chapter_id: it.chapterId, imageUrl: it.imageUrl, text: it.text }, `${it.sourceBookId}::${it.chapter}`)
      : null;
    const at = ident ? byIdentity.get(ident) : undefined;
    if (at !== undefined) {
      groups[at]!.push(it);
      continue;
    }
    if (ident) byIdentity.set(ident, out.length);
    groups.push(ident ? [it] : null);
    out.push(it);
  }
  return out.map((representative, i) => {
    const dupes = groups[i];
    if (!dupes || dupes.length < 2) return representative;
    const noted = dupes.filter(d => d.note).sort((a, b) => (a.createdAt || "").localeCompare(b.createdAt || ""));
    if (noted.length < 2) return noted[0] || representative; // 0-1 notes: same as before, one note
    return {
      ...noted[0],
      noteVariants: noted.map(d => ({ id: d.key || d.id, note: d.note })),
    };
  });
}

// Where in the file a highlight sits (see locateHighlight); unlocated ones sort after the located.
const _positionOf = new WeakMap<GroupItem, number>();
function _itemPosition(item: GroupItem): number {
  let at = _positionOf.get(item);
  if (at === undefined) {
    at = locateHighlight(item.book?.chapters?.[item.chapter]?.blocks, item.text || "", item.blockIndices);
    _positionOf.set(item, at);
  }
  return at;
}

// Reading order inside one book / series: volume (series order 1,2,3), then chapter,
// then position in the file -- earliest first. Saved-at only breaks exact ties.
// User ask 2026-10-15: not "newest saved first" any more.
function _volumeRank(item: GroupItem): number {
  const order = item.book?.seriesOrder;
  return typeof order === "number" && order >= 0 ? order : Infinity;
}
function compareNoteReadingOrder(a: GroupItem, b: GroupItem): number {
  const vr = _volumeRank(a) - _volumeRank(b);
  if (vr !== 0 && !Number.isNaN(vr)) return vr;
  if (a.sourceBookId !== b.sourceBookId) return (a.sourceBookId || "").localeCompare(b.sourceBookId || "");
  const ch = (a.chapter ?? -1) - (b.chapter ?? -1);
  if (ch !== 0) return ch;
  const pa = _itemPosition(a);
  const pb = _itemPosition(b);
  if (pa !== pb) return pa === Infinity ? 1 : pb === Infinity ? -1 : pa - pb;
  return (a.createdAt || "").localeCompare(b.createdAt || "");
}

function toRenderNodes(items: GroupItem[]): RenderNode[] {
  // Group image items by volume + chapter (series volumes are separate files that
  // each start at chapter 0, so the chapter index alone would mix them)
  const imgByChapter = new Map<string, GroupItem[]>();
  for (const item of items) {
    if (!item.imageUrl) continue;
    const key = `${item.sourceBookId}::${item.chapter ?? -1}`;
    if (!imgByChapter.has(key)) imgByChapter.set(key, []);
    imgByChapter.get(key)!.push(item);
  }

  // Chapters with 2+ images become gallery nodes
  const gallerySet = new Set<GroupItem>();
  const galleryNodes: RenderNode[] = [];
  for (const imgs of imgByChapter.values()) {
    if (imgs.length < 2) continue;
    imgs.forEach(i => gallerySet.add(i));
    galleryNodes.push({
      kind: "gallery",
      chapter: imgs[0].chapter ?? -1,
      items: [...imgs].sort(compareNoteReadingOrder),
    });
  }

  // Remaining items as singles (single images + all text/notes)
  const singleNodes: RenderNode[] = items
    .filter(i => !gallerySet.has(i))
    .map(i => ({ kind: "single" as const, item: i }));

  // Merge and sort in reading order (a gallery sits where its first image sits)
  return [...galleryNodes, ...singleNodes].sort((a, b) =>
    compareNoteReadingOrder(_nodeLead(a), _nodeLead(b)));
}

// A book's note stream, grouped by chapter. The chapter heading (the chapter's
// own title, verbatim -- no fabricated "N장") shows once; blocks are ordered by
// their most recent highlight so the "recent" reading still holds without
// repeating the name. `label` is "" when the chapter has no title -- the
// caller then renders that block with no heading. Orphan items (source book
// deleted) collapse into one "챕터 미상" block.
type ChapterBlock = {
  key: string;
  book: any;                 // the volume this block's chapter belongs to (series members are separate files)
  chapter: number | null;
  label: string;
  latestAt: string;
  nodes: RenderNode[];
};

function _nodeLead(node: RenderNode): GroupItem {
  return node.kind === "gallery" ? node.items[0] : node.item;
}
function _nodeChapter(node: RenderNode): number {
  return node.kind === "gallery" ? node.chapter : (node.item.chapter ?? -1);
}
function _nodeLatestAt(node: RenderNode): string {
  return node.kind === "gallery" ? (node.items[0]?.createdAt || "") : (node.item.createdAt || "");
}

function groupNodesByChapter(nodes: RenderNode[], book: any, orphan: boolean): ChapterBlock[] {
  const buckets = new Map<string, ChapterBlock>();
  for (const node of nodes) {
    const isOrphanNode = orphan || (node.kind === "single" && node.item._orphan);
    const rawCh = _nodeChapter(node);
    const ch = isOrphanNode || rawCh < 0 ? null : rawCh;
    const lead = _nodeLead(node);
    const bkey = ch == null ? "orphan" : `${lead.sourceBookId}::ch:${ch}`;
    let block = buckets.get(bkey);
    if (!block) {
      const blockBook = ch != null ? (lead.book || book) : book;
      const title = ch != null ? blockBook?.chapters?.[ch]?.title : "";
      block = {
        key: bkey,
        book: blockBook,
        chapter: ch,
        label: ch == null ? "Chapter unknown" : (title ? String(title) : ""),
        latestAt: "",
        nodes: [],
      };
      buckets.set(bkey, block);
    }
    block.nodes.push(node);           // toRenderNodes already sorted these in reading order
    const at = _nodeLatestAt(node);
    if (at > block.latestAt) block.latestAt = at;
  }
  // Blocks follow the same reading order as their first note; "Chapter unknown" goes last.
  return [...buckets.values()].sort((a, b) => {
    if ((a.chapter == null) !== (b.chapter == null)) return a.chapter == null ? 1 : -1;
    return compareNoteReadingOrder(_nodeLead(a.nodes[0]), _nodeLead(b.nodes[0]));
  });
}

// Chapter headings are for series / multi-chapter works only. A standalone
// one-shot ("One-shot") -- no seriesId, one chapter -- shows its highlights flat,
// with no chapter heading at all (user 2026-09-06).
function shouldGroupByChapter(blocks: ChapterBlock[], book: any): boolean {
  if (blocks.length >= 2) return true;
  if (book?.seriesId) return true;
  return Array.isArray(book?.chapters) && book.chapters.length >= 2;
}

// A live (non-orphan) item already has its book; an orphaned one may have
// been resolved on-demand via _resolveOrphanBooks below (its old chapter id
// was absorbed into another book's canonical) -- either way, this is what
// the item's note actually belongs to NOW.
function _effectiveBookFor(item: GroupItem, resolvedBooks: Record<string, any>): any {
  return !item._orphan ? item.book : resolvedBooks[item.sourceBookId] || null;
}

// A freshly-seen group key's initial Group shell. Split out of
// _groupItemsIntoMap (2026-09-15 design/ TS complexity-debt sweep,
// devlogs/TODO.md "5/N done" tracker) -- the ||/?. chains here were most of
// that function's own complexity score.
// A series group is named by its series (the volumes are not separate entries), a lone file by its own title.
function _groupTitle(book: any): string {
  return (book?.seriesId && book?.seriesTitle) || book?.title || "";
}

function _newGroupFor(effectiveBook: any, item: GroupItem): Group {
  return {
    bookId: effectiveBook ? (effectiveBook.id || effectiveBook.file_id || item.sourceBookId) : item.sourceBookId,
    book: effectiveBook || item.book,
    bookTitle: _groupTitle(effectiveBook) || item.bookTitle || item.book?.title || item.sourceBookId,
    bookAuthor: effectiveBook?.author || item.bookAuthor || item.book?.author || "",
    items: [],
    _orphan: !effectiveBook,
  };
}

// Push a resolved COPY, not the raw item -- NoteCard reads `item.book`/
// `item._orphan`/`item.chapter` directly (its own "원문 읽기" visibility, its
// own openReader() target), so it needs the same resolution the group itself
// just got, not the stale unresolved values from `allItems`. `resolvedChapter`
// (server-recorded at merge time, see core.book_metadata.
// resolve_file_id_and_chapter()) replaces the old, now-meaningless chapter
// index only when the merge actually recorded one -- an older merge
// predating that tracking leaves `item.chapter` as-is (still opens the book,
// just not guaranteed the exact chapter).
function _resolvedGroupItem(item: GroupItem, effectiveBook: any): GroupItem {
  if (!effectiveBook) return item;
  const chapter = typeof effectiveBook.resolvedChapter === "number" ? effectiveBook.resolvedChapter : item.chapter;
  return { ...item, book: effectiveBook, chapter, _orphan: false };
}

// Folds `items` into `map` by resolved book, one Group per key. A top-level
// function call doesn't add to its caller's own complexity score the way an
// inline loop body does (see the 3 helpers above).
function _groupItemsIntoMap(items: GroupItem[], resolvedBooks: Record<string, any>): Map<string, Group> {
  const map = new Map<string, Group>();
  for (const item of items) {
    const effectiveBook = _effectiveBookFor(item, resolvedBooks);
    const key = _bookGroupKey(effectiveBook, item.sourceBookId || "orphan");
    let group = map.get(key);
    if (!group) {
      group = _newGroupFor(effectiveBook, item);
      map.set(key, group);
    }
    group.items.push(_resolvedGroupItem(item, effectiveBook));
  }
  return map;
}

// Comments are whole-book data with no chapter/position, so a book with
// comments but zero highlights/notes never shows up via _groupItemsIntoMap
// above -- seed an empty-item group for it here so it still gets a row on
// this screen. Keyed the same way that function keys a live item's book, so
// a book WITH a series (and already-grouped highlights from a sibling
// chapter) doesn't get a second, duplicate group just for its comments
// (every file of a series carries the same list). Mutates `map` in place
// (same map _groupItemsIntoMap returned) rather than returning a new one --
// callers already hold the one true map by this point.
function _seedCommentOnlyGroups(map: Map<string, Group>, books: any[]): void {
  for (const commented of books) {
    if (!commented?.comments?.length) continue;
    const bid = commented.id || commented.file_id;
    const { book, orphan } = _findBook(books, bid);
    const effectiveBook = orphan ? null : book;
    const key = _bookGroupKey(effectiveBook, bid);
    if (map.has(key)) continue;
    map.set(key, {
      bookId: effectiveBook ? (effectiveBook.id || effectiveBook.file_id || bid) : bid,
      book: effectiveBook || book,
      bookTitle: _groupTitle(effectiveBook) || bid,
      bookAuthor: effectiveBook?.author || "",
      items: [],
      _orphan: orphan,
    });
  }
}

function groupByBook(items: GroupItem[], books: any[] = [], resolvedBooks: Record<string, any> = {}): Group[] {
  const map = _groupItemsIntoMap(items, resolvedBooks);
  _seedCommentOnlyGroups(map, books);
  return Array.from(map.values());
}

// The star value of a book: this device's own rating first, else the one the library row carries (saved from another device).
const ratingOf = (g: { bookId: string; book?: any }, ratings: Record<string, number>): number | undefined =>
  ratings[g.bookId] || g.book?.rating || undefined;

function sortGroups(groups: Group[], sort: "recent" | "rating", ratings: Record<string, number>): Group[] {
  // Book order only; the notes inside a book are put in reading order by BookGroup.
  return [...groups].sort((a, b) => {
    if (sort === "rating") {
      const rd = (ratingOf(b, ratings) || 0) - (ratingOf(a, ratings) || 0);
      if (rd !== 0) return rd;
    }
    const at = Math.max(0, ...a.items.map(i => i.createdAt ? new Date(i.createdAt).getTime() : 0));
    const bt = Math.max(0, ...b.items.map(i => i.createdAt ? new Date(i.createdAt).getTime() : 0));
    return bt - at;
  });
}

function NoteGallery({ node, openReader, deleteHighlight }: {
  node: Extract<RenderNode, { kind: "gallery" }>;
  openReader: (book: any, ch: number) => void;
  deleteHighlight: (bookId: string, ch: number, id: string) => void;
}) {
  const { chapter, items } = node;
  const [lightboxIdx, setLightboxIdx] = React.useState<number | null>(null);
  useBackLayer(() => setLightboxIdx(null), lightboxIdx !== null);
  const touchStart = React.useRef<{ x: number; y: number } | null>(null);
  const firstItem = items[0];
  const { book, _orphan } = firstItem;

  React.useEffect(() => {
    if (lightboxIdx === null) return;
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") setLightboxIdx(null);
      if (e.key === "ArrowRight") setLightboxIdx(i => i !== null ? Math.min(i + 1, items.length - 1) : null);
      if (e.key === "ArrowLeft")  setLightboxIdx(i => i !== null ? Math.max(i - 1, 0) : null);
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [lightboxIdx, items.length]);

  function handleDeleteAll() {
    for (const item of items) {
      deleteHighlight(item.sourceBookId || book.id, chapter, item.key || item.id);
    }
  }

  function handleOpen() {
    openReader(book, chapter);
  }

  // Phone: no "..." button. A tap on a picture opens the actions in a bottom sheet (like the other note cards).
  const tapMode = !useIsDesktop();
  const [tapped, setTapped] = React.useState<number | null>(null);

  // The card's actions: the "..." menu on a wide screen, the bottom sheet on a phone.
  function actions(close: () => void) {
    return (
      <>
        {!_orphan && (
          <button className="dropdown__item" onClick={() => { close(); handleOpen(); }}>
            Open in reader
          </button>
        )}
        {tapped !== null && (
          <button className="dropdown__item" onClick={() => { setLightboxIdx(tapped); close(); }}>
            View image
          </button>
        )}
        <button className="dropdown__item dropdown__item--danger" onClick={() => { close(); handleDeleteAll(); }}>
          Delete all
        </button>
      </>
    );
  }

  const shown = items.slice(0, 4);
  const extra = items.length - 4;
  const n = Math.min(items.length, 4);

  return (
    <article className={tapMode ? "note-item note-item--tap" : "note-item"} data-adult={book?.adult ? "1" : undefined}>
      {!tapMode && (
        <Popover
          closeOnScroll
          label="More"
          align="end"
          variant="menu"
          className="note-menu"
          renderTrigger={p => (
            <button {...p} className="note-more-btn" aria-label="More">
              <IconMore size={14} />
            </button>
          )}
        >
          {close => actions(close)}
        </Popover>
      )}
      {tapMode && tapped !== null && (
        <BottomSheet label="Image" onClose={() => setTapped(null)}>
          <div className="note-sheet">{actions(() => setTapped(null))}</div>
        </BottomSheet>
      )}

      <div className={`note-gallery note-gallery-${n}`}>
        {shown.map((item, i) => (
          <button key={item.id} className="note-gallery-cell"
            onClick={() => (tapMode ? setTapped(i) : setLightboxIdx(i))} aria-label={`View image ${i + 1}`}>
            <NoteThumb src={item.imageUrl} />
            {i === 3 && extra > 0 && (
              <div className="note-gallery-more">+{extra}</div>
            )}
          </button>
        ))}
      </div>

      {lightboxIdx !== null && (
        <div className="img-lightbox-overlay" onClick={() => setLightboxIdx(null)}
          onTouchStart={e => {
            const t0 = e.touches[0];
            touchStart.current = t0 ? { x: t0.clientX, y: t0.clientY } : null;
          }}
          onTouchEnd={e => {
            const t1 = e.changedTouches[0];
            const from = touchStart.current;
            touchStart.current = null;
            if (!from || !t1) return;
            const dir = horizontalSwipe(from, { x: t1.clientX, y: t1.clientY });
            if (dir !== 0) setLightboxIdx(i => i === null ? null : Math.max(0, Math.min(i + dir, items.length - 1)));
          }}>
          <NoteLargeMedia key={items[lightboxIdx]?.id} item={items[lightboxIdx]} />
          <button className="img-lightbox-close" onClick={() => setLightboxIdx(null)} aria-label="Close">
            <IconClose size={18} />
          </button>
          {lightboxIdx > 0 && (
            <button className="img-lightbox-nav img-lightbox-nav--prev"
              onClick={e => { e.stopPropagation(); setLightboxIdx(i => i! - 1); }}
              aria-label="Previous image">
              Prev
            </button>
          )}
          {lightboxIdx < items.length - 1 && (
            <button className="img-lightbox-nav img-lightbox-nav--next"
              onClick={e => { e.stopPropagation(); setLightboxIdx(i => i! + 1); }}
              aria-label="Next image">
              Next
            </button>
          )}
          <div className="img-lightbox-counter">{lightboxIdx + 1} / {items.length}</div>
        </div>
      )}
    </article>
  );
}

export function buildItems(highlights: any, notes: any[], books: any[]): GroupItem[] {
  return [
    ...Object.entries(highlights).flatMap(([key, items]) => {
      const [bookId, ch] = key.split("::");
      const { book, orphan } = _findBook(books, bookId);
      return (items as any[]).map(h => ({
        id: h.id, key: h.id, type: "highlight" as const,
        chapter: parseInt(ch), text: h.text || "", note: h.note || "",
        imageUrl: h.imageUrl || "", videoUrl: h.videoUrl || undefined, sourceBookId: bookId, book,
        bookTitle: h.bookTitle || book?.title || bookId,
        bookAuthor: h.bookAuthor || book?.author || "",
        createdAt: h.createdAt || "", _orphan: orphan,
        blockIndices: Array.isArray(h.blockIndices) ? h.blockIndices : undefined,
        chapterId: h.chapter_id || undefined,
      }));
    }),
    ...notes.map((n: any) => {
      const { book, orphan } = _findBook(books, n.bookId);
      return {
        id: n.id, key: n.id, type: "note" as const,
        chapter: n.chapter || 0, text: n.text || "", note: "",
        imageUrl: "", sourceBookId: n.bookId, book,
        bookTitle: n.bookTitle || book?.title || n.bookId,
        bookAuthor: n.bookAuthor || book?.author || "",
        createdAt: n.createdAt || "", _orphan: orphan,
      };
    }),
  ];
}

function BookGroup({ books, group, anchorId, detail = false, limit = 0, onOpen, ratings = {}, openReader, deleteHighlight, deleteNote, updateHighlightNote }: any) {
  const { bookId, book, bookTitle, bookAuthor, items: rawItems, _orphan } = group as Group;
  const items = dedupeNoteItems(rawItems);
  // the star value: this book's own, else any file of its series (the rating belongs to the whole series)
  const rating = ratingOf(group as Group, ratings)
    ?? (books || []).find((b: any) => b?.rating > 0 && ((book?.seriesId && b.seriesId === book.seriesId) || b.id === bookId))?.rating
    ?? undefined;
  const nodes = toRenderNodes(items);
  const chapterBlocks = groupNodesByChapter(nodes, book, _orphan);
  const groupByChapter = shouldGroupByChapter(chapterBlocks, book);
  const streamLatestAt = chapterBlocks.reduce((m, blk) => (blk.latestAt > m ? blk.latestAt : m), "");
  const comments: BookComment[] = book?.comments ?? [];
  // The date on the card: when the newest comment was written, or the newest highlight was saved if there is no comment.
  const headDate = comments.reduce((m, c) => (c.createdAt > m ? c.createdAt : m), "") || streamLatestAt;
  // the card shows every comment, newest first, a couple of lines each; the book's page has them whole
  const newestComments = [...comments].sort((a, b) => (a.createdAt < b.createdAt ? 1 : -1)).filter(c => c.text.trim());
  // The list shows a book as a card; pressing it opens the book's own page (`detail`): its comments and all its highlights.

  // Composite key: two records with the SAME highlight id (a copy that ended
  // up under two chapter buckets) would otherwise collide on key={id}, and a
  // React key collision makes the "⋯" menu toggle fire on the wrong instance
  // / appear dead (user report 2026-09-04). dedupeNoteItems above drops
  // same-id copies; this composite key is the backstop if any slip through.
  function renderNodeLi(node: RenderNode) {
    const nodeKey = node.kind === "gallery"
      ? `gallery-${node.chapter}`
      : `${node.item.sourceBookId ?? ""}#${node.item.chapter ?? ""}#${node.item.key || node.item.id}`;
    return (
      <li key={nodeKey}>
        {node.kind === "gallery" ? (
          <NoteGallery node={node} openReader={openReader} deleteHighlight={deleteHighlight} />
        ) : (
          <NoteCard item={node.item} openReader={openReader}
            deleteHighlight={deleteHighlight} deleteNote={deleteNote}
            updateHighlightNote={updateHighlightNote} />
        )}
      </li>
    );
  }

  function handleGroupClick() {
    if (!_orphan) onOpen?.();
  }
  // `detail` = the highlights part of a book's page (BookHighlights): no card head, only the highlights. `limit` > 0 shows
  // that many and folds the rest behind "Show all".
  const [showAll, setShowAll] = React.useState(false);
  const capped = limit > 0 && !showAll && nodes.length > limit;

  const avatarSrc = authorAvatarOf(book, books);
  return (
    <section className={`note-group${detail ? " note-group--body" : ""}`} id={detail ? undefined : anchorId}>
      {detail ? null : (
      <div className={`note-group-head${_orphan ? " note-group-head--orphan" : ""}`}
           role="button"
           tabIndex={0}
           onClick={handleGroupClick}
           onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); handleGroupClick(); } }}>
        <div className="entity-row__body">
          <div className="entity-row__title">{bookTitle}</div>
          <div className="p p--faint p--sm entity-row__sub">
            <AuthorAvatar src={avatarSrc} name={bookAuthor} size={20} />
            {bookAuthor && <span>{bookAuthor}</span>}
            {headDate && <span>{relativeDate(headDate)}</span>}
            {_orphan && <span className="note-group-deleted">Source deleted</span>}
          </div>
        </div>
        {book?.cover && (
          <div className="note-group-side">
            <img className="note-group-cover" src={book.cover} alt="" loading="lazy" />
          </div>
        )}
        {!detail && rating !== undefined && <div className="note-group-rating">★ {rating.toFixed(1)}</div>}
        {!detail && newestComments.map(c => (
          <p className="note-group-preview" key={c.id}>{c.text.replace(/\s+/g, " ").trim()}</p>
        ))}
        {!detail && items.length > 0 && (
          <span className="note-group-more">{items.length} highlight{items.length === 1 ? "" : "s"} <IconChevron size={12} /></span>
        )}
      </div>
      )}

      {detail && items.length > 0 && <h2 className="det-sec-title">Highlights<sup className="tnum">{items.length}</sup></h2>}

      {!detail ? null : capped ? (
        <ul className="note-stream">{nodes.slice(0, limit).map(renderNodeLi)}</ul>
      ) : groupByChapter ? (
        <div className="note-chapters">
          {chapterBlocks.map((block) => (
            <section className="note-chapter" key={block.key}>
              {block.label && (
                <div className="note-chapter__head">
                  {block.chapter != null && !_orphan ? (
                    <button
                      className="note-chapter__title"
                      onClick={() => openReader(block.book || book, block.chapter as number)}
                    >
                      {block.label}
                    </button>
                  ) : (
                    <span className="note-chapter__title">{block.label}</span>
                  )}
                  {block.latestAt && (
                    <span className="note-chapter__meta">{relativeDate(block.latestAt)}</span>
                  )}
                </div>
              )}
              <ul className="note-stream">{block.nodes.map(renderNodeLi)}</ul>
            </section>
          ))}
        </div>
      ) : (
        <ul className="note-stream">{nodes.map(renderNodeLi)}</ul>
      )}
      {detail && limit > 0 && nodes.length > limit && (
        <button type="button" className="note-show-all" onClick={() => setShowAll(v => !v)}>
          {showAll ? "Show fewer" : `Show all (${nodes.length})`}
        </button>
      )}
    </section>
  );
}

// The inline note editor (one per note being edited).
function NoteEditor({ value, onChange, onCancel, onSave }: {
  value: string
  onChange: (v: string) => void
  onCancel: () => void
  onSave: () => void
}) {
  return (
    <div className="note-edit">
      <textarea
        className="form-textarea note-edit__input"
        value={value}
        onChange={e => onChange(e.target.value)}
        placeholder="Write your thoughts on this highlight…"
        rows={3}
        autoFocus
      />
      <div className="note-edit__actions">
        <ActionBtn onClick={onCancel}>Cancel</ActionBtn>
        <ActionBtn tone="primary" onClick={onSave}>Save</ActionBtn>
      </div>
    </div>
  )
}

function NoteCard({ item, openReader, deleteHighlight, deleteNote, updateHighlightNote }: any) {
  const { book, chapter, _orphan } = item;
  const [lightboxOpen, setLightboxOpen] = React.useState(false);
  useBackLayer(() => setLightboxOpen(false), lightboxOpen);
  // null = not editing; otherwise the in-progress draft text -- same shape
  // as the reader's own useHighlightNotePopup (useSelectionHighlight.tsx),
  // reusing updateHighlightNote rather than a second write path for the
  // same field (Anti-Spaghetti Rule 3).
  const [editingNote, setEditingNote] = React.useState<string | null>(null);
  const variants: Array<{ id: string; note: string }> | undefined = item.noteVariants;
  // Every note of this highlight, oldest first; a plain highlight has one (or none).
  const ownId: string = item.key || item.id;
  const noteList: Array<{ id: string; note: string }> = variants ?? (item.note ? [{ id: ownId, note: item.note }] : []);
  // Which note the inline editor is open on (the id of its record).
  const [editingId, setEditingId] = React.useState<string>(ownId);

  React.useEffect(() => {
    if (!lightboxOpen) return;
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") setLightboxOpen(false);
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [lightboxOpen]);

  function handleDelete() {
    if (item.type === "highlight") deleteHighlight(item.sourceBookId || book.id, chapter, item.key || item.id);
    else if (item.type === "note") deleteNote(item.id);
  }

  // Open at THIS highlight, not the chapter's top: the reader scrolls to its mark (see data/highlightFocus.ts).
  function handleOpen() {
    openReader(book, chapter, { id: ownId, text: item.text, blockIndices: item.blockIndices });
  }

  // Phone: no "..." button. A tap anywhere on the card opens its actions in a bottom sheet (user, 2026-11-30).
  const tapMode = !useIsDesktop();
  const [menuOpen, setMenuOpen] = React.useState(false);

  function onCardTap(e: React.MouseEvent<HTMLElement>) {
    const target = e.target as HTMLElement;
    if (!e.currentTarget.contains(target)) return;                    // a tap in the sheet (a portal) bubbles here too
    if (target.closest("a, textarea, input, .note-edit, .img-lightbox-overlay")) return;
    if (window.getSelection()?.toString()) return;
    setMenuOpen(true);
  }

  function startEditingNote(id: string = noteList[0]?.id ?? ownId) {
    setEditingId(id);
    setEditingNote(noteList.find(n => n.id === id)?.note || "");
  }

  function cancelEditingNote() {
    setEditingNote(null);
  }

  function saveEditingNote() {
    if (editingNote === null) return;
    const trimmed = editingNote.trim();
    updateHighlightNote(item.sourceBookId || book.id, chapter, editingId, trimmed);
    setEditingNote(null);
  }

  // The card's actions: the "..." menu on a wide screen, the bottom sheet on a phone.
  function actions(close: () => void) {
    return (
      <>
        {!_orphan && (
          <button className="dropdown__item" onClick={() => { close(); handleOpen(); }}>
            Open in reader
          </button>
        )}
        {tapMode && item.imageUrl && (
          <button className="dropdown__item" onClick={() => { close(); setLightboxOpen(true); }}>
            View image
          </button>
        )}
        {item.type === "highlight" && noteList.length < 2 && (
          <button className="dropdown__item" onClick={() => { close(); startEditingNote(); }}>
            {noteList.length ? "Edit note" : "Add note"}
          </button>
        )}
        {item.type === "highlight" && noteList.length > 1 && noteList.map((n, i) => (
          <button key={n.id} className="dropdown__item" onClick={() => { close(); startEditingNote(n.id); }}>
            {`Edit note ${i + 1}`}
          </button>
        ))}
        <button className="dropdown__item dropdown__item--danger" onClick={() => { close(); handleDelete(); }}>
          Delete
        </button>
      </>
    );
  }

  return (
    <article className={tapMode ? "note-item note-item--tap" : "note-item"} data-adult={item.book?.adult ? "1" : undefined}
      tabIndex={tapMode ? 0 : undefined}
      onClick={tapMode ? onCardTap : undefined}
      onKeyDown={tapMode ? e => { if (e.key === "Enter" && e.target === e.currentTarget) setMenuOpen(true); } : undefined}>
      {!tapMode && (
        <Popover
          closeOnScroll
          label="More"
          align="end"
          variant="menu"
          className="note-menu"
          renderTrigger={p => (
            <button {...p} className="note-more-btn" aria-label="More">
              <IconMore size={14} />
            </button>
          )}
        >
          {close => actions(close)}
        </Popover>
      )}
      {tapMode && menuOpen && (
        <BottomSheet label="Highlight" onClose={() => setMenuOpen(false)}>
          <div className="note-sheet">{actions(() => setMenuOpen(false))}</div>
        </BottomSheet>
      )}

      {item.imageUrl && (
        <button className="note-img-btn" onClick={tapMode ? undefined : () => setLightboxOpen(true)}
          aria-label={tapMode ? "Image actions" : "View image"}>
          <NoteThumb className="note-img" src={item.imageUrl} />
        </button>
      )}
      {item.text && <blockquote className="p note-quote">{richHighlightQuote(item)}</blockquote>}
      {(editingNote !== null || noteList.length > 0) && (
        <div className="note-memo-wrap">
          {noteList.length === 0 && editingNote !== null && (
            <NoteEditor value={editingNote} onChange={setEditingNote} onCancel={cancelEditingNote} onSave={saveEditingNote} />
          )}
          {noteList.map(n => (
            editingNote !== null && editingId === n.id
              ? <NoteEditor key={n.id} value={editingNote} onChange={setEditingNote} onCancel={cancelEditingNote} onSave={saveEditingNote} />
              : <p key={n.id} className="p p--soft p--sm memo-box note-memo">{n.note}</p>
          ))}
        </div>
      )}

      {lightboxOpen && (
        <div className="img-lightbox-overlay" onClick={() => setLightboxOpen(false)}>
          <NoteLargeMedia item={item} />
          <button className="img-lightbox-close" onClick={() => setLightboxOpen(false)} aria-label="Close">
            <IconClose size={18} />
          </button>
        </div>
      )}
    </article>
  );
}

const INDEX_FOLDED_KEY = "bookchive.notesIndexFolded";
const groupAnchor = (bookId: string) => `note-group-${String(bookId).replace(/[^\w-]/g, "_")}`;

// The books of the page as a contents list. Wide screen: a column left of the notes that stays in view and scrolls on its own.
// Phone: none. The book in view is marked through an IntersectionObserver.
function NotesIndex({ groups }: { groups: Group[] }) {
  const isDesktop = useIsDesktop();
  const ref = React.useRef<HTMLElement>(null);
  const [active, setActive] = React.useState("");
  // the column can be folded away to a narrow strip (kept across visits)
  const [collapsed, setCollapsed] = React.useState(() => { try { return localStorage.getItem(INDEX_FOLDED_KEY) === "1"; } catch { return false; } });
  const fold = () => setCollapsed(c => { try { localStorage.setItem(INDEX_FOLDED_KEY, c ? "0" : "1"); } catch { /* not kept */ } return !c; });
  const ids = groups.map(g => groupAnchor(g.bookId));
  const idsKey = ids.join("|");

  React.useEffect(() => {
    const seen = new Map<string, boolean>();
    const watch = new IntersectionObserver(entries => {
      for (const e of entries) seen.set(e.target.id, e.isIntersecting);
      const first = ids.find(id => seen.get(id));      // the topmost book that crosses the band under the header
      if (first) setActive(first);
    }, { rootMargin: "-120px 0px -65% 0px" });
    ids.forEach(id => { const el = document.getElementById(id); if (el) watch.observe(el); });
    return () => watch.disconnect();
  }, [idsKey]);

  // keep the marked item inside the column's own scroll (the column scrolls, the page does not move)
  React.useEffect(() => {
    const nav = ref.current;
    const item = nav?.querySelector<HTMLElement>("[aria-current=true]");
    if (!nav || !item) return;
    nav.scrollTo({ top: item.offsetTop - nav.clientHeight / 2 + item.offsetHeight / 2, behavior: "smooth" });
  }, [active]);

  if (groups.length < 2) return null;
  const jump = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

  if (isDesktop) {
    return (
      <nav className={`notes-index${collapsed ? " is-collapsed" : ""}`} ref={ref} aria-label="Books">
        <button type="button" className="icon-btn icon-btn--sm notes-index__fold" aria-expanded={!collapsed}
          aria-label={collapsed ? "Show book list" : "Hide book list"} title={collapsed ? "Show book list" : "Hide book list"} onClick={fold}>
          <IconPanelLeft size={16} />
        </button>
        {!collapsed && groups.map((g, i) => (
          <button key={g.bookId} type="button" className="notes-index__item"
            aria-current={active === ids[i] ? "true" : undefined} onClick={() => jump(ids[i])}>
            <span className="notes-index__title">{g.bookTitle}</span>
            <span className="notes-index__count tnum">{g.items.length}</span>
          </button>
        ))}
      </nav>
    );
  }

  return null;                  // a phone has no book list: the page is the list
}

function NotesScreen({ books, highlights, notes, ratings = {}, openReader, deleteHighlight, deleteNote, updateHighlightNote, openBook, hydrateBook, loading = false }: any) {
  const [sort, setSort] = React.useState<"recent" | "rating">("recent");
  const [kind, setKind] = React.useState<string>("All");

  // Library still loading and no books yet -> every _findBook() below would
  // return orphan:true and each group would wrongly show "원본 삭제됨". Show
  // a loading state instead, same as the Library/Home screen. Once books
  // arrive (or on a manual refresh where books persist) this is false.
  const booksLoading = loading && (books?.length ?? 0) === 0;

  const allItems = buildItems(highlights, notes, books);

  // richHighlightQuote() (above) only recovers bold/italic when the book's
  // chapters are already cached in memory (opened this session). Fetch each
  // book that has a highlight worth upgrading -- as long as it isn't already
  // cached or orphaned (source book deleted, fetch would just 404) -- so
  // formatting shows up without requiring the reader to have been opened
  // first. `hydratedBookIds` dedupes across renders/effect re-runs; no
  // loading-state UI here on purpose -- hydrateBook() updates the shared
  // `books` state in the parent, which flows back down as a fresh prop, and
  // richHighlightQuote already degrades to plain text until then.
  const hydratedBookIds = React.useRef<Set<string>>(new Set());
  React.useEffect(() => {
    if (!hydrateBook) return;
    const requested = new Set<string>();
    for (const item of allItems) {
      if (item.type !== "highlight" || item._orphan) continue;
      const bid = item.sourceBookId;
      if (!bid || requested.has(bid) || hydratedBookIds.current.has(bid)) continue;
      if (item.book?.chapters?.length) continue;
      requested.add(bid);
      hydratedBookIds.current.add(bid);
      hydrateBook(item.book).catch(() => {});
    }
  }, [books, highlights, notes, hydrateBook]);

  // An "orphaned" item's own sourceBookId may just have been absorbed into
  // another book's canonical during a series merge, not actually deleted --
  // GET /api/book?id=<old id> (api/books.py::reader_book()) now transparently
  // resolves that case server-side via core.book_metadata.resolve_file_id_
  // and_chapter(), which also returns the exact chapter index (as
  // data.book.resolvedChapter) when the merge recorded it -- groupByBook()
  // reads that off the resolved book below to open "원문 읽기" at the right
  // chapter instead of always chapter 0. resolvingBookIds dedupes in-flight/
  // failed lookups across renders so a genuinely-gone id (real 404) isn't
  // retried on every render forever.
  const [resolvedBooks, setResolvedBooks] = React.useState<Record<string, any>>({});
  const resolvingBookIds = React.useRef<Set<string>>(new Set());
  React.useEffect(() => {
    for (const item of allItems) {
      const bid = item.sourceBookId;
      if (!item._orphan || !bid) continue;
      if (resolvedBooks[bid] || resolvingBookIds.current.has(bid)) continue;
      resolvingBookIds.current.add(bid);
      if (isKnownMissing(bid)) continue;
      // Passing the highlight's own saved text lets the server fall back to
      // an exact full-text-index search when there's no absorption record
      // at all (a merge predating identity tracking, or a non-merge
      // deletion/move) -- resolves only on a unique match, see
      // apiFetchBookDetail()'s own docstring.
      apiFetchBookDetail(bid, item.text)
        .then(({ data }) => {
          // the single-book answer names the series too: without it a not-yet-loaded volume would be its own entry
          if (data?.book) setResolvedBooks(prev => ({ ...prev, [bid]: {
            ...data.book,
            seriesId: data.book.seriesId || data.series?.id || "",
            seriesTitle: data.book.seriesTitle || data.series?.title || "",
          } }));
        })
        .catch(err => { if (err?.notFound) markMissing(bid); /* offline / server error: stays orphaned, asked again next visit */ });
    }
  }, [books, highlights, notes]);

  // The same kinds as the Library's tabs (All / Thread / Text / Images / Marked), by the kind of the book each card is for
  const kindOf = (g: Group) => kind === "starred" ? !!g.book?.starred : !!g.book && contentCategoryOf(g.book) === kind;
  const groups = sortGroups(groupByBook(allItems, books, resolvedBooks), sort, ratings).filter(g => kind === "All" || kindOf(g));

  const sortLabel = sort === "recent" ? "Recent" : "Rating";

  // Icon-only trigger (shared .icon-btn primitive), matching the Library
  // toolbar's sort control; the menu is <Popover variant="menu"> so it
  // owns anchor + light-dismiss instead of a hand-rolled sortOpen/useEffect.
  const sortActions = (
    <Popover
      closeOnScroll
      label="Sort"
      align="end"
      variant="menu"
      renderTrigger={p => (
        <button {...p} className="icon-btn icon-btn--sm notes-sort-btn"
          aria-label={`Sort: ${sortLabel}`} title={sortLabel}>
          <IconSort size={16} /><span>{sortLabel}</span>
        </button>
      )}
    >
      {close => (["recent", "rating"] as const).map(s => (
        <button key={s}
          className={`dropdown__item dropdown__item--check${sort === s ? " is-on" : ""}`}
          onClick={() => { setSort(s); close(); }}>
          <span>{s === "recent" ? "Recent" : "Rating"}</span>
          {sort === s && <IconCheck size={13} />}
        </button>
      ))}
    </Popover>
  );

  return (
    <div className="screen notes-screen">
      <div className="notes-toolbar">
        <div className="notes-filter" role="tablist" aria-label="Kind">
          {LIBRARY_KINDS.map(k => (
            <button key={k.id} type="button" role="tab" aria-selected={kind === k.id} className={`notes-filter__btn${kind === k.id ? " is-on" : ""}`}
              onClick={() => setKind(k.id)}>{k.en}</button>
          ))}
        </div>
        {sortActions}
      </div>

      {booksLoading ? (
        <LoadingPrimitive />
      ) : groups.length === 0 ? (
        <div className="empty-state">
          <p className="p p--faint">No items yet. Highlight a passage in the reader and it shows up here.</p>
        </div>
      ) : (
        <div className="notes-list">
          {groups.map(group => (
            <BookGroup key={group.bookId} books={books} group={group} anchorId={groupAnchor(group.bookId)} ratings={ratings}
              onOpen={() => openBook?.(group.book)}
              openReader={openReader} deleteHighlight={deleteHighlight} deleteNote={deleteNote}
              updateHighlightNote={updateHighlightNote} />
          ))}
        </div>
      )}
    </div>
  );
}

// The highlights of one book (or all files of its series) for the book's page: every one when `limit` is 0, else the first few
// and the rest behind "Show all".
export function BookHighlights({ book, books, highlights, notes, openReader, deleteHighlight, deleteNote, updateHighlightNote, hydrateBook, limit = 0 }: any) {
  const ids = React.useMemo(() => new Set<string>([book.id, ...(books || []).filter((b: any) => book.seriesId && b.seriesId === book.seriesId).map((b: any) => b.id)]),
    [book.id, book.seriesId, books]);
  const items = React.useMemo(() => buildItems(highlights || {}, notes || [], books || []).filter(i => ids.has(i.sourceBookId)),
    [highlights, notes, books, ids]);
  // the quotes recover bold / italic only from loaded chapters: load the ones that have a highlight
  const asked = React.useRef<Set<string>>(new Set());
  React.useEffect(() => {
    if (!hydrateBook) return;
    for (const item of items) {
      const bid = item.sourceBookId;
      if (item.type !== "highlight" || item._orphan || !bid || asked.current.has(bid) || item.book?.chapters?.length) continue;
      asked.current.add(bid);
      hydrateBook(item.book).catch(() => {});
    }
  }, [items, hydrateBook]);
  // ONE group for the whole page: groupByBook would make one per file of a series, and each would bring its own heading and divider
  const group = React.useMemo(() => ({
    bookId: book.id, book, bookTitle: book.title || "", bookAuthor: book.author || "", items, _orphan: false,
  }), [book, items]);
  if (!items.length) return null;
  return (
    <BookGroup detail limit={limit} books={books} group={group}
      openReader={openReader} deleteHighlight={deleteHighlight} deleteNote={deleteNote} updateHighlightNote={updateHighlightNote} />
  );
}

export { NotesScreen, NoteCard }
