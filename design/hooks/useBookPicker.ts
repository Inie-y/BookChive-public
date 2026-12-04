import React from "react"
import { apiSearchFiles } from "../data/libraryClient"

interface BookPickerItem {
  id?: string
  file_id?: string
  title?: string
  author?: string
  [key: string]: unknown
}

interface BookPickerResult {
  shown: BookPickerItem[]
  totalFiltered: number
  loading: boolean
  /** Author / tag keywords that complete what was typed (from /api/meta/facets, like the home search). */
  suggestions: string[]
}

const DEBOUNCE_MS = 250
const MAX_SUGGESTIONS = 6

interface Facets { authors: { name: string; count: number }[]; tags: string[] }

// Book search for the series pickers (New series, Add entry). It asks the SAME engine as the home search --
// /api/files/output (library index; title / author / tag) -- instead of downloading a capped list and filtering
// it in the browser: the old /api/books?limit=2000 fetch was slow and never saw books past the first 2000 (the
// library has ~3,900), so many works could not be found. An empty query lists the most recent books.
// A superseded request never overwrites a newer one's result.
// options.unassignedOnly: list only books that are in no series yet (one file belongs to one series), filtered by the server.
export function useBookPicker(query: string, limit: number, options: { unassignedOnly?: boolean } = {}): BookPickerResult {
  const unassignedOnly = !!options.unassignedOnly
  const [shown, setShown] = React.useState<BookPickerItem[]>([])
  const [total, setTotal] = React.useState(0)
  const [loading, setLoading] = React.useState(true)
  const [facets, setFacets] = React.useState<Facets | null>(null)

  React.useEffect(() => {
    fetch("/api/meta/facets").then(r => (r.ok ? r.json() : null)).then(d => { if (d) setFacets(d) }).catch(() => {})
  }, [])

  const q = query.trim()
  React.useEffect(() => {
    let cancelled = false
    setLoading(true)
    const timer = setTimeout(async () => {
      try {
        const { items, total: all } = unassignedOnly
          ? await apiSearchFiles(q, "all", limit, 0, "none")
          : await apiSearchFiles(q, "all", limit)
        if (!cancelled) { setShown(items); setTotal(all); setLoading(false) }
      } catch {
        if (!cancelled) setLoading(false)
      }
    }, q ? DEBOUNCE_MS : 0)
    return () => { cancelled = true; clearTimeout(timer) }
  }, [q, limit, unassignedOnly])

  const suggestions = React.useMemo(() => {
    const needle = q.toLowerCase()
    if (!needle || !facets) return []
    const rank = (name: string) => (name.toLowerCase().startsWith(needle) ? 0 : 1)
    const authors = (facets.authors || [])
      .filter(a => a.name.toLowerCase().includes(needle) && a.name.toLowerCase() !== needle)
      .sort((a, b) => rank(a.name) - rank(b.name) || b.count - a.count)
      .map(a => a.name)
    const tags = (facets.tags || [])
      .filter(t => t.toLowerCase().includes(needle) && t.toLowerCase() !== needle)
      .sort((a, b) => rank(a) - rank(b))
    return [...new Set([...authors, ...tags])].slice(0, MAX_SUGGESTIONS)
  }, [q, facets])

  return { shown, totalFiltered: total, loading, suggestions }
}
