import React from "react"

// Editorial stroke icons. 2px stroke, square caps for that drafted feel.
interface IconProps { d?: React.ReactNode; size?: number; stroke?: number; fill?: string; className?: string; [k: string]: any; }
const Icon = ({ d, size = 22, stroke = 1.8, fill = "none", className = "" }: IconProps) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill={fill} stroke="currentColor" strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true">
    {typeof d === "string" ? <path d={d} /> : d}
  </svg>
);

const IconSearch   = (p: any) =><Icon {...p} d={<g><circle cx="11" cy="11" r="6"/><path d="m20 20-4.3-4.3"/></g>} />;
const IconPlus     = (p: any) =><Icon {...p} stroke={2.2} d={<g><path d="M12 5v14"/><path d="M5 12h14"/></g>} />;
const IconEdit     = (p: any) =><Icon {...p} stroke={2} d={<g><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.1 2.1 0 0 1 3 3L12 15l-4 1 1-4z"/></g>} />;
const IconTrash    = (p: any) =><Icon {...p} d={<g><path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="M6 7l1 13h10l1-13"/><path d="M10 11v6"/><path d="M14 11v6"/></g>} />;
const IconBack     = (p: any) =><Icon {...p} stroke={2} d="M14 18l-6-6 6-6" />;
const IconClose    = (p: any) =><Icon {...p} stroke={2} d={<g><path d="M18 6 6 18"/><path d="m6 6 12 12"/></g>} />;
const IconRefresh  = (p: any) =><Icon {...p} d={<g><path d="M3 12a9 9 0 0 1 15-6.7L21 8"/><polyline points="21 3 21 8 16 8"/><path d="M21 12a9 9 0 0 1-15 6.7L3 16"/><polyline points="3 21 3 16 8 16"/></g>} />;
const IconMore     = (p: any) =><Icon {...p} stroke={2.4} d={<g><circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/></g>} />;
const IconCheck    = (p: any) =><Icon {...p} stroke={2} d="M4 12.5 10 18 20 7" />;
const IconChevron  = (p: any) =><Icon {...p} stroke={2} d="M9 6l6 6-6 6" />;
// New for v3 features
const STAR_PATH = "M12 3.5l2.7 5.5 6 .9-4.3 4.2 1 6-5.4-2.8-5.4 2.8 1-6L3.3 9.9l6-.9z";
// The star is symmetric about x=12, so its left half is the same outline cut at that line.
const STAR_LEFT_HALF = "M12 3.5L9.3 9 3.3 9.9l4.3 4.2-1 6L12 17.3z";
const IconStar     = (p: any) =><Icon {...p} d={STAR_PATH} />;
const IconStarFill = (p: any) =><Icon {...p} fill="currentColor" stroke="currentColor" d={STAR_PATH} />;
// "Marked" (the saved-for-later flag): a bookmark, so it never reads as the rating star.
const BOOKMARK_PATH = "M7 3h10a1 1 0 0 1 1 1v17l-6-4-6 4V4a1 1 0 0 1 1-1z";
const IconBookmark     = (p: any) =><Icon {...p} stroke={2} d={BOOKMARK_PATH} />;
const IconBookmarkFill = (p: any) =><Icon {...p} stroke={2} fill="currentColor" d={BOOKMARK_PATH} />;
// A half step of a rating (x.5): the outline plus its left half filled. Drawn, not typed as a glyph: the glyph this replaced
// (U+2BE8) needs a symbol font and showed as a broken box on phones without one.
const IconStarHalf = (p: any) =><Icon {...p} d={<g><path d={STAR_PATH}/><path d={STAR_LEFT_HALF} fill="currentColor"/></g>} />;

// ── Platform text badge ───────────────────────────────────────────────
const PLATFORM_LABELS: Record<string, string> = {
  twitter: "X",
  twitter_thread: "X",
  x: "X",
  postype: "POSTYPE",
  dcinside: "DC",
  dc: "DC",
  naver: "NAVER",
  tistory: "TISTORY",
  joara: "JOARA",
};

const platformLabel = (source?: string): string => PLATFORM_LABELS[String(source || "").toLowerCase()] || "";

function hostName(url: string): string {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return ""; }
}

// Where a book came from; with `href` it is the link to the original. A platform has its own label; any other site shows
// its own name (`name`: "한겨레"), else its address.
function SourceLogo({ source, name, href }: { source?: string; size?: number; name?: string; href?: string }) {
  const label = platformLabel(source) || name || (href ? hostName(href) : "");
  if (!label) return null;
  if (href) {
    return (
      <a className="platform-tag-link" href={href} target="_blank" rel="noopener noreferrer" onClick={e => e.stopPropagation()}>
        <span className="platform-tag">{label}</span>
      </a>
    );
  }
  return <span className="platform-tag">{label}</span>;
}

const IconDownload = (p: any) =><Icon {...p} stroke={2} d={<g><path d="M12 4v11"/><path d="m7 11 5 5 5-5"/><path d="M5 20h14"/></g>} />;
const IconPlay  = (p: any) =><Icon {...p} fill="currentColor" d="M8 5.5v13l11-6.5z" />;
const IconPause = (p: any) =><Icon {...p} stroke={3} d={<g><path d="M9 6v12"/><path d="M15 6v12"/></g>} />;
const IconSpeaker  = (p: any) =><Icon {...p} d={<g><path d="M11 5 6 9H3v6h3l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M18.5 5.5a9 9 0 0 1 0 13"/></g>} />;
const IconStop     = (p: any) =><Icon {...p} d={<rect x="6" y="6" width="12" height="12" rx="2"/>} />;
const IconSliders  = (p: any) =><Icon {...p} d={<g><path d="M4 7h10"/><path d="M18 7h2"/><circle cx="16" cy="7" r="2"/><path d="M4 17h2"/><path d="M10 17h10"/><circle cx="8" cy="17" r="2"/></g>} />;
const IconLibrary  = (p: any) =><Icon {...p} d={<g><path d="M5 4v16"/><path d="M10 4v16"/><path d="m14 5 5 14.5"/></g>} />;
const IconNotes    = (p: any) =><Icon {...p} d={<g><path d="M6 3h9l4 4v13a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z"/><path d="M9 11h6"/><path d="M9 15h6"/></g>} />;
const IconImages   = (p: any) =><Icon {...p} d={<g><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="1.5"/><path d="m5 18 5-5 3 3 3-3 4 4"/></g>} />;
const IconList     = (p: any) =><Icon {...p} stroke={2} d={<g><path d="M9 6h11"/><path d="M9 12h11"/><path d="M9 18h11"/><path d="M4 6h.01"/><path d="M4 12h.01"/><path d="M4 18h.01"/></g>} />;
const IconSort = (p: any) =><Icon {...p} stroke={2} d={<g><path d="m21 16-4 4-4-4"/><path d="M17 20V4"/><path d="m3 8 4-4 4 4"/><path d="M7 4v16"/></g>} />;
const IconPanelLeft = (p: any) =><Icon {...p} d={<g><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/></g>} />;

export {
  Icon, IconSearch, IconPlus, IconEdit, IconTrash, IconBack, IconClose, IconRefresh, IconMore, IconCheck,
  IconChevron, IconStar, IconStarFill, IconStarHalf, IconBookmark, IconBookmarkFill, SourceLogo, platformLabel, IconSort, IconPanelLeft, IconDownload, IconList,
  IconPlay, IconPause, IconSpeaker, IconStop, IconSliders, IconImages, IconLibrary, IconNotes
}
