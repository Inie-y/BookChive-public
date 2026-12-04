// Pull down at the top of a list to load the app again, so what the PC synced shows up. Only for the installed app:
// a browser tab has its own pull-to-refresh, the Android app and the installed web app have none.
import React from "react"
import { appBridge } from "../data/nativeSpeech"
import { setCssVars } from "../dom-vars"
import { IconRefresh } from "../icons"

/** The pull (px of the indicator, half the finger's travel) that starts a refresh on release. */
export const PULL_TRIGGER = 56
const PULL_MAX = 80

const installedApp = () =>
  Boolean(appBridge()) || Boolean(window.matchMedia?.("(display-mode: standalone)").matches)

// A touch that starts in an open layer, a text field or a list scrolled down inside the page belongs to that, not to us.
function canStart(target: EventTarget | null): boolean {
  if (window.scrollY > 0) return false
  if (document.querySelector('[role="dialog"], .img-lightbox-overlay, .nav-toggle-panel, .popover')) return false
  for (let el = target instanceof Element ? target : null; el && el !== document.body; el = el.parentElement) {
    if (el.matches("input, textarea, [contenteditable=true]") || el.scrollTop > 0) return false
  }
  return true
}

export function PullToRefresh({ onRefresh = () => window.location.reload() }: { onRefresh?: () => void }) {
  const [pull, setPull] = React.useState(0)
  const [busy, setBusy] = React.useState(false)
  const box = React.useRef<HTMLDivElement>(null)
  const refresh = React.useRef(onRefresh)
  React.useEffect(() => { refresh.current = onRefresh })

  React.useEffect(() => {
    if (!installedApp()) return
    let start: { x: number; y: number } | null = null
    let pulled = 0
    let timer = 0
    const set = (px: number) => { pulled = px; setPull(px) }
    const onStart = (e: TouchEvent) => {
      const t = e.touches[0]
      start = !timer && e.touches.length === 1 && t && canStart(e.target) ? { x: t.clientX, y: t.clientY } : null
    }
    const onMove = (e: TouchEvent) => {
      const t = e.touches[0]
      if (!start || !t) return
      const dx = Math.abs(t.clientX - start.x)
      const dy = t.clientY - start.y
      // a sideways swipe, a second finger or a scrolled page ends this gesture
      if (e.touches.length > 1 || window.scrollY > 0 || (dx > 12 && dx > dy)) { start = null; set(0); return }
      set(Math.max(0, Math.min(PULL_MAX, (dy - 12) / 2)))
    }
    const onEnd = (e: TouchEvent) => {
      const go = e.type === "touchend" && start !== null && pulled >= PULL_TRIGGER
      start = null
      if (!go) { if (!timer) set(0); return }
      setBusy(true)
      set(PULL_TRIGGER)
      timer = window.setTimeout(() => refresh.current(), 150)     // the spinner is painted first
    }
    const options = { passive: true }
    window.addEventListener("touchstart", onStart, options)
    window.addEventListener("touchmove", onMove, options)
    window.addEventListener("touchend", onEnd, options)
    window.addEventListener("touchcancel", onEnd, options)
    return () => {
      window.clearTimeout(timer)
      window.removeEventListener("touchstart", onStart)
      window.removeEventListener("touchmove", onMove)
      window.removeEventListener("touchend", onEnd)
      window.removeEventListener("touchcancel", onEnd)
    }
  }, [])

  React.useLayoutEffect(() => { setCssVars(box.current, { "--pull": `${pull}px`, "--pull-turn": `${pull * 4}deg` }) }, [pull])

  if (pull <= 0) return null
  return (
    <div ref={box} className={`pull-refresh${busy ? " is-busy" : ""}`} role="status" aria-label={busy ? "Refreshing" : "Pull to refresh"}>
      <IconRefresh size={20} />
    </div>
  )
}
