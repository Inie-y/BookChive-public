import React from "react";

// Shared state/logic for a single book's action panel -- the rating. Extracted
// 2026-08-29 after FeedCardActionPanel (now in FeedCardMoreMenu.tsx: the
// Library list's "..." popup) was first built by porting BookActionSheet's own
// state verbatim. The comments moved out on 2026-10-23: they are a list now
// (components/CommentList.tsx) saved straight from the book's own `comments`.
export function useBookActionState(
  book: any,
  opts: {
    setRating?: (bookId: string, rating: number) => void;
  } = {},
) {
  const [localRating, setLocalRating] = React.useState(Number(book?.rating || 0));

  React.useEffect(() => {
    setLocalRating(Number(book?.rating || 0));
  }, [book?.id, book?.rating]);

  function handleRatingChange(next: number) {
    setLocalRating(next);
    opts.setRating?.(book.id, next);
  }

  return { localRating, handleRatingChange };
}
