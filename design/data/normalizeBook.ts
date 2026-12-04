/**
 * normalizeBook.ts -- one server row -> one Book. The list kept on the device holds what this returns, and is thrown away
 * only when this file or comments.ts changes (vite.config.ts hashes them).
 */
import type { Book } from "../types"
import { normalizeComments } from "./comments"

// ── Data normalization ────────────────────────────────────────────────────────

function _normalizeViews(f: any, stats: any): number {
  const raw = f.views ?? f.viewCount ?? f.view_count ?? f.hitCount ?? stats.views ?? stats.view_count ?? stats.hit_count ?? 0;
  if (typeof raw === "string") {
    const parsed = Number(raw.replace(/[^\d.-]/g, ""));
    return Number.isFinite(parsed) ? parsed : 0;
  }
  const parsed = Number(raw || 0);
  return Number.isFinite(parsed) ? parsed : 0;
}

function _normalizeModifiedSeconds(f: any): number {
  const raw = Number(f.modified || 0);
  if (!Number.isFinite(raw) || raw <= 0) return 0;
  return raw > 10_000_000_000 ? Math.floor(raw / 1_000_000_000) : raw;
}

// Prefer firstAddedAt (ms epoch, stable across rebuild/merge/split) over
// `modified` (mtime -- changes on every rebuild, so a merged/split book
// would otherwise always show "added today"). Fall back to `modified`
// only for the rare case firstAddedAt hasn't been backfilled yet.
function _normalizeAddedAt(f: any, modifiedSeconds: number): string {
  const firstAddedMs = Number(f.firstAddedAt) || 0;
  if (firstAddedMs) {
    const d = new Date(firstAddedMs);
    if (!Number.isNaN(d.getTime())) return d.toISOString().slice(0, 10);
  }
  if (!modifiedSeconds) return "";
  const d = new Date(modifiedSeconds * 1000);
  return Number.isNaN(d.getTime()) ? "" : d.toISOString().slice(0, 10);
}

function _normalizeIdentity(f: any): Pick<Book, "id" | "fileName" | "title" | "author" | "subtitle"> {
  return {
    id: f.id || f.name,
    fileName: f.fileName || f.name,
    title: f.title || f.name,
    author: f.author || "Unknown",
    subtitle: f.subtitle || "",
  };
}

function _normalizeContentMeta(
  f: any
): Pick<Book, "chapterCount" | "chapterUnit" | "publishedAt" | "tags" | "adult" | "charCount" | "imageCount" | "contentKind" | "starred" | "rating" | "comments" | "seriesCount" | "seriesViewCount" | "seriesId" | "seriesTitle" | "seriesOrder" | "consolidated"> {
  return {
    chapterCount: f.chapterCount || f.progress?.total || 1,
    chapterUnit: typeof f.chapterUnit === "string" ? f.chapterUnit : "",
    publishedAt: f.publishedAt ? String(f.publishedAt) : "",
    tags: f.tags || [],
    adult: Boolean(f.adult),
    charCount: f.charCount || 0,
    imageCount: f.imageCount || 0,
    contentKind: f.contentKind || (f.imageCount > 0 && (f.charCount || 0) <= f.imageCount * 220 ? "image" : "text"),
    starred: Boolean(f.starred || f.bookmarked),
    rating: Math.max(0, Math.min(5, Math.round(Number(f.rating || f.userRating || 0) * 2) / 2)),
    comments: normalizeComments(f.comments),
    seriesCount: f.seriesCount || 0,
    seriesViewCount: f.seriesViewCount || 0,
    seriesId: f.seriesId || "",
    seriesTitle: f.seriesTitle || "",
    seriesOrder: typeof f.seriesOrder === "number" ? f.seriesOrder : -1,
    consolidated: Boolean(f.consolidated),
  };
}

function _normalizeSourceMeta(
  f: any
): Pick<Book, "sourceStatus" | "sourceStatusMsg" | "sourceType" | "sourceUrl" | "content_type" | "cover" | "seriesCover" | "bodyImage" | "imageBase"> {
  return {
    sourceStatus: f.sourceStatus || "",
    sourceStatusMsg: f.sourceStatusMsg || "",
    sourceType: f.sourceType || f.source_type || "",
    sourceUrl: f.sourceUrl || f.source_url || "",
    content_type: f.content_type || "",
    cover: f.cover || f.coverImage || f.cover_url || "",
    seriesCover: f.seriesCover || "",
    bodyImage: f.bodyImage || "",
    imageBase: f.imageBase || "",
  };
}

function _normalizeAuthorMeta(
  f: any
): Pick<Book, "displayName" | "authorAvatar" | "author_handle" | "author_url" | "author_bio"> {
  return {
    displayName: f.displayName || f.display_name || "",
    authorAvatar: f.authorAvatar || f.author_avatar || "",
    author_handle: f.author_handle || f.authorHandle || "",
    author_url: f.author_url || f.authorUrl || "",
    author_bio: f.author_bio || "",
  };
}

function _normalizeFandomMeta(f: any): Pick<Book, "fandom" | "pairing" | "series_title" | "series_name"> {
  return {
    fandom: f.fandom || "",
    pairing: Array.isArray(f.pairing) ? f.pairing : [],
    series_title: f.series_title || f.seriesTitle || "",
    series_name: f.series_name || "",
  };
}

function _normalizeMediaMeta(
  f: any,
  stats: any
): Pick<Book, "stats" | "excerpt" | "previewImages" | "galleryName" | "chapterChars" | "chapterImages" | "chapterAdult" | "tweetCount"> {
  return {
    stats,
    excerpt: f.excerpt || "",
    previewImages: Array.isArray(f.previewImages) ? f.previewImages : [],
    galleryName: f.gallery_name || f.galleryName || "",
    chapterChars: f.chapterChars || [],
    chapterImages: f.chapterImages || [],
    chapterAdult: f.chapterAdult || [],
    tweetCount: f.tweetCount,
  };
}

export function normalizeBook(f: any): Book {
  const stats = f.stats || {};
  const views = _normalizeViews(f, stats);
  const modifiedSeconds = _normalizeModifiedSeconds(f);
  const addedAt = _normalizeAddedAt(f, modifiedSeconds);
  return {
    ..._normalizeIdentity(f),
    ..._normalizeContentMeta(f),
    ..._normalizeSourceMeta(f),
    ..._normalizeAuthorMeta(f),
    ..._normalizeFandomMeta(f),
    ..._normalizeMediaMeta(f, stats),
    views,
    addedAt,
    // Never derived here: lastRead comes from the recent-reads list (app.tsx overlays it)
    // or updateReadProgress(). The server's `current` book used to be stamped with TODAY
    // on every refresh -- a false "last opened" for whatever was open days ago elsewhere.
    lastRead: null,
    progress: f.progress?.pct || 0,
    blurb: "",
    chapters: null,
    modified: modifiedSeconds,
    firstAddedAt: Number(f.firstAddedAt) || 0,
  };
}
