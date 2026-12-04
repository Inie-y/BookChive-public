import React from "react"
import { setCssVars } from "../../../dom-vars"
import { useIsDesktop } from "../../../hooks/useIsDesktop"
import type { SeriesNeighbor } from "../shared/seriesChapterResolver"
import { justResized } from "../shared/useScrollHide"

type GoChapter = (nextIdx: number, fromEnd?: boolean) => void

// Edge-pull chapter nav thresholds — [Reader Edge-Nav P1] a single wheel
// tick or a quick touch flick at the very top/bottom used to be enough to
// flip chapters (e.g. just scrolling normally to the last line of a short
// chapter). These require the pull to be *sustained* (held for EDGE_HOLD_MS)
// and to cover real distance before it commits, so it reads as a deliberate
// "pull past the edge" gesture rather than an artifact of ordinary scrolling.
const EDGE_HOLD_MS        = 450
const EDGE_WHEEL_PULL_PX  = 60
const EDGE_WHEEL_GAP_MS   = 220
const EDGE_TOUCH_PULL_PX  = 70

// Keyboard chapter-cross double-press window — [Reader Edge-Nav P2] arrow
// keys (scroll mode) and Space/PageUp/PageDown (page mode, at the last/first
// page) used to flip chapters on a single press, same "too easy" problem as
// the gesture-based edge nav. A second same-direction press within this
// window is required to actually commit the switch.
const KEY_DOUBLE_PRESS_MS = 500

// Shared scroll-edge thresholds -- used by both onWheelNav (below) and the
// scroll-mode Space-key guard in onKey, so a wheel tick and a Space press
// agree on what counts as "actually at the edge" (devlogs/TODO.md [Bug]
// scroll-mode Space couldn't tell "just scrolling" from "chapter-cross
// intent", because the Space branch had no edge check at all, unlike wheel/
// touch/page-mode paging).
function atScrollTopEdge(): boolean {
  return window.scrollY <= 2
}
function atScrollBottomEdge(): boolean {
  return window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 6
}

interface UseReaderNavigationInput {
  // Part of the chapter-position reset key: a volume hop can land on the same
  // chapter number in a different book, which `idx` alone would not notice.
  bookId?: string
  idx: number
  total: number
  pageMode: string
  setChapterIndex: (i: number) => void
  setToast?: (msg: string) => void
  fontScale: number
  chapterHighlights: any[]
  settingsOpen: boolean
  tocOpen: boolean
  readerMenuOpen: boolean
  // CSS layout vars (applied to pageRef)
  readerPad: number
  readerParaGap: number
  readerLineHeight: number
  readerLetterSpacing: number
  // Neighboring volumes of the same series (see seriesChapterResolver.ts).
  // At this entry's first/last chapter, prev/next hand off to them instead of
  // reporting a dead end.
  seriesNeighbors?: { prev: SeriesNeighbor | null; next: SeriesNeighbor | null }
  onCrossSeries?: (dir: "next" | "prev", neighbor: SeriesNeighbor) => void
}

interface UseReaderNavigationResult {
  pageRef: React.RefObject<HTMLDivElement | null>
  topbarRef: React.RefObject<HTMLElement | null>
  scrollPct: number
  pageInfo: { current: number; total: number }
  chromeHidden: boolean
  goChapter: GoChapter
  goPage: (delta: number) => void
  handleNextClick: () => void
  handlePrevClick: () => void
  handleBodyClick: (e: React.MouseEvent) => void
  chapterPct: number
  totalPct: number
}

