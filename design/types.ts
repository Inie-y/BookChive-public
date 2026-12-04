import type { BookSpots } from "./data/readPosition";
/** One comment of a series (server/core/comments.py). */
export interface BookComment {
  id: string;
  text: string;
  createdAt: string;
}

export interface Book {
  id: string;
  fileName: string;
  title: string;
  author: string;
  chapterCount: number;
  /** Per-work unit detected by the backend (화/권/부/장/편); "" = show a bare number. */
  chapterUnit?: string;
  tags: string[];
  adult: boolean;
  charCount: number;
  imageCount: number;
  contentKind: "text" | "image" | "thread" | "mixed";
  starred: boolean;
  rating: number;
  /** The series' comments (한줄평), oldest first; the same list on every file of a series. Absent when there are none. */
  comments?: BookComment[];
  views: number;
  addedAt: string;
  /** When the ORIGINAL post was written (unix seconds string or ISO), from the source; "" when the crawl never captured it. Shown as "Written" on the detail page. */
  publishedAt?: string;
  lastRead: string | null;
  progress: number;
  cover: string;
  /** cover the user set for the whole series; only series-level screens use it, a work keeps `cover` */
  seriesCover?: string;
  /** a picture inside the book, for a book with no cover (Continue banner fallback) */
  bodyImage?: string;
  blurb: string;
  chapters: BookChapter[] | null;
  sourceStatus: string;
  sourceStatusMsg: string;
  sourceType: string;
  sourceUrl: string;
  content_type: string;
  displayName: string;
  authorAvatar: string;
  imageBase: string;
  modified: number;
  firstAddedAt?: number;
  fandom: string;
  pairing: string[];
  series_title?: string;
  series_name?: string;
  subtitle?: string;
  author_handle?: string;
  author_url?: string;
  author_bio?: string;
  stats?: Record<string, number>;
  excerpt?: string;
  previewImages?: string[];
  galleryName?: string;
  chapterChars?: number[];
  chapterImages?: number[];
  chapterAdult?: boolean[];
  tweetCount?: number;
  /** core.series_registry membership for this book, from mobile_reader's
   * load_book_detail() -- null when the book isn't registered in any series
   * (including series of 1, which the backend deliberately doesn't surface).
   * Only populated on the single-book detail fetch (apiFetchBookDetail). */
  series?: BookSeriesMembership | null;
  /** Total members (including this book) in this book's series_registry
   * group, from api/library_cache.py's per-row series_summary_for_file() --
   * 0 when not registered in any series. Populated on the LIST endpoint
   * (apiFetchLibrary), unlike `series` above -- a lightweight count instead
   * of full member data, since a list page can have hundreds of rows. Drives
   * the "외 N편" badge on FeedCard. */
  seriesCount?: number;
  /** Sum of every series member's own `views`, from the same per-row
   * series_summary_for_file() call as seriesCount above -- 0 when not in a
   * series (mirrors seriesCount's own default). A card representing a
   * series shows this instead of the representative member's own `views`,
   * since the card stands for the whole series (2026-08-27 ask: a
   * popular multi-part work looked under-valued showing only chapter 1's
   * count). */
  seriesViewCount?: number;
  /** The series_registry id itself (e.g. "postype:1"), from the same
   * per-row series_summary_for_file() call as seriesCount/seriesViewCount --
   * "" when not in a series. Used to fetch /api/series/detail?id=... on
   * demand when a Library Series-card's expandable panel is opened
   * (2026-08-27), instead of carrying full episode data on every row. */
  seriesId?: string;
  /** The series' own title (what the user typed when renaming it in the registry), persisted by
   * core/library_index.py::_apply_series_fields; "" when it has no real title. The Library's series card shows it
   * instead of the representative book's title. */
  seriesTitle?: string;
  /** 0-based position of this volume inside its series (persisted by
   * core/library_index.py::_apply_series_fields), -1 when not in one. The
   * reader orders prev/next volumes from this plus seriesId. */
  seriesOrder?: number;
  /** True when this entity still carries a live consolidated.flag (the OLD
   * physical-merge marker, "Retire physical series merging" TODO), from
   * core/library_index.py's _counts_and_flags_fields(). BRIDGE field --
   * powers FeedCard's temporary "외 N편"-equivalent badge for
   * entries not yet migrated onto series_registry (chapterCount - 1
   * instead of seriesCount - 1). Delete this field, the badge branch that
   * reads it, and this comment together once every consolidated.flag
   * entry has been migrated. */
  consolidated?: boolean;
  /** What the USER made on this copy (Admin Dupes list only, from GET /api/dupes/books): highlights, notes, bookmarks, star
   * rating (0 = none) and whether it has a one-line comment. */
  userData?: UserDataCounts;
}

export interface UserDataCounts {
  highlights: number;
  notes: number;
  bookmarks: number;
  rating: number;
  memo: boolean;
}

export interface BookSeriesMember {
  file_id: string;
  chapter_count: number;
  published_at: string;
}

export interface BookSeriesMembership {
  id: string;
  title: string;
  members: BookSeriesMember[];
}

// ── Block-level body format ───────────────────────────────────────────────────

/** An inline node: plain string, styled span, or hyperlink. */
export type Inline =
  | string
  | { text: string; b?: true; i?: true; u?: true; s?: true; sup?: true; sub?: true; color?: 'muted' | 'gray' }
  | { url: string; text?: string }

export type BodyBlock =
  | { type: 'gap' }
  | { type: 'hr'; style?: 'dashed' | 'solid' }
  | { type: 'locked' }
  | { type: 'comment'; header: Inline[]; blocks: BodyBlock[] }
  | { type: 'image'; url: string }
  | { type: 'video'; src: string; poster?: string }
  | { type: 'gallery'; urls: string[] }
  | { type: 'yt'; videoId: string; url: string }
  | { type: 'soundcloud'; url: string; embed_url?: string; height?: number }
  | { type: 'para'; align?: 'center' | 'right' | 'justify'; font_category?: 'serif' | 'sans-serif' | 'monospace' | 'display'; inlines: Inline[] }
  | { type: 'box'; blocks: BodyBlock[] }
  | { type: 'callout'; blocks: BodyBlock[] }
  | { type: 'pullquote'; blocks: BodyBlock[] }
  | { type: 'spoiler'; title: string; blocks: BodyBlock[] }
  | { type: 'bubble'; dir: 'left' | 'right'; inlines: Inline[] }
  | { type: 'replies'; items: { depth: number; inlines: Inline[] }[] }

// ─────────────────────────────────────────────────────────────────────────────

export interface BookChapter {
  /** The text as written, when `body` is a translation of it (X threads). */
  original?: string;
  index: number;
  title: string;
  body: string;
  blocks?: BodyBlock[];
  adult: boolean;
}

export interface RecentRead {
  id: string;
  book_id: string;
  chapter_id: string;
  chapter: number;
  title: string;
  author: string;
  chapter_title: string;
  progress: number;
  last_read_at: string;
  preview: string;
  /** The paragraphs last read and last heard (data/readPosition.ts). */
  spots?: BookSpots;
}
