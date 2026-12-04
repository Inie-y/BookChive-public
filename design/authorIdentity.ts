// Who is "the same author": one policy for every author-grouping caller.
//
// Identity used to be the display-name string alone, so unrelated authors who
// share a name (e.g. several people called "ㅇㅇ") were merged into one author
// page and one "other works" list (bug 2026-10-12). The key prefers a real
// identifier and keeps unidentified books in their own per-name bucket
// instead of guessing a merge.
//
// Mirrors server/core/author_identity.py; both run against
// tests/fixtures/author_identity_cases.json so they cannot drift.

type AuthorFields = {
  author?: string
  author_url?: string
  authorUrl?: string
  author_handle?: string
  authorHandle?: string
  source_type?: string
  sourceType?: string
}

const text = (v: unknown): string => String(v ?? "").trim()

function profileUrl(b: AuthorFields): string {
  return text(b.author_url || b.authorUrl).toLowerCase().replace(/\/+$/, "")
}

function handle(b: AuthorFields): string {
  return text(b.author_handle || b.authorHandle).replace(/^@+/, "").toLowerCase()
}

// "The author is not known": the placeholders a crawl or an import leaves (mirrors core/schema.py UNKNOWN_AUTHOR_VALUES,
// both checked against tests/fixtures/unknown_authors.json). Such a work is never suggested for a series on the
// server, and the Dupes tab lets it meet a twin whose author is known.
const UNKNOWN_AUTHORS: ReadonlySet<string> = new Set(["", "unknown", "작가미상", "알 수 없음"])
export function isUnknownAuthor(author: unknown): boolean {
  return UNKNOWN_AUTHORS.has(text(author).toLowerCase())
}

export function isIdentifiedAuthor(b: AuthorFields): boolean {
  return Boolean(profileUrl(b) || handle(b))
}

// Equal keys <=> same author. Profile url, else platform + handle, else the
// display name (the "unlinked" bucket, never merged with an identified author).
export function authorKeyOf(b: AuthorFields): string {
  const url = profileUrl(b)
  if (url) return `url:${url}`
  const h = handle(b)
  if (h) return `handle:${text(b.source_type || b.sourceType).toLowerCase()}:${h}`
  return `name:${text(b.author).toLowerCase()}`
}

// "@exampleauthor" for an identified author (handle, else the last path segment
// of the profile url), "" for an unlinked one. Shown next to a shared name so
// two people called the same thing can be told apart.
export function authorHandleLabel(b: AuthorFields): string {
  const h = text(b.author_handle || b.authorHandle).replace(/^@+/, "")
  if (h) return `@${h}`
  const seg = profileUrl(b).split("/").filter(Boolean).pop() || ""
  return seg ? (seg.startsWith("@") ? seg : `@${seg}`) : ""
}

/** The author's photo for a book. A file may have none while another file of the same author has it (the photo is
 * saved with each crawled file), so the author's other books are asked too -- as the author page does. */
export function authorAvatarOf(book: any, books: any[] = []): string {
  if (book?.authorAvatar) return String(book.authorAvatar)
  if (!book) return ""
  const key = authorKeyOf(book)
  return String(books.find(b => b?.authorAvatar && authorKeyOf(b) === key)?.authorAvatar || "")
}
