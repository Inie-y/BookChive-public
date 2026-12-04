import type { ReactNode } from "react"

// The book's metadata, right under the title, as ONE quiet line of text that is editable in place: author ·
// subtitle · tags always, and date, views, source, fandom, pairing only when the book already has them
// (a field nobody filled in is simply not shown -- user 2026-10-14). Fields look like plain text and only show
// an outline-free tint when hovered or focused. Visibility is decided once per book (`known`), never by the live
// value, so clearing a field while typing does not make it vanish under the cursor.

export interface MetaLineFields {
  author: string; setAuthor: (v: string) => void
  subtitle: string; setSubtitle: (v: string) => void
  tags: string; setTags: (v: string) => void
  date: string; setDate: (v: string) => void
  viewCount: string; setViewCount: (v: string) => void
  source: string; setSource: (v: string) => void
  fandom: string; setFandom: (v: string) => void
  pairing: string; setPairing: (v: string) => void
  adult: boolean; setAdult: (v: boolean) => void
}

export interface MetaKnown {
  date: boolean; views: boolean; source: boolean; fandom: boolean; pairing: boolean; adult: boolean
}

function Inline({ label, value, onChange, placeholder, min = 3, max = 40 }: {
  label: string
  value: string
  onChange: (v: string) => void
  placeholder?: string
  min?: number
  max?: number
}) {
  const size = Math.min(max, Math.max(min, (value || placeholder || "").length + 1))
  return (
    <input
      className="meta-inline"
      aria-label={label}
      title={label}
      value={value}
      size={size}
      placeholder={placeholder}
      onChange={e => onChange(e.target.value)}
    />
  )
}

export function BookMetaLine({ fields: f, known }: { fields: MetaLineFields; known: MetaKnown }) {
  const parts: ReactNode[] = [
    <Inline key="author" label="Author" value={f.author} onChange={f.setAuthor} placeholder="Author" />,
    <Inline key="subtitle" label="Subtitle" value={f.subtitle} onChange={f.setSubtitle} placeholder="Subtitle" />,
    <Inline key="tags" label="Tags" value={f.tags} onChange={f.setTags} placeholder="Tags" />,
  ]
  if (known.date) parts.push(<Inline key="date" label="Date" value={f.date} onChange={f.setDate} placeholder="YYYY.MM.DD" min={10} />)
  if (known.views) {
    parts.push(
      <span key="views" className="meta-views">
        <Inline label="Views" value={f.viewCount} onChange={f.setViewCount} placeholder="0" min={4} />
        <span className="meta-unit" aria-hidden="true">views</span>
      </span>,
    )
  }
  if (known.fandom) parts.push(<Inline key="fandom" label="Fandom" value={f.fandom} onChange={f.setFandom} placeholder="Fandom" />)
  if (known.pairing) parts.push(<Inline key="pairing" label="Pairing" value={f.pairing} onChange={f.setPairing} placeholder="Pairing" />)
  if (known.source) parts.push(<Inline key="source" label="Source URL" value={f.source} onChange={f.setSource} placeholder="https://" max={28} />)
  if (known.adult) {
    parts.push(
      <button key="adult" type="button" className={`meta-adult${f.adult ? " is-on" : ""}`} aria-pressed={f.adult}
        onClick={() => f.setAdult(!f.adult)}>
        {f.adult ? "18+" : "Not 18+"}
      </button>,
    )
  }
  return (
    <div className="meta-line-wrap">
      <div className="meta-line">
        {parts.map(part => (
          <span className="meta-part" key={(part as { key: string }).key}>{part}</span>
        ))}
      </div>
    </div>
  )
}
