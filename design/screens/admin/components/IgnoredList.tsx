import React from "react"
import { LoadingPrimitive } from "../../../components/LoadingPrimitive"

export interface IgnoredItem { key: string; title: string; sub?: string }

// "Ignored (N)" disclosure at the bottom of a tab (Dupes: "Not duplicates", Merge: "Ignore"). A mistaken click is undone
// where it was made, not in Settings: open the list, press Restore, the item is back. Collapsed by default so it stays
// out of the way. `count` may be unknown (undefined) until the list has been loaded once; `onOpen` loads it lazily.
export function IgnoredList({ items, count, loading = false, onOpen, onRestore, label = "Ignored" }: {
  items: IgnoredItem[]
  count?: number
  loading?: boolean
  onOpen?: () => void
  onRestore: (key: string) => void
  label?: string
}) {
  const [open, setOpen] = React.useState(false)
  const shown = count ?? items.length
  const toggle = () => {
    const next = !open
    setOpen(next)
    if (next) onOpen?.()
  }
  return (
    <div className="adm-ignored">
      <button type="button" className="adm-btn adm-btn--ghost adm-btn--sm adm-ignored__toggle" aria-expanded={open} onClick={toggle}>
        {count === undefined && items.length === 0 ? label : `${label} (${shown})`}
      </button>
      {open && (
        <div className="adm-ignored__body">
          {loading && items.length === 0 && <LoadingPrimitive />}
          {!loading && items.length === 0 && <p className="p p--faint p--compact">Nothing ignored.</p>}
          {items.map(item => (
            <div key={item.key} className="adm-ignored__row">
              <div className="adm-ignored__text">
                <span className="adm-ignored__title">{item.title}</span>
                {item.sub && <span className="p p--faint p--sm adm-ignored__sub">{item.sub}</span>}
              </div>
              <button type="button" className="adm-btn adm-btn--ghost adm-btn--sm" onClick={() => onRestore(item.key)}>
                Restore
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
