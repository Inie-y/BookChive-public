// The Android app's status and navigation bars are drawn by the phone, not the page: tell the app the page's background
// (light or dark theme). While reading, the navigation bar leaves and returns with the reader's footer
// (data-reader-chrome, set by ReaderChrome). Nothing happens in a browser.
import React from "react"
import { appBridge, appKey } from "../data/nativeSpeech"

const KEY_WAIT_MS = 250
const KEY_TRIES = 40               // the app hands the page its key only when the page has finished loading

export function useAppBars(inReader: boolean): void {
  React.useEffect(() => {
    if (!appBridge()?.bars) return
    const root = document.documentElement
    let timer = 0
    let tries = 0
    const send = () => {
      window.clearTimeout(timer)
      const key = appKey()
      if (!key) {
        if (tries++ < KEY_TRIES) timer = window.setTimeout(send, KEY_WAIT_MS)
        return
      }
      const color = getComputedStyle(root).getPropertyValue("--bg").trim()
      if (/^#[0-9a-f]{6}$/i.test(color)) appBridge()?.bars?.(key, color, inReader && root.dataset.readerChrome === "hidden")
    }
    send()
    const watch = new MutationObserver(send)
    watch.observe(root, { attributes: true, attributeFilter: ["data-theme", "data-reader-chrome"] })
    const system = window.matchMedia?.("(prefers-color-scheme: dark)")
    system?.addEventListener("change", send)
    return () => {
      window.clearTimeout(timer)
      watch.disconnect()
      system?.removeEventListener("change", send)
    }
  }, [inReader])
}
