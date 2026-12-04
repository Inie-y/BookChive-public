import React from "react"

interface AppHeaderProps {
  children: React.ReactNode
  /** stay on screen while the page scrolls down (the search button must always be reachable) */
  pinned?: boolean
}

// Shared top-bar shell used by every screen (Library, Notes, Management, and
// now Reader/ThreadReader) so header color/font/structure/shadow/breadcrumb
// stay one implementation instead of each screen styling its own bar
// (previously Reader/ThreadReader had a separate gray `.page-bar
// .reader-topbar` with a permanent border and no scroll-shadow). Owns its
// own hide-on-scroll-down / shadow-on-scroll behavior internally (mirrors
// the effect that used to live inline in App for its one header instance)
// so every mounted instance behaves identically without needing a shared
// ref threaded down from a single owner.
export const AppHeader = React.forwardRef<HTMLElement, AppHeaderProps>(function AppHeader({ children, pinned = false }, forwardedRef) {
  const ref = React.useRef<HTMLElement>(null)
  React.useImperativeHandle(forwardedRef, () => ref.current!, [])

  React.useEffect(() => {
    let lastY = window.scrollY
    function onScroll() {
      const top = window.scrollY
      const delta = top - lastY
      lastY = top
      if (top > 0) ref.current?.classList.add("app-header--scrolled")
      else ref.current?.classList.remove("app-header--scrolled")
      const hide = (on: boolean) => ref.current?.classList.toggle("app-header--hidden", on)
      if (pinned || top <= 2) { hide(false); return }
      if (Math.abs(delta) < 5) return
      hide(delta > 0)
    }
    window.addEventListener("scroll", onScroll, { passive: true })
    onScroll()
    return () => window.removeEventListener("scroll", onScroll)
  }, [pinned])

  return (
    <header className="app-header" ref={ref}>
      {children}
    </header>
  )
})
