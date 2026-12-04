import type { Book } from "../../types"
import { isUnknownAuthor } from "../../authorIdentity"

// A comparison unit is one standalone file or one whole series. Only units of the
// SAME kind are ever compared (file vs file, series vs series): a single file and a
// series are different things and cannot be judged against each other.
export interface DuplicateUnit {
  kind: "file" | "series"
  rep: Book          // the file itself, or the series' first member
  books: Book[]      // [file] or every member of the series, in reading order
  seriesSize?: number // set on a single series MEMBER entered as a file: how many files its series has
}

// How much a copy holds worth keeping. One point per piece of information of the copy itself (source URL, subtitle, date, views, tags,
// a known author); the length is one more point for the copy with over 5% more chars. The pair is laid out with the copy that has more
// on the LEFT (the one to keep) and the one that would be replaced on the RIGHT (user ask 2026-10-21).
const hasInfo = (b: Book): number =>
  Number(!!b.sourceUrl) + Number(!!String(b.subtitle || "").trim()) + Number(!!b.publishedAt) + Number((b.views || 0) > 0)
  + Number((b.tags?.length || 0) > 0) + Number(!isUnknownAuthor(String(b.author || "")))
const unitTotalChars = (u: DuplicateUnit): number => u.books.reduce((n, b) => n + (b.charCount || 0), 0)
const unitTotalChapters = (u: DuplicateUnit): number => u.books.reduce((n, b) => n + (b.chapterCount || 1), 0)

function infoPoints(self: DuplicateUnit, other: DuplicateUnit): number {
  const [mine, theirs] = [unitTotalChars(self), unitTotalChars(other)]
  return hasInfo(self.rep) + Number(mine > theirs * 1.05)
}

/** [left, right]: the copy with more information first. Equal -> more chars, then more chapters, then id (never the list order). */
export function richerFirst(a: DuplicateUnit, b: DuplicateUnit): [DuplicateUnit, DuplicateUnit] {
  const diff = (infoPoints(a, b) - infoPoints(b, a))
    || (unitTotalChars(a) - unitTotalChars(b))
    || (unitTotalChapters(a) - unitTotalChapters(b))
  if (diff !== 0) return diff > 0 ? [a, b] : [b, a]
  return a.rep.id <= b.rep.id ? [a, b] : [b, a]
}

export interface DuplicatePair {
  key: string        // stable id of the pair, used to remember "Not duplicates"
  kind: "file" | "series"
  a: DuplicateUnit
  b: DuplicateUnit
  /** both authors are known and differ (a pen name, a re-post under another name): only listed on strong text evidence */
  crossAuthor?: boolean
}

const norm = (text: string): string =>
  String(text || "")
    .normalize("NFKC")
    .replace(/^(?:\s*\[[^\]]*\]\s*)+/, "")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, "")

// The title as WRITTEN, for the one question "is this the same text?": NFKC, a leading [tag] dropped, case and whitespace ignored, but
// punctuation kept ("Look back in summer!" and "Look back in summer!!" are two parts, "Love Hangover (2/2)" and "Love Hangover(2/2)" are one).
const writtenTitle = (text: string): string =>
  String(text || "").normalize("NFKC").replace(/^(?:\s*\[[^\]]*\]\s*)+/, "").toLowerCase().replace(/\s+/g, "")

// A copy carries its original's date, so two members that are both dated and days apart are two posts, not one post twice
// (a series whose every post has the same title: the one without a subtitle matched all the others).
const SAME_POST_MAX_DATE_GAP_MS = 2 * 24 * 60 * 60 * 1000
function postedDaysApart(a: Book, b: Book): boolean {
  const [ta, tb] = [Date.parse(a.publishedAt || ""), Date.parse(b.publishedAt || "")]
  return Number.isFinite(ta) && Number.isFinite(tb) && Math.abs(ta - tb) > SAME_POST_MAX_DATE_GAP_MS
}

// Two members of ONE series are a duplicate only when their titles are the same text; any other difference ("!" / "!!", "+", "20" /
// "20-?") means another part of the series, however alike the texts look (user ask 2026-10-21: they sat in this tab and were dismissed one by one).
// The same title is not enough either: dated days apart means another post (user ask 2026-11-18).
function differentPartsOfOneSeries(a: DuplicateUnit, b: DuplicateUnit): boolean {
  if (!(a.kind === "file" && !!a.rep.seriesId && a.rep.seriesId === b.rep.seriesId)) return false
  return writtenTitle(a.rep.title) !== writtenTitle(b.rep.title) || postedDaysApart(a.rep, b.rep)
}

