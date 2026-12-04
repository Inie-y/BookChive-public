import React from "react"
import { IconBack } from "../icons"
import { AuthorAvatar } from "./AuthorAvatar"
import { StarRating } from "../star-rating"

// The head of a book's own page (Notes > a book, the work detail page): a big picture, the back arrow and the "..." on it,
// the author's round photo (or initial) at its lower left with the title, a meta line and the rating beside it. The picture
// is chosen like the Home "Continue" banner's (library/ContinueRows.tsx): the book's cover (series cover first), dimmed; an adult
// book's cover blurred; with no cover the author's photo blurred; with neither a colour taken from the title -- always the same
// one for the same title.
const TONE_COUNT = 6   // matches the .book-hero--tone[data-tone] rules in BookHero.css

function toneOf(title: string): number {
  let sum = 0
  for (const ch of title) sum = (sum * 31 + ch.codePointAt(0)!) >>> 0
  return sum % TONE_COUNT
}

interface BookHeroProps {
  toneKey: string                 // the book's title: picks the colour when there is no picture at all
  src?: string                    // the cover (continueCoverOf)
  adult?: boolean                 // an adult cover is never shown sharp
  avatar?: string                 // the author's photo ("" = the first letter of the title, as in the Continue banner)
  title: string
  source?: { label: string; sub?: string; href?: string }   // where it came from: a small dark tag above the title
  meta: string                    // "Author · 3 days ago · 27.7K · tag"
  rating?: number
  onRate?: (value: number) => void   // given: the stars can be pressed to change the rating
  onBack: () => void
  menu?: React.ReactNode          // the "..." trigger, drawn in the top-right corner
  onWho?: () => void              // pressing the photo + title (the book's reader, or the author's page)
}

export function BookHero({ toneKey, src = "", adult = false, avatar = "", title, source, meta, rating, onRate, onBack, menu, onWho }: BookHeroProps) {
  const [coverFailed, setCoverFailed] = React.useState(false)
  const [avatarFailed, setAvatarFailed] = React.useState(false)
  const hasCover = !!src && !coverFailed
  const hasAvatar = !!avatar && !avatarFailed
  const bgSrc = hasCover ? src : hasAvatar ? avatar : ""
  const blurred = adult || !hasCover
  return (
    <header className="book-hero">
      {bgSrc
        ? <img className={`book-hero__img${blurred ? " book-hero__img--blur" : ""}`} src={bgSrc} alt="" aria-hidden="true" referrerPolicy="no-referrer"
            onError={hasCover ? () => setCoverFailed(true) : () => setAvatarFailed(true)} />
        : <span className="book-hero__img book-hero--tone" data-tone={toneOf(String(toneKey))} aria-hidden="true" />}
      <span className="book-hero__scrim" aria-hidden="true" />
      <button type="button" className="icon-btn book-hero__back" aria-label="Back" onClick={onBack}>
        <IconBack size={18} />
      </button>
      {menu && <span className="book-hero__menu" onClick={e => e.stopPropagation()}>{menu}</span>}
      <div className="book-hero__who" role={onWho ? "button" : undefined} onClick={onWho}>
        {/* like the Continue banner: the author's photo, else the first letter of the TITLE */}
        <AuthorAvatar src={avatar} name={title} size={56} />
        <div className="book-hero__text">
          {source?.label && (source.href
            ? <a className="book-hero__source" href={source.href} target="_blank" rel="noopener noreferrer" onClick={e => e.stopPropagation()}>{source.label}{source.sub && <span className="book-hero__source-sub"> {source.sub}</span>}</a>
            : <span className="book-hero__source">{source.label}{source.sub && <span className="book-hero__source-sub"> {source.sub}</span>}</span>)}
          <div className="book-hero__title">{title}</div>
          {meta && <div className="book-hero__sub">{meta}</div>}
          {onRate ? (
            <div className="book-hero__stars" onClick={e => e.stopPropagation()}>
              <StarRating value={rating || 0} onChange={onRate} size={18} showText={(rating || 0) > 0} />
            </div>
          ) : rating !== undefined && rating > 0 && <div className="book-hero__rating">★ {rating.toFixed(1)}</div>}
        </div>
      </div>
    </header>
  )
}
