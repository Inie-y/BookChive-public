// "Display size": the whole screen (text and margins together) larger or smaller on a phone or tablet, by changing how
// many CSS pixels the viewport is wide. Kept on this device only: a size that suits the phone does not suit the PC.

const KEY = "bc_display_scale"
export const DISPLAY_SCALES = [0.8, 0.9, 1, 1.1, 1.2]

/** The viewport meta content for a scale on a screen `width` CSS pixels wide. */
export function viewportContent(scale: number, width: number): string {
  if (scale === 1 || !(width > 0)) return "width=device-width, initial-scale=1, viewport-fit=cover"
  return `width=${Math.round(width / scale)}, initial-scale=${scale}, minimum-scale=${scale}, viewport-fit=cover`
}

export function loadDisplayScale(): number {
  try {
    const saved = Number(localStorage.getItem(KEY))
    return DISPLAY_SCALES.includes(saved) ? saved : 1
  } catch {
    return 1
  }
}

/** Only a touch device reads the viewport meta; elsewhere the setting would do nothing (a PC has the browser's zoom). */
export const canScaleDisplay = (): boolean => !!window.matchMedia?.("(pointer: coarse)").matches

export function applyDisplayScale(scale = loadDisplayScale()): void {
  if (!canScaleDisplay()) return
  document.querySelector('meta[name="viewport"]')?.setAttribute("content", viewportContent(scale, window.screen.width))
}

export function saveDisplayScale(scale: number): void {
  try { localStorage.setItem(KEY, String(scale)) } catch { /* kept for this visit only */ }
  applyDisplayScale(scale)
}
