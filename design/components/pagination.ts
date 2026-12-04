// Page numbers for the series list pager: every page when there are few, otherwise the first, the last and
// the current page with its neighbours, with "…" where pages are skipped.

export type PageItem = number | "…"

/** Page number typed into the jump box: digits only, clamped to 1..total. null = nothing usable was typed. */
export function clampPage(text: string, total: number): number | null {
  const n = parseInt(text.trim(), 10)
  if (!Number.isFinite(n)) return null
  return Math.min(total, Math.max(1, n))
}

export function pageWindow(current: number, total: number): PageItem[] {
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1)
  const wanted = new Set<number>([1, total, current - 1, current, current + 1])
  const pages = [...wanted].filter(n => n >= 1 && n <= total).sort((a, b) => a - b)
  const out: PageItem[] = []
  pages.forEach((n, i) => {
    if (i > 0 && n - pages[i - 1] > 1) out.push("…")
    out.push(n)
  })
  return out
}