// Candidates share kind + title once decoration is ignored; the AUTHOR is checked per pair (sameAuthor): a work with
// no known author (a manual upload, a page without a byline) must still meet its twin that has one -- the key used to
// hold the author string, so such a work never met anyone. The SUBTITLE is checked per pair
// (see sameSubtitle), not in the key: many works share one title and differ only by subtitle
// (순서대로 걸어라), but a copy with NO subtitle (a manual import of a Postype post) must still meet
// its subtitled twin. A series is matched on its first member's title; its subtitle is per-episode,
// so it is ignored there.
function unitKey(unit: DuplicateUnit): string {
  const title = norm(unit.rep.title)
  if (!title) return ""
  return [unit.kind, title].join("\u0000")
}

// Two known authors are normally the same person; an unknown author matches any (the text check still decides). Two known,
// DIFFERENT names are not rejected outright any more (see candidatePairs): the same text under another name -- a pen name,
// a manual upload credited to someone else -- is the same work ("딥 블루": writer06 on Postype, writer07 as an upload).
function sameAuthor(a: DuplicateUnit, b: DuplicateUnit): boolean {
  const [x, y] = [String(a.rep.author || "").trim(), String(b.rep.author || "").trim()]
  return isUnknownAuthor(x) || isUnknownAuthor(y) || x === y
}

// Two different non-empty subtitles are different works; a missing subtitle matches any.
function sameSubtitle(a: DuplicateUnit, b: DuplicateUnit): boolean {
  if (a.kind !== "file") return true
  const [sa, sb] = [norm(a.rep.subtitle || ""), norm(b.rep.subtitle || "")]
  return !sa || !sb || sa === sb
}

// Same title does not mean same text: the episodes of one series often share a title and differ only
// in the body (프렌즈위다웃베네핏 1화 vs 2화). Two candidates are a pair only if their texts look the
// same: the openings (list excerpt) match, and the sizes are comparable. Without an excerpt on one
// side only the sizes can be compared, so that case is stricter.
const OPENING_CHARS = 40
const opening = (b: Book): string => norm(String(b.excerpt || "")).slice(0, OPENING_CHARS)
// A series is judged by its first member: its other members may legitimately differ in number.
const unitChars = (u: DuplicateUnit): number => u.rep.charCount || 0

export const sizeRatio = (a: DuplicateUnit, b: DuplicateUnit): number => {
  const [ca, cb] = [unitChars(a), unitChars(b)]
  return ca && cb ? Math.min(ca, cb) / Math.max(ca, cb) : 1
}

// The openings of the two texts agree (both long enough to compare, same first characters).
function openingsMatch(a: DuplicateUnit, b: DuplicateUnit): boolean {
  const [oa, ob] = [opening(a.rep), opening(b.rep)]
  const n = Math.min(oa.length, ob.length)
  return n >= 8 && oa.slice(0, n) === ob.slice(0, n)
}

// A pair with DIFFERENT author names needs more than a same title: sizes within 10% and either the same opening (listed
// at once) or, failing that, the server's text comparison (/api/dupes/compare) -- never the loose "Possible" tier.
const CROSS_AUTHOR_MIN_SIZE_RATIO = 0.9

export function sameContent(a: DuplicateUnit, b: DuplicateUnit): boolean {
  const ratio = sizeRatio(a, b)
  const [oa, ob] = [opening(a.rep), opening(b.rep)]
  const n = Math.min(oa.length, ob.length)
  if (n >= 8) return oa.slice(0, n) === ob.slice(0, n) && ratio >= 0.5
  return ratio >= 0.9
}

export function buildUnits(books: Book[]): DuplicateUnit[] {
  const bySeries = new Map<string, Book[]>()
  const units: DuplicateUnit[] = []
  // One row per id: a list that holds the same book twice (the app's list is filled from several places) must never make
  // a file its own duplicate -- "Keep this one" on such a pair would trash the only copy.
  const seen = new Set<string>()
  for (const book of books) {
    if (seen.has(book.id)) continue
    seen.add(book.id)
    if (book.seriesId) {
      const list = bySeries.get(book.seriesId)
      if (list) list.push(book)
      else bySeries.set(book.seriesId, [book])
    } else {
      units.push({ kind: "file", rep: book, books: [book] })
    }
  }
  for (const members of bySeries.values()) {
    const sorted = [...members].sort((x, y) => (x.seriesOrder ?? 0) - (y.seriesOrder ?? 0))
    units.push({ kind: "series", rep: sorted[0], books: sorted })
  }
  return units
}

