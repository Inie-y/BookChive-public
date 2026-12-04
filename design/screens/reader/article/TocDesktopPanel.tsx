import { IconClose } from "../../../icons"
import { AdultMark, cleanAdultLabel, tocLabel } from "../../../components/LibraryCommon"

interface Props {
  book: any
  total: number
  idx: number
  readChapters: Set<string>
  setChapterIndex: (i: number) => void
  onClose: () => void
}

// Desktop-only counterpart to <TocSheet> (the mobile bottom-sheet TOC) --
// same chapter list, laid out as a docked side panel instead.
export function TocDesktopPanel({ book, total, idx, readChapters, setChapterIndex, onClose }: Props) {
  return (
    <aside className="toc-panel toc-panel--desktop">
      <div className="toc-panel__inner">
        <div className="toc-panel__head">
          <span>{book.title}</span>
          <button className="icon-btn" onClick={onClose}><IconClose size={14} /></button>
        </div>
        <ol className="toc-panel__list">
          {Array.from({ length: total }, (_, i) => {
            const k = `${book.id}::${i}`, read = readChapters.has(k), cur = i === idx
            return (
              <li key={i}>
                <button className={`toc-item ${cur ? "is-on" : ""} ${read ? "is-read" : ""}`}
                  onClick={() => setChapterIndex(i)}>
                  <span className="toc-num">{String(i + 1).padStart(2, "00")}</span>
                  <span>{Boolean(book.chapters?.[i]?.adult || book.chapterAdult?.[i]) && <AdultMark small />}{cleanAdultLabel(tocLabel(book, i))}</span>
                  {read && <span className="chapter-read">{"Read"}</span>}
                  {cur && !read && <span className="chapter-read">{"Now"}</span>}
                </button>
              </li>
            )
          })}
        </ol>
      </div>
    </aside>
  )
}
