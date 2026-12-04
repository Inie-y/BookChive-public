import React from "react"

export type ScrollTab = { id: string; label: string }

// The Android app's section header (user, 2026-12-03, after the Watcha layout): big tab words in one row that scrolls
// sideways, the chosen one dark and the rest faint. Library uses it for its kinds (All / Thread / Text / Images / Marked) and
// Management for its tabs. Styles: ScrollTabs.css.
export function ScrollTabs({ tabs, active, onSelect, label }: {
  tabs: ScrollTab[]; active: string; onSelect: (id: string) => void; label: string
}) {
  const ref = React.useRef<HTMLElement>(null)
  // The row fades out toward a side only while there is more to scroll that way: no fade on the first word at the very
  // start, nor on the last at the very end (CSS reads data-edge-start / data-edge-end).
  const [edge, setEdge] = React.useState({ start: true, end: false })
  const measure = React.useCallback(() => {
    const el = ref.current
    if (!el) return
    const start = el.scrollLeft <= 2
    const end = el.scrollLeft + el.clientWidth >= el.scrollWidth - 2
    setEdge(prev => (prev.start === start && prev.end === end ? prev : { start, end }))
  }, [])
  // The words shrink 2px in step with the page scroll (20px at the top, 18px once 64px down): --shrink runs 0..1 and CSS turns
  // it into the size. One write per frame.
  React.useEffect(() => {
    let frame = 0
    const update = () => {
      frame = 0
      const progress = Math.min(1, Math.max(0, window.scrollY / 64))
      ref.current?.style.setProperty("--shrink", progress.toFixed(3))
    }
    const onScroll = () => { if (!frame) frame = requestAnimationFrame(update) }
    window.addEventListener("scroll", onScroll, { passive: true })
    update()
    return () => { window.removeEventListener("scroll", onScroll); if (frame) cancelAnimationFrame(frame) }
  }, [])
  React.useEffect(() => {
    measure()
    const watch = new ResizeObserver(measure)
    if (ref.current) watch.observe(ref.current)
    return () => watch.disconnect()
  }, [measure, tabs.length])
  // keep the chosen tab in view, so one picked by a swipe or from elsewhere is never hidden off to the side
  React.useEffect(() => {
    const on = ref.current?.querySelector<HTMLElement>(".scroll-tabs__tab.is-on")
    on?.scrollIntoView?.({ inline: "center", block: "nearest", behavior: "smooth" })
    measure()
  }, [active, measure])
  return (
    <nav className="scroll-tabs" aria-label={label} ref={ref} onScroll={measure}
      data-edge-start={edge.start} data-edge-end={edge.end}>
      {tabs.map((t, i) => (
        <React.Fragment key={t.id}>
          {i > 0 && <span className="scroll-tabs__sep" aria-hidden="true" />}
          <button type="button" role="tab" aria-selected={t.id === active}
            className={`scroll-tabs__tab${t.id === active ? " is-on" : ""}`} onClick={() => onSelect(t.id)}>
            {t.label}
          </button>
        </React.Fragment>
      ))}
    </nav>
  )
}
