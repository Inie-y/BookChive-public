// Horizontal swipe detection for touch lightboxes. Pure so it has an
// isolated answer sheet. Returns +1 (swipe left -> next), -1 (swipe right ->
// previous) or 0 when the gesture is a tap, too short, or mostly vertical.
export interface Point { x: number; y: number }

const MIN_DISTANCE = 48;

export function horizontalSwipe(start: Point, end: Point, minDistance = MIN_DISTANCE): -1 | 0 | 1 {
  const dx = end.x - start.x;
  const dy = end.y - start.y;
  if (Math.abs(dx) < minDistance || Math.abs(dx) <= Math.abs(dy)) return 0;
  return dx < 0 ? 1 : -1;
}
