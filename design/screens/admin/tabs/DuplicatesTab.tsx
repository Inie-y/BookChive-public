import React from "react"
import { isUnknownAuthor } from "../../../authorIdentity"
import { LoadingPrimitive } from "../../../components/LoadingPrimitive"
import type { Book, UserDataCounts } from "../../../types"
import { adoptMetadata as adoptMetadataApi, compareTexts as compareTextsApi } from "../../../data/dupesClient"
import { findDuplicatePairs, findPossiblePairs, sizeRatio } from "../duplicates"
import { useDismissedPairs, useDuplicateKeep, useDupesSource, useServerVerifiedPairs } from "../duplicatesHooks"
import type { DuplicatePair, DuplicateUnit } from "../duplicates"
import { IgnoredList } from "../components/IgnoredList"

// Admin "Dupes" tab: candidates shown strictly 1 vs 1 (file vs file, series vs
// series) so the user judges which side to keep -- which fields exist, how long the
// text is, what it starts with. Nothing is removed automatically; "Keep this one"
// moves the OTHER side (all its members, for a series) to trash, recoverable.
const FIELDS: { label: string; has: (b: Book) => boolean }[] = [
  { label: "Views",      has: b => (b.views || 0) > 0 },
  { label: "Source URL", has: b => !!b.sourceUrl },
  { label: "Date",       has: b => !!b.publishedAt },
  { label: "Tags",       has: b => (b.tags?.length || 0) > 0 },
  { label: "Adult flag", has: b => !!b.adult },
]

// What `other` knows that `kept` lacks (date / views / source / tags): the info "Keep + take its info" would add.
// Single files only -- a series has no one record to fill.
function infoGaps(other: DuplicateUnit, kept: DuplicateUnit): string[] {
  if (other.kind !== "file" || kept.kind !== "file") return []
  const gaps: string[] = []
  if (!kept.rep.publishedAt && other.rep.publishedAt) gaps.push("date")
  if (!(kept.rep.views > 0) && other.rep.views > 0) gaps.push("views")
  if (!kept.rep.sourceUrl && other.rep.sourceUrl) gaps.push("source URL")
  if (!(kept.rep.tags?.length) && other.rep.tags?.length) gaps.push("tags")
  return gaps
}

