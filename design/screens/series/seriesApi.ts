// Shared by the Series list (index.tsx) and the editor (SeriesDetail.tsx).
import { throwIfPcOffline } from "../../data/pcOffline";

export async function seriesFetch(url: string) {
  const r = await fetch(url);
  const d = await r.json().catch(() => ({}));
  if (!r.ok) {
    throwIfPcOffline(r.status, d);
    throw new Error(d.error || r.statusText);
  }
  return d;
}

// An id badge only tells a human something when the tail is a plain
// number -- a real platform post id (postype:1000013 -> "1000013", or a
// custom:<timestamp>). manual:/user: series carry a UUID or hash tail
// that means nothing on screen, so show nothing for those. (Search still
// matches the full id -- see SeriesScreen -- so pasting a UUID still finds
// its series; this only governs display.)
export function seriesShortId(id: string): string {
  const m = String(id || "").match(/(?::|_)(\d+)$/);
  return m ? m[1] : "";
}

export function seriesDetailMetaLabel(series: any) {
  const shortId = seriesShortId(String(series?.id || ""));
  if (shortId) return shortId;
  const firstBook = Array.isArray(series?.books) ? series.books[0] : null;
  return firstBook?.title || "";
}
