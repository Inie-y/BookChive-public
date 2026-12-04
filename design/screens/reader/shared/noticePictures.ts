import { continueCoverOf } from "../../library/ContinueRows"

// The pictures of the playing notification: the same cover and author picture as the "Continue" banner. The lock screen
// is seen by others, so an adult work's cover is left out unless Settings > Adult images says to show them.
export function noticePictures(book: any): { cover: string; avatar: string } {
  const covered = !!book.adult && document.documentElement.dataset.adultImages !== "show"
  return { cover: covered ? "" : continueCoverOf(book), avatar: String(book.authorAvatar || "") }
}
