// Types and shared policy for the Admin merge-suggestion inbox.
//
// One definition of "needs a decision" so the trigger badge (SeriesTab), the
// modal badge / Accept All (MergePanel) and their tests cannot drift apart
// (devlogs/TODO.md, 2026-09-25 -- Anti-Spaghetti Rule 3).

export interface BookMeta {
  file_id: string
  title: string
  subtitle?: string
  chapterCount: number
  charCount: number
  date: string
  source_url: string
  series_id: string
  platform: string
}

export type MergeKind = 'consolidate' | 'add-to-series'

export interface MergeSuggestion {
  group_key: string
  series_title: string
  author: string
  book_ids: string[]
  titles: string[]
  reason?: string
  books_meta?: BookMeta[]
  kind?: MergeKind
  series_key?: string

  // add-to-series specific
  new_book_ids?: string[]
  existing_book_ids?: string[]
}

const ACTIONABLE_KINDS: ReadonlySet<string> = new Set(['add-to-series', 'consolidate'])
const AUTO_APPLICABLE_KINDS: ReadonlySet<string> = new Set(['add-to-series', 'consolidate'])

/** A kind the inbox has a section for. Registered series are not suggestions:
 *  the server no longer sends `already-registered`, and an old server that
 *  still does is ignored here (user decision 2026-09-25). */
export function isActionable(sg: { kind?: string }): boolean {
  return ACTIONABLE_KINDS.has(sg.kind ?? '')
}

/** What "Accept All" may apply. */
export function isAutoApplicable(sg: { kind?: string }): boolean {
  return AUTO_APPLICABLE_KINDS.has(sg.kind ?? '')
}

/** Per-file rows for the detail table; falls back to the bare titles when the
 *  server sent no `books_meta`. */
export function bookMetaRows(sg: MergeSuggestion): BookMeta[] {
  return sg.books_meta ?? sg.titles.map((title, i) => ({
    file_id: sg.book_ids[i] ?? String(i),
    title, chapterCount: 0, charCount: 0,
    date: '', source_url: '', series_id: '', platform: '',
  }))
}

/** Members the user keeps ticked. `excluded` holds the file_ids unticked on this card. */
export function selectedBookIds(sg: MergeSuggestion, excluded: ReadonlySet<string>): string[] {
  const locked = new Set(sg.kind === 'add-to-series' ? sg.existing_book_ids ?? [] : [])
  return sg.book_ids.filter(id => locked.has(id) || !excluded.has(id))
}

/** Whether Merge / Add to Series makes sense for the current ticks. */
export function canApply(sg: MergeSuggestion, excluded: ReadonlySet<string>): boolean {
  const ids = selectedBookIds(sg, excluded)
  if (sg.kind === 'add-to-series') {
    const fresh = new Set(sg.new_book_ids ?? [])
    return ids.some(id => fresh.has(id))
  }
  return ids.length >= 2
}