export function useReaderNavigation({
  bookId, idx, total, pageMode, setChapterIndex, setToast, fontScale, chapterHighlights,
  settingsOpen, tocOpen, readerMenuOpen,
  readerPad, readerParaGap, readerLineHeight, readerLetterSpacing,
  seriesNeighbors, onCrossSeries,
}: UseReaderNavigationInput): UseReaderNavigationResult {

  // Reactive (not the one-shot isMobileViewport()) so rotating a device or
  // resizing across the 768px breakpoint mid-session updates the base
  // reader font-size below, not just on first mount (user request,
  // 2026-09-04: "글씨체 좀 더 작아도 돼 mobile에서").
  const isDesktop = useIsDesktop()

  // ── Stable refs (avoid stale closures in event listeners) ──────────────────
  const idxRef          = React.useRef(idx);       idxRef.current          = idx
  const totalRef        = React.useRef(total);     totalRef.current        = total
  const pageModeRef     = React.useRef(pageMode);  pageModeRef.current     = pageMode
  const settingsOpenRef = React.useRef(settingsOpen); settingsOpenRef.current = settingsOpen
  const tocOpenRef      = React.useRef(tocOpen);      tocOpenRef.current      = tocOpen
  const menuOpenRef     = React.useRef(readerMenuOpen); menuOpenRef.current   = readerMenuOpen
  const setToastRef     = React.useRef(setToast);  setToastRef.current     = setToast
  const neighborsRef    = React.useRef(seriesNeighbors); neighborsRef.current = seriesNeighbors
  const crossSeriesRef  = React.useRef(onCrossSeries);   crossSeriesRef.current  = onCrossSeries

  // ── State ──────────────────────────────────────────────────────────────────
  const [scrollPct, setScrollPct] = React.useState(0)
  const [pageInfo,  setPageInfo]  = React.useState({ current: 0, total: 1 })
  // Mirrors topbarRef's page-bar--hidden toggling below, but as real state --
  // .read-foot's className is dynamic (also depends on audioState), unlike
  // the topbar's static className, so it can't rely on the same imperative
  // classList approach without React clobbering it on the next re-render.
  const [chromeHidden, setChromeHidden] = React.useState(false)

  // ── DOM refs ────────────────────────────────────────────────────────────────
  const pageRef               = React.useRef<HTMLDivElement>(null)
  const topbarRef             = React.useRef<HTMLElement>(null)
  const scrollTrackRef        = React.useRef({ last: 0 })
  const continuousCooldownRef = React.useRef(false)
  const touchStartYRef        = React.useRef<number | null>(null)
  const touchStartTimeRef     = React.useRef<number | null>(null)
  // The chapter that should open on its LAST page (page mode, entered by going back).
  // Tied to a chapter number, not a bare flag, so it can never be left armed for a
  // later, unrelated chapter change.
  const openAtEndOfRef        = React.useRef<number | null>(null)
  const navAttemptRef        = React.useRef<{ action: "next" | "prev" | null; time: number }>({ action: null, time: 0 })

  // A held key auto-repeats "keydown" at OS speed — ignored entirely so
  // holding a key can never masquerade as two separate presses; only a
  // genuine release-then-press-again within KEY_DOUBLE_PRESS_MS commits.
  function attemptChapterCross(action: "next" | "prev", isRepeat: boolean) {
    if (isRepeat) return false
    const now = performance.now()
    const last = navAttemptRef.current
    if (last.action === action && now - last.time <= KEY_DOUBLE_PRESS_MS) {
      navAttemptRef.current = { action: null, time: 0 }
      return true
    }
    navAttemptRef.current = { action, time: now }
    return false
  }

  // At an entry's first/last chapter: hop to the neighboring volume of the same
  // series. Returns true when it handled the press (crossed, or asked for the
  // confirming second press), false when there is no neighbor so the caller
  // shows its usual "No next/previous chapter". Reads refs only, so it is safe
  // from the long-lived keyboard listener. `gated` = keyboard: same double-press
  // guard as a chapter switch, since a volume jump is an even bigger move.
  function crossVolume(dir: "next" | "prev", gated = false, isRepeat = false): boolean {
    const neighbor = dir === "next" ? neighborsRef.current?.next : neighborsRef.current?.prev
    const cross = crossSeriesRef.current
    if (!neighbor || !cross) return false
    if (gated && !attemptChapterCross(dir, isRepeat)) {
      if (!isRepeat) setToastRef.current?.(dir === "next" ? "Press again to go to the next volume" : "Press again to go to the previous volume")
      return true
    }
    cross(dir, neighbor)
    setToastRef.current?.(dir === "next" ? "Moving to next volume" : "Moving to previous volume")
    return true
  }

  // ── goChapter ───────────────────────────────────────────────────────────────
  // Only says WHICH chapter and where to enter it. Where the reader ends up is
  // decided in one place, the chapter-change layout effect below, so the TOC,
  // resume banner, audio auto-advance and volume hop (which call setChapterIndex
  // directly) behave exactly like the buttons and keys.
  const goChapterRef = React.useRef<GoChapter>(null!)
  function goChapter(nextIdx: number, fromEnd = false) {
    openAtEndOfRef.current = fromEnd ? nextIdx : null
    setChapterIndex(nextIdx)
  }
  goChapterRef.current = goChapter

  // ── Page mode: horizontal paging ───────────────────────────────────────────
  React.useEffect(() => {
    if (pageMode !== "page" || !pageRef.current) return
    const el = pageRef.current
    function update() {
      const t = Math.max(1, Math.ceil(el.scrollWidth / el.clientWidth))
      setPageInfo({ current: Math.round(el.scrollLeft / el.clientWidth), total: t })
    }
    requestAnimationFrame(update)
    el.addEventListener("scroll", update, { passive: true })
    const ro = new ResizeObserver(update)
    ro.observe(el)
    return () => { el.removeEventListener("scroll", update); ro.disconnect() }
  }, [pageMode, fontScale, idx, chapterHighlights.length])

  // ── Scroll: scrollPct + continuous chapter nav ──────────────────────────────
  // Reader uses body scroll. Listeners are on window; chapter advance uses
  // document.documentElement.scrollHeight and window.scrollY.
  React.useEffect(() => {
    if (pageMode !== "scroll") return
    const track = scrollTrackRef.current
    track.last = window.scrollY

    // Sustained-pull tracker shared by wheel + native scroll (both report
    // *incremental* deltas per event, so genuine intent shows up as several
    // same-direction events in a row — unlike touch, which reports absolute
    // drag distance from touchstart and is handled separately below).
    const pull: { dir: "prev" | "next" | null; start: number; last: number; dist: number } =
      { dir: null, start: 0, last: 0, dist: 0 }
    function tryEdgePull(dir: "prev" | "next" | null, amount: number) {
      if (!dir) { pull.dir = null; return }
      const now = performance.now()
      if (pull.dir !== dir || now - pull.last > EDGE_WHEEL_GAP_MS) {
        pull.dir = dir; pull.start = now; pull.dist = 0
      }
      pull.dist += amount
      pull.last = now
      if (now - pull.start >= EDGE_HOLD_MS && pull.dist >= EDGE_WHEEL_PULL_PX) {
        pull.dir = null
        continuousCooldownRef.current = true
        goChapterRef.current(dir === "next" ? idxRef.current + 1 : idxRef.current - 1)
      }
    }

    function onScroll() {
      const top      = window.scrollY
      const delta    = top - track.last
      track.last     = top
      const scrollable = document.documentElement.scrollHeight - window.innerHeight
      setScrollPct(scrollable > 0 ? Math.min(1, top / scrollable) : 0)
      if (Math.abs(delta) >= 5 && !justResized()) {
        if (delta > 0) { topbarRef.current?.classList.add("page-bar--hidden"); setChromeHidden(true) }
        else           { topbarRef.current?.classList.remove("page-bar--hidden"); setChromeHidden(false) }
      }
      // Note: reaching the edge via ordinary scrolling does NOT trigger a
      // chapter switch by itself — that used to fire just from scrolling to
      // the last line of a short chapter. Only a held wheel/touch pull past
      // the edge (below) counts as intent.
    }
    function onTouchStart(e: TouchEvent) {
      touchStartYRef.current = e.touches?.[0]?.clientY ?? null
      touchStartTimeRef.current = performance.now()
    }
    function onTouchEnd()                { touchStartYRef.current = null; touchStartTimeRef.current = null }
    function onTouchMove(e: TouchEvent) {
      if (continuousCooldownRef.current) return
      const start = touchStartYRef.current, startTime = touchStartTimeRef.current, y = e.touches?.[0]?.clientY
      if (start == null || startTime == null || y == null || document.documentElement.scrollHeight > window.innerHeight + 1) return
      const dy = y - start
      if (performance.now() - startTime < EDGE_HOLD_MS) return
      if      (dy >  EDGE_TOUCH_PULL_PX && idxRef.current > 0)                    { continuousCooldownRef.current = true; goChapterRef.current(idxRef.current - 1) }
      else if (dy < -EDGE_TOUCH_PULL_PX && idxRef.current < totalRef.current - 1) { continuousCooldownRef.current = true; goChapterRef.current(idxRef.current + 1) }
    }
    function onWheelNav(e: WheelEvent) {
      if (continuousCooldownRef.current) return
      const dir = e.deltaY < 0 && atScrollTopEdge() && idxRef.current > 0 ? "prev"
        : e.deltaY > 0 && atScrollBottomEdge() && idxRef.current < totalRef.current - 1 ? "next"
        : null
      tryEdgePull(dir, Math.abs(e.deltaY))
    }
    window.addEventListener("scroll",     onScroll,     { passive: true })
    window.addEventListener("touchstart", onTouchStart, { passive: true })
    window.addEventListener("touchend",   onTouchEnd,   { passive: true })
    window.addEventListener("touchmove",  onTouchMove,  { passive: true })
    window.addEventListener("wheel",      onWheelNav,   { passive: true })
    return () => {
      window.removeEventListener("scroll",     onScroll)
      window.removeEventListener("touchstart", onTouchStart)
      window.removeEventListener("touchend",   onTouchEnd)
      window.removeEventListener("touchmove",  onTouchMove)
      window.removeEventListener("wheel",      onWheelNav)
    }
  }, [pageMode])

  // ── CSS vars ────────────────────────────────────────────────────────────────
  React.useEffect(() => {
    // Base 16 desktop / 15 mobile (was a flat 17) -- matched to Postype's
    // own reader spec, then nudged smaller again on mobile specifically
    // (user request, 2026-09-04, two separate asks in the same session).
    // This inline override wins over 0-reset.css's --reader-font-size
    // default for every reader instance that runs through this hook, so
    // THIS is the value that actually needs to match, not just the CSS
    // default (kept in sync anyway).
    const baseFontSize = isDesktop ? 16 : 15
    setCssVars(pageRef.current, {
      "--reader-font-size": `${baseFontSize * fontScale}px`,
      "--reader-pad":       `${readerPad}px`,
      "--reader-para-gap":  `${readerParaGap}em`,
      "--reader-leading":   readerLineHeight,
      "--reader-tracking":  `${readerLetterSpacing}em`,
    })
  }, [isDesktop, fontScale, readerPad, readerParaGap, readerLineHeight, readerLetterSpacing])

  // ── Chapter-change position reset (the only place it happens) ───────────────
  // Layout effect: runs after the new chapter is in the DOM but before paint, so
  // there is no frame showing the new text at the old position. Resets BOTH the
  // window and the scroll container element -- whichever one actually scrolls in
  // the current layout keeps its offset across a chapter swap otherwise, because
  // the element is reused. Page mode enters a chapter reached by going back on
  // its last page (see openAtEndOfRef), everything else at the start.
  React.useLayoutEffect(() => {
    const toEnd = openAtEndOfRef.current === idx
    openAtEndOfRef.current = null
    continuousCooldownRef.current = false
    scrollTrackRef.current = { last: 0 }
    setScrollPct(0)
    topbarRef.current?.classList.remove("page-bar--hidden")
    setChromeHidden(false)
    window.scrollTo({ top: 0, left: 0, behavior: "auto" })
    const el = pageRef.current
    if (!el) return
    el.scrollTop = 0
    el.scrollLeft = pageMode === "page" && toEnd ? Math.max(0, el.scrollWidth - el.clientWidth) : 0
  }, [bookId, idx, pageMode])

  // ── Focus on mount ──────────────────────────────────────────────────────────
  React.useEffect(() => { pageRef.current?.focus({ preventScroll: true }) }, [])

  // ── goPage ──────────────────────────────────────────────────────────────────
  // viaKeyboard/isRepeat: only keyboard call sites (Space/PageUp/PageDown/Arrows)
  // gate the actual chapter boundary behind attemptChapterCross — a button
  // click or edge-tap is already a single deliberate action and stays instant.
  function goPage(delta: number, viaKeyboard = false, isRepeat = false) {
    if (!pageRef.current) return
    const el = pageRef.current, cur = pageInfo.current, totalPages = pageInfo.total
    if (delta < 0 && cur <= 0) {
      if (idx > 0) {
        if (viaKeyboard && !attemptChapterCross("prev", isRepeat)) return
        goChapter(idx - 1, true)
        if (viaKeyboard) setToast?.("Moving to previous chapter")
      } else if (!crossVolume("prev", viaKeyboard, isRepeat)) setToast?.("No previous chapter")
      return
    }
    if (delta > 0 && cur >= totalPages - 1) {
      if (idx < total - 1) {
        if (viaKeyboard && !attemptChapterCross("next", isRepeat)) return
        goChapter(idx + 1)
        if (viaKeyboard) setToast?.("Moving to next chapter")
      } else if (!crossVolume("next", viaKeyboard, isRepeat)) setToast?.("No next chapter")
      return
    }
    const w = el.clientWidth
    el.scrollTo({ left: Math.max(0, Math.min((totalPages - 1) * w, (cur + delta) * w)), behavior: "smooth" })
  }

  const goPageRef = React.useRef(goPage)
  goPageRef.current = goPage

  // ── Chapter nav buttons ─────────────────────────────────────────────────────
  function handleNextClick() {
    if (pageMode === "page") { goPage(1); return }
    if (idx < total - 1) goChapter(idx + 1)
    else if (!crossVolume("next")) setToast?.("No next chapter")
  }
  function handlePrevClick() {
    if (pageMode === "page") { goPage(-1); return }
    if (idx > 0) goChapter(idx - 1)
    else if (!crossVolume("prev")) setToast?.("No previous chapter")
  }

  // ── Keyboard handler ────────────────────────────────────────────────────────
  const pageInfoRef = React.useRef(pageInfo)
  pageInfoRef.current = pageInfo

  // Arrow keys and Space (scroll mode) all do the same thing in a given
  // direction: bail with a toast at the boundary, otherwise gate the actual
  // switch behind attemptChapterCross's double-press window. Was 4 near-
  // identical copies of this (ArrowRight/ArrowLeft/Space+shift/Space+noshift)
  // inline in onKey; pulled out once both to de-duplicate and because it was
  // most of onKey's cyclomatic complexity (52 -- see npm run lint:size:ts).
  //
  // hintOnFirstPress: Space-only (see caller) -- arrow keys deliberately stay
  // silent on the first press (tests/unit/reader-keyboard-double-press.test.tsx
  // pins this), since arrows are unambiguous chapter-nav shortcuts. Space is
  // overloaded with ordinary scrolling, so its first press at the edge gets a
  // "press again" hint -- otherwise a user has no feedback that anything
  // registered until either the switch commits or the window silently expires.
  function tryChapterCross(dir: "next" | "prev", isRepeat: boolean, hintOnFirstPress = false) {
    const canGo = dir === "next" ? idxRef.current < totalRef.current - 1 : idxRef.current > 0
    if (!canGo) {
      if (crossVolume(dir, true, isRepeat)) return
      setToastRef.current?.(dir === "next" ? "No next chapter" : "No previous chapter")
      return
    }
    if (attemptChapterCross(dir, isRepeat)) {
      goChapterRef.current(idxRef.current + (dir === "next" ? 1 : -1))
      setToastRef.current?.(dir === "next" ? "Moving to next chapter" : "Moving to previous chapter")
    } else if (hintOnFirstPress && !isRepeat) {
      setToastRef.current?.(
        dir === "next" ? "Press again to go to the next chapter" : "Press again to go to the previous chapter"
      )
    }
  }

  // pageRef is focused on mount (see below), so browser handles ArrowUp/Down/Space/PageUp/Down natively
  // (native scroll keeps working in scroll mode even though Space is also bound to chapter-cross below).
  // JS handles chapter navigation (ArrowLeft/Right/Space, double-press gated) and page-mode paging.
  React.useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const tag = (e.target as HTMLElement)?.tagName
      if (tag === "INPUT" || tag === "TEXTAREA" || (e.target as HTMLElement)?.isContentEditable) return
      if (e.altKey || e.ctrlKey || e.metaKey) return
      if (settingsOpenRef.current || tocOpenRef.current || menuOpenRef.current) return
      if (!pageRef.current) return
      const k = e.key
      if (pageModeRef.current === "page") {
        if (k === "ArrowRight" || k === "ArrowDown" || k === "PageDown" || (e.code === "Space" && !e.shiftKey)) { e.preventDefault(); goPageRef.current(1, true, e.repeat) }
        else if (k === "ArrowLeft" || k === "ArrowUp" || k === "PageUp" || (e.code === "Space" && e.shiftKey)) { e.preventDefault(); goPageRef.current(-1, true, e.repeat) }
        return
      }
      if (k === "ArrowRight") {
        e.preventDefault()
        tryChapterCross("next", e.repeat)
      } else if (k === "ArrowLeft") {
        e.preventDefault()
        tryChapterCross("prev", e.repeat)
      } else if (e.code === "Space") {
        // No preventDefault here -- native page-down/up scroll still runs on
        // every press; a second same-direction press within the window
        // additionally commits the chapter switch (harmless overlap, since
        // goChapter resets scroll position anyway).
        //
        // Only counts as chapter-cross intent at the actual scroll edge --
        // same threshold onWheelNav uses. Without this, a quick double-Space
        // to page down mid-chapter got misread as "move to next chapter"
        // (devlogs/TODO.md [Bug]).
        const dir = e.shiftKey ? "prev" : "next"
        if (dir === "next" ? !atScrollBottomEdge() : !atScrollTopEdge()) return
        tryChapterCross(dir, e.repeat, true)
      }
    }
    document.addEventListener("keydown", onKey, true)
    return () => document.removeEventListener("keydown", onKey, true)
  }, [])

  // ── Body click ──────────────────────────────────────────────────────────────
  function handleBodyClick(e: React.MouseEvent) {
    const t = e.target as HTMLElement
    if (!t?.closest) return
    if (t.closest("button, a, input, textarea, select, label, audio, [role='button']")) return
    if (t.closest(".sheet, .audio-bar, .read-foot, .reader-bar, .reader-back-chip, .sel-panel")) return
    if (tocOpenRef.current || settingsOpenRef.current) return
    if (pageMode === "page" && pageRef.current) {
      const rect = pageRef.current.getBoundingClientRect()
      const x = e.clientX - rect.left, edge = rect.width * 0.24
      if (x <= edge) { goPage(-1); return }
      if (x >= rect.width - edge) { goPage(1); return }
    }
    pageRef.current?.focus({ preventScroll: true })
    topbarRef.current?.classList.remove("page-bar--hidden")
    setChromeHidden(false)
  }

  // ── Progress ────────────────────────────────────────────────────────────────
  const chapterPct = pageMode === "page"
    ? (pageInfo.total > 1 ? pageInfo.current / Math.max(pageInfo.total - 1, 1) : 1)
    : scrollPct
  const totalPct = Math.min(1, (idx + chapterPct) / Math.max(total, 1))

  return {
    pageRef, topbarRef,
    scrollPct, pageInfo, chromeHidden,
    goChapter, goPage,
    handleNextClick, handlePrevClick, handleBodyClick,
    chapterPct, totalPct,
  }
}
