// Pure helpers shared across hooks and components.

import type { Book, RecentRead } from "./types";
import { spotsOf } from "./data/readPosition";

// ---------- book title helpers ----------

type BookTitleLike = { title?: string; series_title?: string };

function _stripAdultLabel(s: string): string {
  return s.replace(/^\s*(?:\[[^\]]*(?:19|성인)[^\]]*\]|\((?:19|성인)\)|19금|R19|R18|🔞)\s*/i, "").trim();
}

/** Canonical display title: series_title takes priority over title, adult prefix stripped. */
export function displayTitle(book: BookTitleLike | null | undefined): string {
  return _stripAdultLabel(String(book?.series_title || book?.title || ""));
}

export const uid = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;

// ---------- tag input parsing ----------

/** Comma-separated tag/pairing input -> trimmed, non-empty parts.
 * Was copied inline (`raw.split(",").map(t => t.trim()).filter(Boolean)`)
 * into StagedImport.tsx (x3), BookDetailScreen.tsx, and BookPanel.tsx --
 * import this instead of redefining it (devlogs/TODO.md [Dup]). */
export function parseTagsInput(raw: string): string[] {
  return raw.split(",").map((t) => t.trim()).filter(Boolean);
}

/** "19" (adult rating) always sorts first; everything else keeps its
 * original relative order. Data convention, not just styling -- see
 * design/DESIGN-primitives.md's .tag--adult note. */
export function sortTagsAdultFirst(tags: string[]): string[] {
  const adult = tags.filter((t) => t === "19");
  const rest = tags.filter((t) => t !== "19");
  return [...adult, ...rest];
}

/** "YYYY. M. D." — compact absolute date used in feed-style list rows. */
export function formatDateCompact(dateStr: string): string {
  if (!dateStr) return '';
  try {
    const d = new Date(dateStr);
    if (isNaN(d.getTime())) return '';
    return `${d.getFullYear()}. ${d.getMonth() + 1}. ${d.getDate()}.`;
  } catch {
    return '';
  }
}

/** Original-post date for the detail page's "Written" row. Accepts what the
 * crawlers actually store: unix seconds as a number or numeric string (the
 * Postype API's publishedAt), unix milliseconds, or an ISO date string.
 * Returns "YYYY.MM.DD" in local time, or "" when missing or unparseable so the
 * caller can show its own placeholder. */
export function formatWrittenDate(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "";
  const raw = typeof value === "string" ? value.trim() : value;
  let ms = NaN;
  if (typeof raw === "number" || /^\d+(\.\d+)?$/.test(raw)) {
    const n = Number(raw);
    if (!(n > 0)) return "";
    ms = n < 1e11 ? n * 1000 : n;
  } else {
    ms = Date.parse(raw);
  }
  if (!Number.isFinite(ms)) return "";
  const d = new Date(ms);
  const pad = (x: number) => String(x).padStart(2, "0");
  return `${d.getFullYear()}.${pad(d.getMonth() + 1)}.${pad(d.getDate())}`;
}

/** The date a feed card shows: the day the ORIGINAL post was uploaded ("YYYY. M. D."), else the day it was saved here. */
export function formatPostDateCompact(book: { publishedAt?: string; addedAt?: string }): string {
  const written = formatWrittenDate(book.publishedAt);
  if (written) {
    const [y, m, d] = written.split(".");
    return `${Number(y)}. ${Number(m)}. ${Number(d)}.`;
  }
  return formatDateCompact(book.addedAt || "");
}

/** Large-count abbreviation for view-style counters (design/DESIGN-primitives.md
 * "Number formatting convention"): 0-999 plain, 1,000-999,999 as "K" (1 decimal,
 * trailing ".0" dropped), 1,000,000+ as "M" (same rule). Not the same convention
 * as MergePanel.tsx's fmtChars() (Korean 만-unit, char counts) -- unrelated. */
export function formatViewCount(n: number): string {
  const v = Math.max(0, Math.trunc(n || 0));
  if (v < 1000) return String(v);
  const trim = (x: number) => x.toFixed(1).replace(/\.0$/, '');
  // Round at the K scale before picking a unit -- a value like 999,950 would
  // otherwise format as "1000.0K" (rounds up past the K range) instead of
  // correctly bumping to "1M".
  if (v < 999_950) return `${trim(v / 1_000)}K`;
  return `${trim(v / 1_000_000)}M`;
}

/** The view count that represents a book's popularity. For a series row
 * (seriesCount > 0) that's the whole series' aggregate (seriesViewCount) --
 * the row stands for the series, not just its representative member's
 * chapter-1 count; otherwise the book's own `views`. Single source for the
 * number the FeedCard and the library
 * "인기순" sort comparator all use -- see design/components/LibraryCards.tsx
 * history (2026-08-27 series-aggregate ask, 2026-09-04 de-dup) and the
 * 2026-09-04 popular-sort mismatch fix (sort used raw `views`, card showed
 * seriesViewCount -> a big series sorted near the bottom). */
