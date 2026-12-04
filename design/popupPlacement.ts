// Where a floating popup goes: next to its anchor, but always inside the visible area.
export interface Box { left: number; top: number; width: number; height: number }
export interface Anchor { x: number; top: number; bottom: number }

const clamp = (value: number, min: number, max: number): number => Math.min(Math.max(value, min), max)

// Above the anchor when it fits, else below, else pinned inside; centred on anchor.x, never past an edge.
export function placeNear(
  anchor: Anchor,
  size: { width: number; height: number },
  view: Box,
  margin = 8,
  gap = 8,
): { left: number; top: number } {
  const minLeft = view.left + margin
  const maxLeft = Math.max(minLeft, view.left + view.width - margin - size.width)
  const minTop = view.top + margin
  const maxTop = Math.max(minTop, view.top + view.height - margin - size.height)
  const above = anchor.top - gap - size.height
  const below = anchor.bottom + gap
  const wanted = above >= minTop ? above : below <= maxTop ? below : above
  return { left: clamp(anchor.x - size.width / 2, minLeft, maxLeft), top: clamp(wanted, minTop, maxTop) }
}

// The part of the page the user can see: the visual viewport (it shrinks when the keyboard opens), else the window.
export function visibleBox(): Box {
  const vv = typeof window !== "undefined" ? window.visualViewport : null
  if (vv) return { left: vv.offsetLeft, top: vv.offsetTop, width: vv.width, height: vv.height }
  return { left: 0, top: 0, width: window.innerWidth, height: window.innerHeight }
}
