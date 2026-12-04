import React from "react"
import { resolveImageUrl } from "../reader-utils"
import { gifVideoFor } from "../gifMedia"
import { autoplayGifsOn } from "../autoplayGifs"

// A GIF preview: the poster until the card is on screen, then the clip plays once; leaving the screen rewinds it.
function FeedGif({ poster, src }: { poster: string; src: string }) {
  const ref = React.useRef<HTMLVideoElement>(null)
  const [failed, setFailed] = React.useState(false)
  React.useEffect(() => {
    const el = ref.current
    if (!el) return
    const obs = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting && autoplayGifsOn()) el.play().catch(() => {})   // a browser may refuse; the poster stays
        else { el.pause(); el.currentTime = 0 }
      },
      { threshold: 0.5 },
    )
    obs.observe(el)
    return () => obs.disconnect()
  }, [failed])
  if (failed) return <img src={poster} alt="" loading="lazy" referrerPolicy="no-referrer" />
  return <video ref={ref} src={src} poster={poster} muted playsInline preload="none" onError={() => setFailed(true)} />
}

// Adult works never get a video here: the adult cover/hide rules only know <img> (design/css/adult-images.css).
export function FeedImageStrip({ book }: { book: any }) {
  const imgs = (book.previewImages || []).slice(0, 3)
  if (!imgs.length) return null
  const resolve = (url: string) => resolveImageUrl(url, book.id, book.imageBase || "")
  return (
    <div className={`feed-card__image-strip feed-card__image-strip--${imgs.length}`} data-adult={book.adult ? "1" : undefined}>
      {imgs.map((url: any, i: number) => {
        const clip = book.adult ? null : gifVideoFor(url)
        return clip
          ? <FeedGif key={i} poster={resolve(url)} src={resolve(clip)} />
          : <img key={i} src={resolve(url)} alt="" loading="lazy" referrerPolicy="no-referrer" />
      })}
    </div>
  )
}
