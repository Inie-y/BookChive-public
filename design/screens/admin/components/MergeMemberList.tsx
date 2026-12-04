import { formatViewCount } from "../../../utils"
import { bookMetaRows, type MergeSuggestion } from "./mergeSuggestions"

// The members of one merge suggestion as a checklist: title, subtitle, size and date are visible on the card
// itself (no Details popover), and a member can be unticked to leave it out of the series. Members that are
// already in a registered series (add-to-series cards) are shown ticked and locked.

export function MergeMemberList({ sg, excluded, disabled, onToggle }: {
  sg: MergeSuggestion
  excluded: ReadonlySet<string>
  disabled: boolean
  onToggle: (sg: MergeSuggestion, fileId: string) => void
}) {
  const fresh = new Set(sg.new_book_ids ?? [])
  const isAdd = sg.kind === 'add-to-series'
  return (
    <ul className="adm-merge-titles adm-merge-members">
      {bookMetaRows(sg).map(bm => {
        const locked = isAdd && !fresh.has(bm.file_id)
        const meta = [bm.charCount ? `${formatViewCount(bm.charCount)} chars` : "", bm.date].filter(Boolean).join(" · ")
        return (
          <li key={bm.file_id} className="p p--faint p--sm">
            <label className="adm-merge-member">
              <input
                type="checkbox"
                checked={locked || !excluded.has(bm.file_id)}
                disabled={locked || disabled}
                onChange={() => onToggle(sg, bm.file_id)}
              />
              <span className="adm-merge-member-title">{bm.title || bm.file_id}</span>
              {bm.subtitle ? <span className="adm-merge-member-sub">{bm.subtitle}</span> : null}
              {meta ? <span className="adm-merge-member-meta">{meta}</span> : null}
              {isAdd && fresh.has(bm.file_id) ? <span className="adm-merge-new-tag">new</span> : null}
            </label>
          </li>
        )
      })}
    </ul>
  )
}
