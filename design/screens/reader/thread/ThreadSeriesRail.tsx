import React from "react"
import { AdultMark, cleanAdultLabel } from "../../../components/LibraryCommon"
import { resolveImageUrl } from "../../../reader-utils"

// Desktop: the series stays beside the thread being read -- one picture row per thread, in reading order.
// A phone (and a narrow window) gets <ThreadSeriesSheet> from "Contents" instead.
export function ThreadSeriesRail({ members, currentId, readChapters, onOpen }: {
  members: any[]
  currentId: string
  readChapters?: Set<string>
  onOpen: (id: string) => void
}) {
  const listRef = React.useRef<HTMLOListElement>(null)
  // Open with the current thread in the middle of the list. Only the list scrolls, never the page. Again when the list
  // changes size: the stylesheet or the rest of the library list can arrive after the first render.
  React.useLayoutEffect(() => {
    const list = listRef.current
    if (!list) return
    const center = () => {
      const row = list.querySelector<HTMLElement>('[aria-current="true"]')
      if (row) list.scrollTop = row.offsetTop - (list.clientHeight - row.offsetHeight) / 2
    }
    center()
    if (typeof ResizeObserver === "undefined") return
    const observer = new ResizeObserver(center)
    observer.observe(list)
    return () => observer.disconnect()
  }, [currentId, members.length])
  const current = members.find(m => m.id === currentId)

  return (
    <aside className="series-rail" aria-label="Series">
      <div className="series-rail__head">
        <span className="series-rail__name">{current?.seriesTitle || "Series"}</span>
        <span className="p p--faint p--sm tnum">{`${members.indexOf(current) + 1} / ${members.length}`}</span>
      </div>
      <ol className="series-rail__list" ref={listRef}>
        {members.map(m => {
          const isCurrent = m.id === currentId
          const picture = m.previewImages?.[0]
          const read = readChapters?.has(`${m.id}::0`)
          return (
            <li key={m.id}>
              <button type="button" className={`series-rail__row${read ? " is-read" : ""}`}
                aria-current={isCurrent ? "true" : undefined}
                onClick={() => { if (!isCurrent) onOpen(m.id) }}>
                <span className="series-rail__thumb" data-adult={m.adult ? "1" : undefined}>
                  {picture && <img src={resolveImageUrl(picture, m.id, m.imageBase || "")} alt="" loading="lazy" referrerPolicy="no-referrer" />}
                </span>
                <span className="series-rail__text">
                  <span className="series-rail__title">
                    {m.adult && <AdultMark small />}
                    {cleanAdultLabel(m.title || m.excerpt || "")}
                  </span>
                  <span className="p p--faint p--sm tnum">
                    {[m.tweetCount ? `${m.tweetCount} tweets` : "", read ? "Read" : ""].filter(Boolean).join(" · ")}
                  </span>
                </span>
              </button>
            </li>
          )
        })}
      </ol>
    </aside>
  )
}