const touches = (p: DuplicatePair, ids: ReadonlySet<string>): boolean => [...p.a.books, ...p.b.books].some(b => ids.has(b.id))

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`

// What the USER made on a copy (a series: all its files together): highlights, notes, bookmarks, star rating, one-line comment.
function userDataOf(unit: DuplicateUnit): UserDataCounts {
  const total: UserDataCounts = { highlights: 0, notes: 0, bookmarks: 0, rating: 0, memo: false }
  for (const b of unit.books) {
    const u = b.userData
    if (!u) continue
    total.highlights += u.highlights; total.notes += u.notes; total.bookmarks += u.bookmarks
    total.rating = Math.max(total.rating, u.rating); total.memo = total.memo || u.memo
  }
  return total
}

function userDataText(u: UserDataCounts): string {
  const parts = [
    u.highlights ? plural(u.highlights, "highlight") : "", u.notes ? plural(u.notes, "note") : "",
    u.bookmarks ? plural(u.bookmarks, "bookmark") : "", u.rating ? `★${u.rating}` : "", u.memo ? "comment" : "",
  ].filter(Boolean)
  return parts.length ? parts.join(" · ") : ""
}

// What one copy shows in the comparison, as plain values so two copies can be compared row by row.
function factsOf(unit: DuplicateUnit) {
  const book = unit.rep
  const chars = unit.books.reduce((n, b) => n + (b.charCount || 0), 0)
  const chapters = unit.books.reduce((n, b) => n + (b.chapterCount || 1), 0)
  const mine = userDataText(userDataOf(unit))
  return {
    book,
    title: book.title || "",
    who: `${book.author || "Unknown author"}${book.subtitle ? ` · ${book.subtitle}` : ""}`,
    size: `${unit.kind === "series" ? `Series · ${unit.books.length} files · ` : ""}${chars.toLocaleString("en-US")} chars · ${chapters} ch${book.consolidated ? " · merged" : ""}`,
    note: unit.seriesSize ? `In a series of ${unit.seriesSize} files` : "",
    has: FIELDS.map(f => f.has(book)),
    mine: mine ? `Your data: ${mine}` : "None",
    excerpt: book.excerpt || "No preview",
  }
}

// One row of the comparison: a small label across the top, the two copies side by side below it. A row whose two values
// differ is marked, so the eye goes straight to what separates the copies.
function Row({ label, a, b, differs }: { label?: string; a: React.ReactNode; b: React.ReactNode; differs: boolean }) {
  return (
    <div className={`adm-dup-row${differs ? " is-diff" : ""}`}>
      {label && <div className="adm-dup-row__label">{label}</div>}
      <div className="adm-dup-cell">{a}</div>
      <div className="adm-dup-cell">{b}</div>
    </div>
  )
}

function InfoChips({ has }: { has: boolean[] }) {
  return (
    <div className="adm-dup-chips">
      {FIELDS.map((f, i) => (
        <span key={f.label} className={`adm-dup-chip ${has[i] ? "adm-dup-chip--has" : "adm-dup-chip--missing"}`}>{f.label}</span>
      ))}
    </div>
  )
}

// One 1-vs-1 candidate: the two copies compared row by row, "Keep A" / "Keep B" side by side, and "Not duplicates". `note`
// explains a low-confidence pair.
function PairCard({ pair, note: extraNote, onKeepSide, onKeepFill, onDismiss }: {
  pair: DuplicatePair
  note?: string
  onKeepSide: (keep: DuplicateUnit, other: DuplicateUnit) => void
  onKeepFill: (keep: DuplicateUnit, other: DuplicateUnit) => void
  onDismiss: (key: string) => void
}) {
  const { a, b } = pair
  const note = [extraNote, pair.crossAuthor ? `Author names differ (${a.rep.author || "?"} / ${b.rep.author || "?"}) -- same title and text` : ""]
    .filter(Boolean).join(" · ")
  const [fa, fb] = [factsOf(a), factsOf(b)]
  const [fillA, fillB] = [infoGaps(b, a), infoGaps(a, b)]
  return (
    <section className="adm-dup-pair">
      {note && <p className="p p--faint p--sm adm-dup-pair__note">{note}</p>}
      <div className="adm-dup-compare">
        <div className="adm-dup-row adm-dup-row--head">
          <div className="adm-dup-cell"><span className="adm-dup-side__tag">Copy A</span></div>
          <div className="adm-dup-cell"><span className="adm-dup-side__tag">Copy B</span></div>
        </div>
        <Row a={<span className="adm-dup-side__title">{fa.title}</span>} b={<span className="adm-dup-side__title">{fb.title}</span>} differs={fa.title !== fb.title} />
        <Row label="Author" a={fa.who} b={fb.who} differs={fa.who !== fb.who} />
        <Row label="Size" a={<span className="tnum">{fa.size}{fa.note && <span className="adm-dup-series"> · {fa.note}</span>}</span>}
             b={<span className="tnum">{fb.size}{fb.note && <span className="adm-dup-series"> · {fb.note}</span>}</span>} differs={fa.size !== fb.size} />
        <Row label="Has" a={<InfoChips has={fa.has} />} b={<InfoChips has={fb.has} />} differs={fa.has.join() !== fb.has.join()} />
        <Row label="Your data" a={<span className={fa.mine !== "None" ? "adm-dup-userdata--has" : "adm-dup-userdata"}>{fa.mine}</span>}
             b={<span className={fb.mine !== "None" ? "adm-dup-userdata--has" : "adm-dup-userdata"}>{fb.mine}</span>} differs={fa.mine !== fb.mine} />
        <Row label="Preview" a={<p className="adm-dup-excerpt">{fa.excerpt}</p>} b={<p className="adm-dup-excerpt">{fb.excerpt}</p>} differs={fa.excerpt !== fb.excerpt} />
        <Row a={<span className="adm-dup-id">{fa.book.id}</span>} b={<span className="adm-dup-id">{fb.book.id}</span>} differs={false} />
      </div>
      <div className="adm-dup-keeps">
        <button type="button" className="adm-btn adm-btn--sm adm-dup-keep" onClick={() => onKeepSide(a, b)}>Keep A</button>
        <button type="button" className="adm-btn adm-btn--sm adm-dup-keep" onClick={() => onKeepSide(b, a)}>Keep B</button>
        {(fillA.length > 0 || fillB.length > 0) && (
          <>
            {fillA.length > 0
              ? <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost adm-dup-keep-fill" onClick={() => onKeepFill(a, b)}
                  title={`Keep A and copy ${fillA.join(", ")} from B (only what is empty in A)`}>{`Keep A + B's ${fillA.join(", ")}`}</button>
              : <span />}
            {fillB.length > 0
              ? <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost adm-dup-keep-fill" onClick={() => onKeepFill(b, a)}
                  title={`Keep B and copy ${fillB.join(", ")} from A (only what is empty in B)`}>{`Keep B + A's ${fillB.join(", ")}`}</button>
              : <span />}
          </>
        )}
      </div>
      <button type="button" className="adm-btn adm-btn--ghost adm-btn--sm adm-dup-dismiss" onClick={() => onDismiss(pair.key)}>
        Not duplicates
      </button>
    </section>
  )
}

