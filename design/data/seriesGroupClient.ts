import { displayTitle } from "../utils"
import { postJson } from "../screens/panels"

// "Group as series" from the Library select mode. The list shows ONE row per series, so a
// selected row with seriesId + seriesCount > 1 stands for the whole series; everything
// else is a loose book. Combining two series is the series merge, not this action.
export type GroupPlan =
  | { mode: "new"; fileIds: string[]; title: string; author: string }
  | { mode: "add"; fileIds: string[]; seriesId: string; seriesTitle: string; seriesCount: number }
  | { mode: "blocked"; reason: string }

const isSeriesRow = (b: any) => Boolean(b?.seriesId) && (b?.seriesCount || 0) > 1

export function planGroup(selected: any[]): GroupPlan {
  if (!selected.length) return { mode: "blocked", reason: "Select books first" }
  const seriesRows = selected.filter(isSeriesRow)
  const loose = selected.filter(b => !isSeriesRow(b))
  const seriesIds = new Set(seriesRows.map(b => b.seriesId))
  if (seriesIds.size > 1) return { mode: "blocked", reason: "Two series selected — combine them with Series merge" }
  if (seriesIds.size === 1) {
    if (!loose.length) return { mode: "blocked", reason: "Select the books to add to this series too" }
    const rep = seriesRows[0]
    return {
      mode: "add",
      fileIds: loose.map(b => b.id),
      seriesId: rep.seriesId,
      seriesTitle: rep.seriesTitle || displayTitle(rep),
      seriesCount: rep.seriesCount,
    }
  }
  return { mode: "new", fileIds: loose.map(b => b.id), title: displayTitle(loose[0]), author: loose[0].author || "" }
}

export interface GroupRequest { fileIds: string[]; title?: string; author?: string; seriesId?: string }

// One request (create + add must not be able to half-apply when queued from the web).
// postJson announces the "Queued" toast itself on a 202; `queued` tells the caller the
// change is not applied yet, so it should not pretend the list already changed.
export async function apiGroupSeries(req: GroupRequest): Promise<{ queued: boolean; result: any }> {
  const result = await postJson("/api/series/group", {
    file_ids: req.fileIds, title: req.title, author: req.author, series_id: req.seriesId,
  })
  return { queued: Boolean(result?.queued), result }
}

// The Edit page's other two series writes. Both are on the Worker's queueable list, so from the phone they may answer
// "queued" -- the caller then leaves its list alone (the change is not applied yet).
export async function apiRemoveFromSeries(seriesId: string, fileId: string): Promise<{ queued: boolean }> {
  const result = await postJson("/api/series/books/remove", { series_id: seriesId, file_id: fileId })
  return { queued: Boolean(result?.queued) }
}

// Dissolves the grouping only: the member files stay in the library untouched (api/series.py::series_delete_route).
export async function apiDeleteSeries(seriesId: string): Promise<{ queued: boolean }> {
  const result = await postJson("/api/series/delete", { id: seriesId })
  return { queued: Boolean(result?.queued) }
}
