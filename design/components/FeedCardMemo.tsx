import React from "react"
import { IconChevron } from "../icons"
import type { BookComment } from "../types"

// The user's own rating + 한줄평 (comments) for this book, shown passively on the
// card face -- today both are only visible/editable inside the "더보기"
// action panel, so seeing what you already wrote means expanding it every
// time (user request 2026-10-01; repositioned directly above the tag row
// 2026-10-05, was between the title and subtitle/excerpt). Same rounded
// flat surface as the Notes page's own memo displays (.memo-box, lifted
// from notes.css's .note-memo). Rating is a single "★ N.N" text (2026-10-06,
// was a full 5-star <StarRating readOnly> row -- user said it took up too
// much space on a list card), the same compact shape the Notes page's own
// .note-group-memo__rating already uses for this exact "just show the
// number" purpose; the 5-star picker stays the one true rating widget,
// used only where the user is actually setting a rating (BookDetailScreen,
// the action panel).
// One comment shows at a time (2026-11-17: a series with many comments filled the card): "<" ">" and
// "n/N" sit at the right on desktop; on a phone the buttons are hidden and the comments swipe sideways.
// showRating=false: the card shows the rating in its tag row instead, so this box is comments only.
export function FeedCardRatingMemo({ rating, comments, showRating = true }: { rating?: number; comments?: BookComment[]; showRating?: boolean }) {
  const hasRating = showRating && (rating || 0) > 0;
  const list = comments ?? [];
  const track = React.useRef<HTMLDivElement>(null);
  const [at, setAt] = React.useState(0);
  // the track is as tall as the comment on show, not the tallest one
  React.useLayoutEffect(() => {
    const el = track.current;
    const slide = el?.children[at] as HTMLElement | undefined;
    if (!el || !slide) return;
    const fit = () => el.style.setProperty("--memo-h", `${slide.offsetHeight}px`);
    fit();
    const watch = new ResizeObserver(fit);
    watch.observe(slide);
    return () => watch.disconnect();
  }, [at, list.length]);
  if (!hasRating && list.length === 0) return null;
  const many = list.length > 1;
  const sync = () => {
    const el = track.current;
    if (el && el.clientWidth) setAt(Math.round(el.scrollLeft / el.clientWidth));
  };
  const step = (e: React.MouseEvent, dir: number) => {
    e.stopPropagation();
    const el = track.current;
    if (el) el.scrollTo({ left: Math.max(0, Math.min(list.length - 1, at + dir)) * el.clientWidth, behavior: "smooth" });
  };
  const nav = (
    <span className="feed-card__memo-nav">
      <button className="icon-btn icon-btn--sm feed-card__memo-prev" aria-label="Previous comment" disabled={at === 0} onClick={e => step(e, -1)}>
        <IconChevron size={12} />
      </button>
      <span className="feed-card__memo-count">{at + 1}/{list.length}</span>
      <button className="icon-btn icon-btn--sm feed-card__memo-next" aria-label="Next comment" disabled={at >= list.length - 1} onClick={e => step(e, 1)}>
        <IconChevron size={12} />
      </button>
    </span>
  );
  // One line: the rating, the comment beside it, and "< n/N >" at the right end (a header row made the box tall).
  return (
    <div className="feed-card__rating-memo memo-box">
      {hasRating && <span className="feed-card__rating-memo-rating">{`★ ${(rating || 0).toFixed(1)}`}</span>}
      {list.length > 0 && (
        <div className="feed-card__memo-track" ref={track} onScroll={sync}>
          {list.map(c => <p key={c.id} className="p p--sm feed-card__rating-memo-text">{c.text}</p>)}
        </div>
      )}
      {many && nav}
    </div>
  );
}