// A copy the strict rules missed can be buried here, but most are same-title episodes: show the closest few, the rest on request.
const POSSIBLE_SHOWN = 20

const possibleNote = (p: DuplicatePair) =>
  `Different text start · sizes ${Math.round(sizeRatio(p.a, p.b) * 100)}% alike`

// The one-line messages above the list: files with no author, a failed load, the result of the last action, a failed text comparison.
function Notices({ loadError, notice, compareNote }: { loadError: string; notice: string; compareNote: string }) {
  return (
    <>
      {loadError && <p className="p p--faint">Unavailable</p>}
      {notice && <p className="p p--faint adm-dup-notice" role="status">{notice}</p>}
      {compareNote && <p className="p p--faint p--sm adm-dup-note" role="status">{compareNote}</p>}
    </>
  )
}

// Low confidence: same title + author but the text check did not match. Most are same-title episodes: the closest few are listed,
// the rest on request.
function PossibleSection({ pairs, onKeepSide, onKeepFill, onDismiss }: {
  pairs: DuplicatePair[]
  onKeepSide: (keep: DuplicateUnit, other: DuplicateUnit) => void
  onKeepFill: (keep: DuplicateUnit, other: DuplicateUnit) => void
  onDismiss: (key: string) => void
}) {
  const [showAll, setShowAll] = React.useState(false)
  if (pairs.length === 0) return null
  const shown = showAll ? pairs : pairs.slice(0, POSSIBLE_SHOWN)
  return (
    <details className="adm-dup-possible">
      <summary className="adm-dup-possible__head">
        {`Possible duplicates (${pairs.length})`}
        <span className="p p--faint p--sm">{"Same title and author, but the text is not the same. Often episodes; check before deleting."}</span>
      </summary>
      {shown.map(p => (
        <PairCard key={p.key} pair={p} note={possibleNote(p)} onKeepSide={onKeepSide} onKeepFill={onKeepFill} onDismiss={onDismiss} />
      ))}
      {pairs.length > shown.length && (
        <button type="button" className="adm-btn adm-btn--ghost adm-btn--sm" onClick={() => setShowAll(true)}>
          {`Show all ${pairs.length}`}
        </button>
      )}
    </details>
  )
}

