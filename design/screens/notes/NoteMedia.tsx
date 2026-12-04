// A saved picture on the Notes screen. A saved GIF plays in the large view; in the list it is its still picture, or the
// clip's first frame when it has none.
import { VIDEO_SRC_RE } from "../../reader-media"

export function NoteThumb({ src, className }: { src: string; className?: string }) {
  return VIDEO_SRC_RE.test(src)
    ? <video className={className} data-revealable="1" src={src} muted playsInline preload="metadata" />
    : <img className={className} data-revealable="1" src={src} alt="" loading="lazy" referrerPolicy="no-referrer" />
}

export function NoteLargeMedia({ item }: { item: { imageUrl: string; videoUrl?: string } | undefined }) {
  if (!item) return null
  const src = item.videoUrl || item.imageUrl
  return VIDEO_SRC_RE.test(src)
    ? <video className="img-lightbox-img" src={src} controls autoPlay loop muted playsInline onClick={e => e.stopPropagation()} />
    : <img className="img-lightbox-img" src={src} alt="" referrerPolicy="no-referrer" onClick={e => e.stopPropagation()} />
}
