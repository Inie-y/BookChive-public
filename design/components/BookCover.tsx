import { useState } from "react"
import { displayTitle } from "../utils";

type BookCoverVariant = "grid" | "row" | "detail" | "note";

type BookLike = {
  title?: string;
  series_title?: string;
  cover?: string;
  coverImage?: string;
  cover_url?: string;
  adult?: boolean;
};

function coverSrc(book: BookLike | null | undefined): string {
  return String(book?.cover || book?.coverImage || book?.cover_url || "");
}


export function BookCover({
  book,
  variant = "grid",
  className = "",
  decorative = false,
  hidePlaceholder = false,
}: {
  book: BookLike;
  variant?: BookCoverVariant;
  className?: string;
  decorative?: boolean;
  /** render nothing when the book has no (loadable) cover, instead of the title tile */
  hidePlaceholder?: boolean;
}) {
  const [imgError, setImgError] = useState(false);
  const src = coverSrc(book);
  const title = displayTitle(book);
  const classes = ["book-cover", `book-cover--${variant}`, className].filter(Boolean).join(" ");
  const showPlaceholder = !src || imgError;
  if (hidePlaceholder && showPlaceholder) return null;

  return (
    <div className={classes} data-adult={book?.adult ? "1" : undefined}>
      {src && !imgError && (
        <img
          src={src}
          alt={decorative ? "" : title}
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => setImgError(true)}
        />
      )}
      {showPlaceholder && (
        <div className="book-cover__placeholder" aria-label={title}>
          <span className="p p--faint book-cover__placeholder-text">{title || "Untitled"}</span>
        </div>
      )}
    </div>
  );
}
