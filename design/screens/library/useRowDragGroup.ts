import React from "react"
import { planGroup } from "../../data/seriesGroupClient"

// Desktop: drag a library row onto another row to group them (opens the same dialog the
// select bar's "Group" button opens). `enabled` is false on phones, where dragging fights
// scrolling -- they keep the select bar. Dragging a SELECTED row in select mode carries the
// whole selection. A drop is only offered when planGroup() accepts the pair (two different
// series rows, or a row on itself, show no highlight and no drop cursor).
export function useRowDragGroup({ books, selected, enabled, onGroup }: {
  books: any[]
  selected: Set<unknown>
  enabled: boolean
  onGroup: (books: any[]) => void
}) {
  const dragId = React.useRef<string | null>(null)
  const [overId, setOverId] = React.useState<string | null>(null)

  function groupFor(sourceId: string | null, targetId: string): any[] | null {
    if (!sourceId) return null
    const dragged = selected.has(sourceId) && selected.size > 1
      ? books.filter(b => selected.has(b.id))
      : books.filter(b => b.id === sourceId)
    const target = books.find(b => b.id === targetId)
    if (!target || !dragged.length || dragged.some(b => b.id === targetId)) return null
    const list = [target, ...dragged]   // target first: it names a new series
    return planGroup(list).mode === "blocked" ? null : list
  }

  function reset() { dragId.current = null; setOverId(null) }

  function dndFor(book: any): Record<string, any> {
    if (!enabled) return {}
    return {
      draggable: true,
      onDragStart: (e: React.DragEvent) => {
        dragId.current = book.id
        e.dataTransfer.effectAllowed = "move"
        e.dataTransfer.setData("text/plain", book.id)
      },
      onDragOver: (e: React.DragEvent) => {
        if (!groupFor(dragId.current, book.id)) { if (overId === book.id) setOverId(null); return }
        e.preventDefault()
        e.dataTransfer.dropEffect = "move"
        if (overId !== book.id) setOverId(book.id)
      },
      // dragleave also fires when the pointer crosses a child element (and Safari sends no
      // relatedTarget), so only clear once the pointer is really outside the row's box.
      onDragLeave: (e: React.DragEvent) => {
        const r = e.currentTarget.getBoundingClientRect()
        const outside = e.clientX <= r.left || e.clientX >= r.right || e.clientY <= r.top || e.clientY >= r.bottom
        if (outside) setOverId(prev => (prev === book.id ? null : prev))
      },
      onDrop: (e: React.DragEvent) => {
        e.preventDefault()
        const list = groupFor(dragId.current, book.id)
        reset()
        if (list) onGroup(list)
      },
      onDragEnd: reset,
      ...(overId === book.id ? { "data-drop-target": "true" } : {}),
    }
  }

  return { dndFor }
}