export function displayedViewCount(book: any): number {
  return book.seriesCount > 0 ? (book.seriesViewCount || 0) : (book.views || 0);
}

export function relativeDate(iso: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  const sec = Math.floor((Date.now() - d.getTime()) / 1000);
  if (sec < 60) return "방금";
  if (sec < 3600) return `${Math.floor(sec / 60)}분 전`;
  if (sec < 86400) return `${Math.floor(sec / 3600)}시간 전`;
  if (sec < 86400 * 30) return `${Math.floor(sec / 86400)}일 전`;
  if (sec < 86400 * 365) return `${Math.floor(sec / (86400 * 30))}달 전`;
  return `${Math.floor(sec / (86400 * 365))}년 전`;
}

export function progressFromRead(bookId: string, chapterCount: number, readChapters: Set<string>): number {
  const count = [...readChapters].filter(k => k.startsWith(bookId + "::")).length;
  return chapterCount ? Math.min(1, count / chapterCount) : 0;
}

// Cut by code points: .slice() can halve an emoji / math-letter pair, and a lone surrogate cannot be written as UTF-8 on the PC.
export function clipChars(text: string, max: number): string {
  return Array.from(text).slice(0, max).join("");
}

function previewText(text: string): string {
  return clipChars(String(text || "").replace(/\s+/g, " ").trim(), 120);
}

// ---------- recent-reads localStorage ----------

const RECENT_READS_KEY = "bc_recent_reads";

export function normalizeRecentReads(value: unknown): RecentRead[] {
  return Array.isArray(value)
    ? (value as RecentRead[]).filter(x => x && x.book_id).slice(0, 20)
    : [];
}

export function loadRecentReads(): RecentRead[] {
  try {
    return normalizeRecentReads(JSON.parse(localStorage.getItem(RECENT_READS_KEY) || "[]"));
  } catch {
    return [];
  }
}

export function saveRecentReads(items: RecentRead[]): void {
  try {
    localStorage.setItem(RECENT_READS_KEY, JSON.stringify(normalizeRecentReads(items)));
  } catch {}
}

export function recentReadEntry(book: Book, chapterIndex: number): RecentRead | null {
  if (!book?.id) return null;
  const idx = Math.max(0, Number(chapterIndex) || 0);
  const chapter = book.chapters?.[idx];
  const total = Math.max(1, Number(book.chapterCount || book.chapters?.length || 1));
  return {
    id: `${book.id}::${idx}`,
    book_id: book.id,
    // BookChapter has no `id` field (confirmed: the backend never emits one
    // per chapter either) -- this was always just String(idx) in practice.
    chapter_id: String(idx),
    chapter: idx,
    title: book.title || book.fileName || book.id,
    author: book.author || "Unknown",
    chapter_title: chapter?.title || "",
    progress: Math.min(1, (idx + 1) / total),
    last_read_at: new Date().toISOString(),
    preview: previewText(chapter?.body || ""),
    spots: spotsOf(book.id),      // the entry replaces the stored one: it carries the places along
  };
}

export function mergeRecentRead(prev: RecentRead[], entry: RecentRead | null): RecentRead[] {
  if (!entry) return normalizeRecentReads(prev);
  return [entry, ...normalizeRecentReads(prev).filter(x => x.book_id !== entry.book_id)].slice(0, 12);
}

const lastReadMs = (e: { last_read_at?: string } | null | undefined): number =>
  Date.parse(e?.last_read_at || "") || 0;

// Union of two recent-read lists: one entry per book (the newest `last_read_at`
// wins, with its fields), newest first, capped at 20. Used wherever a list from
// the server meets this device's own -- replacing one with the other loses
// whichever side was older (see useLibrary.refreshLibrary).
export function mergeRecentReadLists(a: RecentRead[], b: RecentRead[]): RecentRead[] {
  const newest = new Map<string, RecentRead>();
  for (const e of [...normalizeRecentReads(a), ...normalizeRecentReads(b)]) {
    const cur = newest.get(e.book_id);
    if (!cur || lastReadMs(e) > lastReadMs(cur)) newest.set(e.book_id, e);
  }
  return [...newest.values()].sort((x, y) => lastReadMs(y) - lastReadMs(x)).slice(0, 20);
}

export function flattenReaderState(state: any, _books: any[]): {
  read: Set<string>;
  highlights: Record<string, any[]>;
  notes: any[];
} {
  const read = new Set<string>();
  for (const [bookId, chapters] of Object.entries(state.readChapters || {})) {
    if (Array.isArray(chapters)) (chapters as number[]).forEach(i => read.add(`${bookId}::${i}`));
  }
  const highlights: Record<string, any[]> = {};
  const notes: any[] = [];
  for (const [bookId, data] of Object.entries(state.annotations || {})) {
    const d = data as any;
    (d.highlights || []).forEach((h: any) => {
      const key = `${bookId}::${h.chapter || 0}`;
      highlights[key] = [...(highlights[key] || []), h];
    });
    (d.notes || []).forEach((n: any) => notes.push({ ...n, bookId, chapter: n.chapter || 0 }));
  }
  return { read, highlights, notes };
}
