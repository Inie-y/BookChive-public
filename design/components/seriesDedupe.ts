// One row per series for a list of books -- shared by the Library list and the Author page.
export const lastReadMs = (b: any): number => Date.parse(b?.lastRead || "") || 0;

// Collapse every registered series down to ONE row -- api/library_cache.py's
// _build_library_row() sets seriesCount/seriesId identically on every member
// of a series (by design, series_summary_for_file() doesn't know which
// member is "the" one), but never deduped the LIST itself, so a 6-volume
// series showed as 6 separate rows (each already carrying its own, now
// redundant, "외 5편" badge -- design/components/LibraryCards.tsx already
// assumed one row per series when it built that badge + the expandable
// episode panel). User report, 2026-09-04: "소꿉친구 1,2,3... 이런식으로
// 뜨는 게 아니라 소꿉친구 (외 n편) 이런식으로 하나만."
//
// Keeps the volume the reader was last in as the representative (a sibling that was
// only modified more recently must not hide it, or a series whose volume was just read
// never reaches the top of "최근 읽은 순"); among unopened volumes, the most recently
// modified one. Runs AFTER the tag filter, not before: a
// single specific volume can be individually starred/in-progress while
// its siblings aren't, so deduping earlier could silently drop a series
// out of "★"/"reading" even though one of its members belongs there.
const isNewerVolume = (a: any, b: any): boolean =>
  lastReadMs(a) !== lastReadMs(b) ? lastReadMs(a) > lastReadMs(b) : (a.modified || 0) > (b.modified || 0);

export function dedupeSeriesForList(books: any[]): any[] {
  const bySeriesId = new Map<string, number>();
  const result: any[] = [];
  for (const b of books) {
    const sid = b.seriesId;
    if (!sid) { result.push(b); continue; }
    const existingIdx = bySeriesId.get(sid);
    if (existingIdx === undefined) {
      bySeriesId.set(sid, result.length);
      result.push(b);
    } else if (isNewerVolume(b, result[existingIdx])) {
      result[existingIdx] = b;
    }
  }
  return result;
}
