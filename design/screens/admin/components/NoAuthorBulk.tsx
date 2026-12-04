import React from "react"
import type { BookItem } from "../adminApi"
import { isUnknownAuthor } from "../../../authorIdentity"

// "No author (N)" on the Edit tab: the works the tools cannot use well (never suggested for a series, only paired in
// Dupes by title + text) listed together, so the author can be typed ONCE for several of them. Nothing is guessed:
// a "[가명일곱]" or "[가명/예시]" in a title is as often a PAIRING as an author, so the name always comes from the user.
// Each work is saved through the same PATCH /api/book/meta the Edit page uses (override + index refresh included).
export function noAuthorBooks(books: BookItem[]): BookItem[] {
  return books.filter(b => isUnknownAuthor(b.author))
}

export function NoAuthorBulk({ books, activeId, onOpen, onApplied }: {
  books: BookItem[]
  activeId: string | null
  onOpen: (id: string) => void
  onApplied: (id: string, patch: Partial<BookItem>) => void
}) {
  const [picked, setPicked] = React.useState<Set<string>>(new Set())
  const [name, setName] = React.useState("")
  const [busy, setBusy] = React.useState(false)
  const [note, setNote] = React.useState("")

  const toggle = (id: string) => setPicked(prev => {
    const next = new Set(prev)
    if (next.has(id)) next.delete(id); else next.add(id)
    return next
  })
  const allPicked = books.length > 0 && picked.size === books.length

  async function apply() {
    const author = name.trim()
    const ids = [...picked].filter(id => books.some(b => b.id === id))
    if (!author || ids.length === 0) return
    setBusy(true); setNote("")
    const results = await Promise.allSettled(ids.map(async id => {
      const res = await fetch("/api/book/meta", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id, author }),
      })
      if (!res.ok) throw new Error(String((await res.json().catch(() => ({}))).error || res.status))
      onApplied(id, { author })
      return id
    }))
    const failed = results.filter(r => r.status === "rejected").length
    setPicked(new Set(ids.filter((_, i) => results[i].status === "rejected")))
    setNote(failed
      ? `${ids.length - failed} saved, ${failed} failed -- they stay ticked, try again.`
      : `Set the author of ${ids.length} file${ids.length === 1 ? "" : "s"}.`)
    if (!failed) setName("")
    setBusy(false)
  }

  return (
    <div className="adm-noauthor">
      <div className="adm-noauthor__bar">
        <button type="button" className="adm-btn adm-btn--ghost adm-btn--sm"
          onClick={() => setPicked(allPicked ? new Set() : new Set(books.map(b => b.id)))}>
          {allPicked ? "Clear" : "Select all"}
        </button>
        <input className="adm-input adm-noauthor__name" placeholder="Author name" value={name}
          onChange={e => setName(e.target.value)} onKeyDown={e => { if (e.key === "Enter") void apply() }} />
        <button type="button" className="adm-btn adm-btn--primary adm-btn--sm"
          disabled={busy || !name.trim() || picked.size === 0} onClick={() => void apply()}>
          {busy ? "Saving…" : `Set author${picked.size ? ` (${picked.size})` : ""}`}
        </button>
      </div>
      {note && <p className="p p--faint p--sm adm-noauthor__note" role="status">{note}</p>}
      <div className="adm-book-list">
        {books.length === 0 && <div className="p p--faint p--compact adm-empty">Every file has an author.</div>}
        {books.map(b => (
          <div key={b.id} className={`adm-noauthor__row${activeId === b.id ? " is-active" : ""}`}>
            <input type="checkbox" aria-label={`Select ${b.title}`} checked={picked.has(b.id)} onChange={() => toggle(b.id)} />
            <button type="button" className="adm-book-row adm-noauthor__open" onClick={() => onOpen(b.id)}>
              <div className="p p--compact adm-book-row-title">{b.title}</div>
              <div className="p p--faint p--sm adm-book-row-meta">{b.id.split("_")[0]}{b.chapterCount ? ` · ${b.chapterCount}` : ""}</div>
            </button>
          </div>
        ))}
      </div>
    </div>
  )
}
