import { IconChevron } from "../icons"
import React from "react"
import { useBackLayer } from "../data/backLayers"

export type BreadcrumbItem = {
  label: string
  path: string
  screen: string
}

interface AppBreadcrumbProps {
  items: BreadcrumbItem[]
  rootScreen: string
  open: boolean
  setOpen: React.Dispatch<React.SetStateAction<boolean>>
  onNav: (screen: string) => void
}

const ROOT_ITEMS = [
  { id: "library", label: "Library", path: "/library" },
  { id: "notes", label: "Notes", path: "/notes" },
  { id: "management", label: "Manage", path: "/management" },
]

// True hover-capability (mouse/trackpad), not viewport width -- deliberately
// not design/hooks/useIsDesktop.ts's (min-width: 768px) check, which would
// wrongly grant hover-to-open to a touch tablet at a wide viewport and deny
// it to a real mouse user in a narrow window. Read once (non-reactive) --
// hover capability doesn't change mid-session the way viewport width does.
// User request: "클릭하는 거 귀찮아" (clicking is annoying) -- open on hover
// for anyone who actually has a hovering pointer, leave click-only
// unchanged for touch (a synthetic hover-then-tap-again trap is worse than
// today's click-only behavior, not an improvement).
const _supportsHover = () => typeof window !== "undefined" && window.matchMedia?.("(hover: hover)").matches

// Grace period between the pointer leaving .app-breadcrumb__root and the
// dropdown actually closing (user request, 2026-08-26: "너무 빨리 사라져서
// 터치할 시간이 없음" -- disappears too fast, no time to move onto it) --
// long enough to move the mouse from the root button down into the menu
// without it vanishing underneath the cursor, short enough that it still
// reads as "closing," not "stuck open."
const HOVER_CLOSE_DELAY_MS = 350

export function AppBreadcrumb({ items, rootScreen, open, setOpen, onNav }: AppBreadcrumbProps) {
  const root = ROOT_ITEMS.find(item => item.id === rootScreen) ?? ROOT_ITEMS[0]
  const dropdownRef = React.useRef<HTMLDivElement>(null)
  const hoverCapableRef = React.useRef(_supportsHover())
  const closeTimerRef = React.useRef<ReturnType<typeof setTimeout> | null>(null)

  function cancelScheduledClose() {
    if (closeTimerRef.current !== null) {
      clearTimeout(closeTimerRef.current)
      closeTimerRef.current = null
    }
  }

  function scheduleClose() {
    cancelScheduledClose()
    closeTimerRef.current = setTimeout(() => { setOpen(false); closeTimerRef.current = null }, HOVER_CLOSE_DELAY_MS)
  }

  useBackLayer(() => setOpen(false), open)

  // Cancel a pending close if the component unmounts mid-delay (e.g. the
  // user navigates away while the dropdown is still fading out).
  React.useEffect(() => () => cancelScheduledClose(), [])

  React.useEffect(() => {
    if (!open) return
    function onMouseDown(e: MouseEvent) {
      if (!dropdownRef.current?.contains(e.target as Node)) setOpen(false)
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false)
    }
    window.addEventListener("mousedown", onMouseDown)
    window.addEventListener("keydown", onKeyDown)
    return () => {
      window.removeEventListener("mousedown", onMouseDown)
      window.removeEventListener("keydown", onKeyDown)
    }
  }, [open, setOpen])

  function navigate(screen: string) {
    onNav(screen)
    setOpen(false)
  }

  return (
    <nav className="app-breadcrumb" aria-label="Breadcrumb">
      <div
        className="app-breadcrumb__root"
        ref={dropdownRef}
        onMouseEnter={() => { if (hoverCapableRef.current) { cancelScheduledClose(); setOpen(true) } }}
        onMouseLeave={() => { if (hoverCapableRef.current) scheduleClose() }}
      >
        <button
          type="button"
          className="app-breadcrumb__root-btn"
          onClick={() => navigate(root.id)}
        >
          <span className="app-breadcrumb__root-label">{root.label}</span>
        </button>
        <button
          type="button"
          className="app-breadcrumb__root-toggle"
          onClick={() => setOpen(v => !v)}
          aria-haspopup="menu"
          aria-expanded={open}
          aria-label="Switch section"
        >
          <IconChevron size={13} className={`app-breadcrumb__chevron${open ? " is-open" : ""}`} />
        </button>
        {/* Always mounted (not conditionally rendered on `open`) so CSS can
            actually transition the close, not just the open -- unmounting
            on close gave the menu no time to animate out at all, part of
            why it read as "disappears too fast." aria-hidden/inert-ish via
            pointer-events keep it inert and out of the tab order while
            closed, mirroring what unmounting used to guarantee for free. */}
        <div
          className={`app-breadcrumb__menu${open ? " is-open" : ""}`}
          role="menu"
          aria-hidden={!open}
        >
          {ROOT_ITEMS.map(item => {
            const active = item.id === rootScreen
            return (
              <button
                key={item.id}
                type="button"
                className={`app-breadcrumb__menu-item${active ? " is-active" : ""}`}
                onClick={() => navigate(item.id)}
                role="menuitem"
                aria-current={active ? "page" : undefined}
                tabIndex={open ? 0 : -1}
              >
                <span>{item.label}</span>
              </button>
            )
          })}
        </div>
      </div>

      {items.slice(1).map(item => (
        <React.Fragment key={`${item.path}:${item.label}`}>
          <span className="app-breadcrumb__sep">/</span>
          <button
            type="button"
            className="app-breadcrumb__segment"
            onClick={() => navigate(item.screen)}
          >
            {item.label}
          </button>
        </React.Fragment>
      ))}
    </nav>
  )
}