// A standalone file (a manual import) can be a copy of one EPISODE of a series (the Postype copy
// belongs to a series, or the manual copy sits in a manual 上/中/下 series). Series-vs-series
// comparison cannot see that, so each series member also enters the file-level pool; two members
// of two DIFFERENT series are never paired with each other here (series-vs-series covers that); a member is paired
// with a standalone file, or with another member of its OWN series that is the same episode (same title + text).
export function findDuplicatePairs(books: Book[], dismissed: ReadonlySet<string> = new Set()): DuplicatePair[] {
  return candidatePairs(books, dismissed).filter(c => c.content).map(c => c.pair)
}

// The low-confidence tier: same kind + title, compatible author and subtitle, but the text check did not match (a
// different opening and/or size). Shown in its own "Possible duplicates" section, most similar size first, so a real copy
// the strict rules missed can still be found -- nothing here is ever treated as a sure duplicate.
export function findPossiblePairs(books: Book[], dismissed: ReadonlySet<string> = new Set()): DuplicatePair[] {
  return candidatePairs(books, dismissed)
    .filter(c => !c.content && !c.pair.crossAuthor)
    .sort((x, y) => sizeRatio(y.pair.a, y.pair.b) - sizeRatio(x.pair.a, x.pair.b) || x.pair.key.localeCompare(y.pair.key))
    .map(c => c.pair)
}

// Same title + author + subtitle, comparable size, but the list-level opening check said "different text": e.g. a whole-work
// file that opens with a site banner next to the same work split into chapters. The tab asks the server to compare the
// two texts (/api/dupes/compare) for these only, and adds the ones it confirms.
export function findUncertainPairs(books: Book[], dismissed: ReadonlySet<string> = new Set()): DuplicatePair[] {
  return candidatePairs(books, dismissed)
    .filter(c => !c.content && sizeRatio(c.pair.a, c.pair.b) >= UNCERTAIN_MIN_SIZE_RATIO)
    .map(c => c.pair)
}

// Below this a pair is two different-length texts (an episode against a whole work): not worth a server read.
const UNCERTAIN_MIN_SIZE_RATIO = 0.5

// Whether two units may be paired at all (before the author / size / text checks).
function isPairable(a: DuplicateUnit, b: DuplicateUnit, memberIds: ReadonlySet<string>): boolean {
  // Two members: different series are compared as series (series-vs-series); members of the SAME series
  // are an episode written twice (the Postype post and a manual copy registered together) -- a duplicate.
  if (a.kind === "file" && memberIds.has(a.rep.id) && memberIds.has(b.rep.id) && a.rep.seriesId !== b.rep.seriesId) return false
  if (a.rep.id === b.rep.id) return false        // a series member also enters the pool as a file: never pair a book with itself
  if (differentPartsOfOneSeries(a, b)) return false
  return sameSubtitle(a, b)
}

function candidatePairs(books: Book[], dismissed: ReadonlySet<string>): { pair: DuplicatePair; content: boolean }[] {
  const byKey = new Map<string, DuplicateUnit[]>()
  const memberIds = new Set<string>()
  const add = (unit: DuplicateUnit) => {
    const key = unitKey(unit)
    if (!key) return
    const list = byKey.get(key)
    if (list) list.push(unit)
    else byKey.set(key, [unit])
  }
  for (const unit of buildUnits(books)) {
    add(unit)
    if (unit.kind !== "series") continue
    for (const member of unit.books) {
      memberIds.add(member.id)
      add({ kind: "file", rep: member, books: [member], seriesSize: unit.books.length })
    }
  }
  const out: { pair: DuplicatePair; content: boolean }[] = []
  for (const group of byKey.values()) {
    for (let i = 0; i < group.length; i++) {
      for (let j = i + 1; j < group.length; j++) {
        const [a, b] = [group[i], group[j]]
        if (!isPairable(a, b, memberIds)) continue
        const differ = !sameAuthor(a, b)
        if (differ && sizeRatio(a, b) < CROSS_AUTHOR_MIN_SIZE_RATIO) continue
        const key = [a.rep.id, b.rep.id].sort().join("|")
        if (dismissed.has(key)) continue
        const content = differ ? openingsMatch(a, b) : sameContent(a, b)
        const [left, right] = richerFirst(a, b)
        out.push({ pair: { key, kind: a.kind, a: left, b: right, ...(differ ? { crossAuthor: true } : {}) }, content })
      }
    }
  }
  return out
}
