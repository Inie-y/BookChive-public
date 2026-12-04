import React from "react"
import { useLongPress } from "./useLongPress"
import { useMediaQuery } from "./useIsDesktop"

/** True on a device with nothing to point with (a phone, a tablet, the Android app). */
export const useTouchOnly = (): boolean => useMediaQuery("(hover: none)")

/** The finger lifting after a hold still sends a click, to whatever is under it by then: the menu's backdrop, which would
 *  close the menu at once. That one click is dropped; the next press ends the watch. */
function dropReleaseClick() {
  const stop = () => {
    window.removeEventListener("click", drop, true)
    window.removeEventListener("pointerdown", stop, true)
  }
  const drop = (e: Event) => { e.preventDefault(); e.stopPropagation(); stop() }
  window.addEventListener("click", drop, true)
  window.addEventListener("pointerdown", stop, true)
}

/** On a touch screen a list row has no "..." (user, 2026-12-01): holding the row opens the same menu. `trigger` finds the
 *  row's own (hidden) button. Only presses on the row's own elements count: the open menu is drawn elsewhere on the page, but
 *  React still passes its events up through the row. */
export function useHoldForMenu(trigger: string, enabled = true) {
  const touch = useTouchOnly()
  const row = React.useRef<HTMLElement | null>(null)
  const press: Record<string, any> = useLongPress(touch && enabled
    ? () => {
      const button = row.current?.querySelector<HTMLButtonElement>(trigger)
      if (!button) return
      button.click()
      dropReleaseClick()
    }
    : undefined)
  const own = (name: string, handler: (e: any) => void) => (e: any) => {
    if (!e.currentTarget.contains(e.target)) return
    row.current = e.currentTarget
    // the hold's own click on the hidden button is not the click to swallow (that one ends the finger's press)
    if (name === "onClickCapture" && e.target === e.currentTarget.querySelector(trigger)) return
    handler(e)
  }
  return Object.fromEntries(Object.entries(press).map(([name, handler]) => [name, own(name, handler)]))
}
