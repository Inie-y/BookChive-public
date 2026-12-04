import { useEffect, useState } from "react"
import { clampPage, pageWindow } from "./pagination"

/** Replaces the number row while open: type a page, Enter (or Go) jumps, Escape (or ×) closes. */
function JumpBox({ page, totalPages, onPage, onClose }: {
  page: number
  totalPages: number
  onPage: (page: number) => void
  onClose: () => void
}) {
  const [text, setText] = useState("")
  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const target = clampPage(text, totalPages)
    if (target !== null && target !== page) onPage(target)
    onClose()
  }
  return (
    <form className="pager__jump" onSubmit={submit}>
      <input
        className="pager__input tnum"
        type="text"
        inputMode="numeric"
        autoComplete="off"
        autoFocus
        aria-label={`Go to page, 1 to ${totalPages}`}
        placeholder={String(page)}
        value={text}
        onChange={e => setText(e.target.value.replace(/\D/g, ""))}
        onKeyDown={e => { if (e.key === "Escape") onClose() }}
      />
      <span className="pager__total tnum" aria-hidden="true">/ {totalPages}</span>
      <button type="submit" className="pager__btn pager__go">Go</button>
      <button type="button" className="pager__btn" aria-label="Cancel" onClick={onClose}>×</button>
    </form>
  )
}

export function Pager({ page, totalPages, onPage, label = "Pages" }: {
  page: number
  totalPages: number
  onPage: (page: number) => void
  /** accessible name of the nav landmark, e.g. "Series pages" */
  label?: string
}) {
  const [jumping, setJumping] = useState(false)
  // Any page change (a number, an arrow, the jump itself) closes the box.
  useEffect(() => { setJumping(false) }, [page])
  if (totalPages <= 1) return null
  if (jumping) {
    return (
      <nav className="pager" aria-label={label}>
        <JumpBox page={page} totalPages={totalPages} onPage={onPage} onClose={() => setJumping(false)} />
      </nav>
    )
  }
  return (
    <nav className="pager" aria-label={label}>
      <button
        type="button"
        className="pager__btn"
        aria-label="Previous page"
        disabled={page <= 1}
        onClick={() => onPage(page - 1)}
      >
        ‹
      </button>
      {pageWindow(page, totalPages).map((item, i) =>
        item === "…" ? (
          // A skipped range: tap it to type the page you want instead of stepping one by one.
          <button
            key={`gap${i}`}
            type="button"
            className="pager__btn pager__gap"
            aria-label="Jump to a page"
            onClick={() => setJumping(true)}
          >
            …
          </button>
        ) : (
          <button
            key={item}
            type="button"
            className="pager__btn tnum"
            aria-label={`Page ${item}`}
            aria-current={item === page ? "page" : undefined}
            onClick={() => onPage(item)}
          >
            {item}
          </button>
        ),
      )}
      <button
        type="button"
        className="pager__btn"
        aria-label="Next page"
        disabled={page >= totalPages}
        onClick={() => onPage(page + 1)}
      >
        ›
      </button>
    </nav>
  )
}
