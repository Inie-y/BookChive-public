import React from "react"
import { apiFetch } from "../adminApi"

export interface PairingCandidate { key: string; forms: string[]; authors: number; books: number; status: "auto" | "approved" | "pending" | "rejected" }
type Decision = "approved" | "rejected"

// Pairing names learned from tags (server/core/pairing_learn.py). The ones few authors use wait here for a yes or no; the
// ones in use can be removed. Nothing is drawn while there is nothing to show. Reuses the "Ignored (N)" list look.
export function PairingReview({ setToast }: { setToast?: (message: string) => void }) {
  const [list, setList] = React.useState<PairingCandidate[]>([])
  const [open, setOpen] = React.useState<"" | "pending" | "used">("")
  React.useEffect(() => {
    let alive = true
    apiFetch("/api/pairings").then(d => { if (alive) setList(d.candidates || []) }).catch(() => { /* PC off: no section */ })
    return () => { alive = false }
  }, [])

  const decide = (key: string, decision: Decision) => {
    const before = list
    // The row moves at the click; a failed request puts it back.
    setList(prev => prev.map(c => c.key === key ? { ...c, status: decision } : c))
    apiFetch(`/api/pairings/${encodeURIComponent(key)}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ decision }),
    }).catch((e: any) => { setList(before); setToast?.(`Failed: ${e?.message || e}`) })
  }

  const section = (id: "pending" | "used", label: string, rows: PairingCandidate[]) => rows.length === 0 ? null : (
    <div className="adm-ignored">
      <button type="button" className="adm-btn adm-btn--ghost adm-btn--sm adm-ignored__toggle" aria-expanded={open === id}
        onClick={() => setOpen(v => v === id ? "" : id)}>
        {`${label} (${rows.length})`}
      </button>
      {open === id && (
        <div className="adm-ignored__body">
          {rows.map(c => (
            <div key={c.key} className="adm-ignored__row">
              <div className="adm-ignored__text">
                <span className="adm-ignored__title">{c.forms.join(" · ")}</span>
                <span className="p p--faint p--sm adm-ignored__sub">{`${c.books} files · ${c.authors} authors`}</span>
              </div>
              {id === "pending" && <button type="button" className="adm-btn adm-btn--ghost adm-btn--sm" onClick={() => decide(c.key, "approved")}>Add</button>}
              <button type="button" className="adm-btn adm-btn--ghost adm-btn--sm" onClick={() => decide(c.key, "rejected")}>
                {id === "pending" ? "Skip" : "Remove"}
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  )

  return (
    <>
      {section("pending", "New pairings", list.filter(c => c.status === "pending"))}
      {section("used", "Learned pairings", list.filter(c => c.status === "auto" || c.status === "approved"))}
    </>
  )
}
