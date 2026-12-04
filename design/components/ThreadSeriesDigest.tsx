import React from "react"
import { SeriesMembersContext, SeriesSortContext } from "./seriesMembers"
import { sortBooks } from "./bookSort"
import { FeedImageStrip } from "./FeedImageStrip"
import { FeedCardRatingMemo } from "./FeedCardMemo"
import { FeedCardMoreMenu } from "./FeedCardMoreMenu"
import { useUnsaved } from "../data/offline"
import { useHoldForMenu } from "../hooks/useHoldForMenu"

const firstLine = (s: unknown) => String(s ?? "").split(/\r?\n/).map(l => l.replace(/\s+/g, " ").trim()).find(Boolean) ?? ""

/** The threads of a series in the Library's sort order: the `max` the card shows (two: user 2026-12-01, four made a card as
 *  tall as the screen), and how many are left. */
export function threadSeriesView(list: any[], seriesId: string, sortKey: string, max = 2): { shown: any[]; rest: number } {
  const members = (list || []).filter(b => b.seriesId === seriesId && b.contentKind === "thread")
  const sorted = sortBooks(members, sortKey, { withinSeries: true })
  const shown = sorted.slice(0, max)
  return { shown, rest: sorted.length - shown.length }
}

/** How a thread looks in a list, alone or in a series: its first tweet's picture (or GIF) beside its text and the tweet
 *  count. `onOpen` when the preview is its own target (a series row); a single thread's whole card already opens it. */
export function ThreadPreview({ thread, onOpen }: { thread: any; onOpen?: () => void }) {
  const picture = thread.previewImages?.[0]
  const text = String(thread.excerpt || "").trim() || (picture ? "" : firstLine(thread.title))
  const open = (e: React.SyntheticEvent) => { e.stopPropagation(); onOpen?.() }
  return (
    <div
      className="thread-row__open"
      {...(onOpen ? {
        role: "button", tabIndex: 0, onClick: open,
        onKeyDown: (e: React.KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(e) } },
      } : {})}
    >
      {picture && (
        <span className="thread-row__media">
          <FeedImageStrip book={{ ...thread, previewImages: [picture] }} />
        </span>
      )}
      <span className="thread-row__body">
        {text && <span className="p p--soft p--sm thread-row__text">{text}</span>}
        {(thread.tweetCount || 0) > 1 && <span className="p p--faint p--sm tnum">{thread.tweetCount} tweets</span>}
      </span>
    </div>
  )
}

/** One thread of the series: its preview, then ITS OWN rating and comments (a thread's content is its own, so they are
 *  not the series'), and its own "..." menu. */
function ThreadRow({ thread, menu, onOpenThread }: { thread: any; menu: any; onOpenThread: (id: string) => void }) {
  const unsaved = useUnsaved(thread.id)
  const hold = useHoldForMenu(":scope > .thread-row__more .feed-card__more")
  return (
    <div className={`thread-row${unsaved ? " is-unsaved" : ""}`} {...hold}>
      <ThreadPreview thread={thread} onOpen={() => onOpenThread(thread.id)} />
      <span className="thread-row__more"><FeedCardMoreMenu book={thread} {...menu} /></span>
      <FeedCardRatingMemo rating={thread.rating} comments={thread.comments} />
    </div>
  )
}

/** A thread series card body: every shown thread is the same row, then "+N more". */
export function ThreadSeriesDigest({ book, onOpenThread, renderMore, menu }: {
  book: any
  onOpenThread: (id: string) => void
  renderMore: (rest: number) => React.ReactNode
  menu: any
}) {
  const list = React.useContext(SeriesMembersContext)
  const sortKey = React.useContext(SeriesSortContext)
  const { shown, rest } = React.useMemo(() => threadSeriesView(list, book.seriesId, sortKey), [list, book.seriesId, sortKey])
  if (!shown.length) return null
  return (
    <div className="feed-card__digest">
      {shown.map(t => <ThreadRow key={t.id} thread={t} menu={menu} onOpenThread={onOpenThread} />)}
      {rest > 0 && renderMore(rest)}
    </div>
  )
}