export function DuplicatesTab({ books, onDelete, loadBooks, adoptMetadata = adoptMetadataApi, compareTexts = compareTextsApi }: {
  /** the list to compare when `loadBooks` is not given */
  books: Book[]
  onDelete: (ids: string[]) => void
  /** Loads the tab's own, fresh list. Called every time the tab opens (it mounts) -- there is no Refresh button, opening
   *  the tab again is the refresh -- so the tab never compares the list the app happened to load at page start. */
  loadBooks?: () => Promise<Book[]>
  /** fills the kept book's empty info from the other copy; injectable for tests */
  adoptMetadata?: (fromId: string, toId: string, options?: { facts?: boolean }) => Promise<{ adopted: string[]; queued?: boolean }>
  /** compares the TEXT of pairs the list-level check could not decide; injectable for tests */
  compareTexts?: (pairs: [string, string][]) => Promise<{ same: string[]; unreadable: number }>
}) {
  const { source, loaded, loading, loadError } = useDupesSource(loadBooks, books)
  const { notice, removed, keepAndFill, keepOnly } = useDuplicateKeep(onDelete, adoptMetadata)
  const { dismissed, dismiss, restore } = useDismissedPairs()
  // `removed` is NOT part of this list: finding pairs over the whole library again after every click froze the tab. The pairs
  // already found are filtered instead.
  const visibleBooks = React.useMemo(() => source.filter(b => !isUnknownAuthor(b.author)), [source])
  const { verified, compareNote, confirmedByText } = useServerVerifiedPairs(visibleBooks, dismissed, compareTexts)
  const found = React.useMemo(
    () => [...findDuplicatePairs(visibleBooks, dismissed), ...confirmedByText.filter(p => !dismissed.has(p.key))],
    [visibleBooks, dismissed, confirmedByText],
  )
  const pairs = React.useMemo(() => found.filter(p => !touches(p, removed)), [found, removed])
  // Low confidence: same title + author but the text check did not match -- listed apart from the sure ones.
  const possibleAll = React.useMemo(() => findPossiblePairs(visibleBooks), [visibleBooks])
  const possible = React.useMemo(
    () => possibleAll.filter(p => !verified.has(p.key) && !dismissed.has(p.key) && !touches(p, removed)),
    [possibleAll, verified, dismissed, removed],
  )
  const ignoredAll = React.useMemo(
    () => (dismissed.size === 0 ? [] : [
      ...findDuplicatePairs(visibleBooks), ...confirmedByText, ...possibleAll.filter(p => !verified.has(p.key)),
    ].filter(p => dismissed.has(p.key))),
    [visibleBooks, dismissed, confirmedByText, possibleAll, verified],
  )
  const ignoredPairs = React.useMemo(() => ignoredAll.filter(p => !touches(p, removed)), [ignoredAll, removed])
  return (
    <div className="adm-dup-tab col-scroll">
      <div className="col col--narrow">
        <div className="adm-dup-head">
          <h2 className="title-group">Duplicates</h2>
        </div>
        <Notices loadError={loadError} notice={notice} compareNote={compareNote} />
        {loading && loaded === null && <LoadingPrimitive />}
        {pairs.length === 0 && !loading && !loadError && <p className="p p--faint">No duplicates found.</p>}
        {pairs.map(p => (
          <PairCard key={p.key} pair={p} onKeepSide={(keep, other) => void keepOnly(keep, other)}
            onKeepFill={(keep, other) => void keepAndFill(keep, other)} onDismiss={dismiss} />
        ))}
        <PossibleSection pairs={possible} onKeepSide={(keep, other) => void keepOnly(keep, other)}
          onKeepFill={(keep, other) => void keepAndFill(keep, other)} onDismiss={dismiss} />
        {ignoredPairs.length > 0 && (
          <IgnoredList
            label="Not duplicates"
            items={ignoredPairs.map(p => ({
              key: p.key,
              title: p.a.rep.title === p.b.rep.title ? p.a.rep.title : `${p.a.rep.title}  ·  ${p.b.rep.title}`,
              sub: [p.a.rep.author, p.a.kind === "series" ? "series" : ""].filter(Boolean).join(" · "),
            }))}
            onRestore={restore}
          />
        )}
      </div>
    </div>
  )
}
