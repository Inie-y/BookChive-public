// The phone's "now playing" notification for read-aloud. Speech synthesis is not a media source, so the phone shows
// nothing for it; a silent looping sound played next to it is one, and carries the title and the play / pause / stop
// buttons. Never throws: where the browser lacks a piece, reading aloud goes on without the notification.
// The Android app draws its own notification; there the calls go to it.
import { appBridge, appKey } from "./nativeSpeech"

export interface NoticeInfo { title: string; artist: string; cover?: string; avatar?: string }
export interface NoticeActions { play: () => void; pause: () => void; stop: () => void; previous?: () => void; next?: () => void }

const absolute = (url?: string): string => {
  try { return url ? new URL(url, window.location.origin).href : "" } catch { return "" }
}

const SECONDS = 20          // Chrome shows no media notification for a sound of a few seconds
const RATE = 8000

/** A silent 8-bit mono WAV. */
export function silentWav(seconds = SECONDS, rate = RATE): Uint8Array<ArrayBuffer> {
  const samples = seconds * rate
  const bytes = new Uint8Array(44 + samples)
  const view = new DataView(bytes.buffer)
  const text = (at: number, s: string) => { for (let i = 0; i < s.length; i++) bytes[at + i] = s.charCodeAt(i) }
  text(0, "RIFF"); view.setUint32(4, 36 + samples, true); text(8, "WAVE")
  text(12, "fmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true)
  view.setUint32(24, rate, true); view.setUint32(28, rate, true); view.setUint16(32, 1, true); view.setUint16(34, 8, true)
  text(36, "data"); view.setUint32(40, samples, true)
  bytes.fill(128, 44)       // 128 is silence in 8-bit sound
  return bytes
}

// One element for the app's life: once a tap has started it, the browser lets it start again (the next chapter).
let element: HTMLAudioElement | null = null

function player(): HTMLAudioElement | null {
  if (element) return element
  try {
    element = new Audio(URL.createObjectURL(new Blob([silentWav()], { type: "audio/wav" })))
    element.loop = true
  } catch {
    element = null
  }
  return element
}

const session = (): any => (typeof navigator !== "undefined" ? (navigator as any).mediaSession : undefined)

function bind(action: string, handler: (() => void) | null) {
  try { session()?.setActionHandler(action, handler) } catch { /* this browser does not know the action */ }
}

/** Show the notification (or bring it up to date) as playing or paused. */
export function showMediaNotice(info: NoticeInfo, actions: NoticeActions, paused: boolean): void {
  const app = appBridge()
  if (app) {
    app.art?.(appKey(), absolute(info.cover), absolute(info.avatar))
    app.notice(appKey(), info.title, info.artist, paused)
    return
  }
  const audio = player()
  try {
    if (paused) audio?.pause()
    else audio?.play()?.catch(() => { /* not allowed to start: no notification this time */ })
  } catch { /* no media playback here */ }
  const media = session()
  if (!media) return
  const Metadata = (window as any).MediaMetadata
  if (Metadata) {
    const picture = absolute(info.cover) || absolute(info.avatar)
    media.metadata = new Metadata({
      title: info.title, artist: info.artist,
      artwork: [picture ? { src: picture } : { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png" }],
    })
  }
  media.playbackState = paused ? "paused" : "playing"
  bind("play", actions.play)
  bind("pause", actions.pause)
  bind("stop", actions.stop)
  bind("previoustrack", actions.previous || null)
  bind("nexttrack", actions.next || null)
}

/** The notification's time bar: without this it shows the 20 seconds of the silent sound. */
export function setNoticePosition(position: number, duration: number): void {
  if (!(duration > 0)) return
  try {
    session()?.setPositionState?.({ duration, position: Math.min(Math.max(position, 0), duration), playbackRate: 1 })
  } catch { /* no time bar here */ }
}

export function hideMediaNotice(): void {
  const app = appBridge()
  if (app) { app.stop(appKey()); return }
  if (!element) return
  try { element.pause(); element.currentTime = 0 } catch { /* nothing was playing */ }
  const media = session()
  if (!media) return
  for (const action of ["play", "pause", "stop", "previoustrack", "nexttrack"]) bind(action, null)
  media.metadata = null
  media.playbackState = "none"
  try { media.setPositionState?.() } catch { /* no time bar here */ }
}
