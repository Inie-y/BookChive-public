// In the BookChive Android app (android/) the phone's speech engine is driven by the app, which keeps reading with the
// screen off. This presents its bridge in the shape useReaderAudio already uses for the browser's speechSynthesis.

export interface AppBridge {
  speak(key: string, json: string): void
  halt(key: string): void
  notice(key: string, title: string, author: string, paused: boolean): void
  stop(key: string): void
  voices?(key: string): string      // absent in the first version of the app
  online?(key: string): string      // absent before the app played the online voice itself
  pause?(key: string): void         // pause / resume / art: absent before the app drew pictures and skipped paragraphs
  resume?(key: string): void
  art?(key: string, cover: string, avatar: string): void
  clipboard?(key: string): string   // absent before the app could read the clipboard
  bars?(key: string, color: string, hideNav: boolean): void   // absent before the app coloured the phone's own bars
}

export type AppState = "playing" | "paused" | "stopped"

/** The app's bridge, undefined in any browser. */
export const appBridge = (): AppBridge | undefined =>
  typeof window === "undefined" ? undefined : (window as any).BookChiveApp

/** The app tells only the site's own page this key; the bridge ignores calls without it. */
export const appKey = (): string => String((window as any).__bcAppKey || "")

export class NativeUtterance {
  lang = ""
  rate = 1
  voice: unknown = null
  onstart: (() => void) | null = null
  onboundary: ((e: any) => void) | null = null
  onend: (() => void) | null = null
  onerror: ((e: any) => void) | null = null
  /** On the first utterance of a list: which one to begin with, and which ones begin a paragraph. */
  from = 0
  starts: number[] = []
  constructor(public text: string) {}
}

export interface AppVoice { name: string; lang: string; label: string }

/** The phone's installed Korean voices; null when this version of the app cannot list them. */
export function appVoices(): AppVoice[] | null {
  const bridge = appBridge()
  if (!bridge?.voices) return null
  try {
    const list = JSON.parse(bridge.voices(appKey()) || "[]") as { name: string; network?: boolean }[]
    // engine names are codes ("ko-kr-x-ism-local"): number them and keep the code readable behind
    return list.map((v, i) => ({ name: v.name, lang: "ko-KR", label: `Voice ${i + 1}${v.network ? " (online)" : ""} · ${v.name}` }))
  } catch {
    return []
  }
}

const stateListeners = new Set<(state: AppState) => void>()

/** Play / pause / stop pressed on the phone's notification (or a call taking over). */
export function onAppState(listener: (state: AppState) => void): () => void {
  stateListeners.add(listener)
  return () => { stateListeners.delete(listener) }
}

export function createNativeSpeech(bridge: AppBridge) {
  let queued: NativeUtterance[] = []
  let current: NativeUtterance[] = []
  let job = ""
  let jobs = 0

  // speak() is called once per piece in one go; the app gets them as one list.
  function send() {
    if (!queued.length) return
    current = queued
    queued = []
    job = `${Date.now()}-${++jobs}`
    const voice = (current[0].voice as AppVoice | null)?.name || ""
    bridge.speak(appKey(), JSON.stringify({
      id: job, rate: current[0].rate, voice, from: current[0].from, starts: current[0].starts, texts: current.map(u => u.text),
    }))
  }

  ;(window as any).__bcSpeech = (type: string, from: string, index: number, at: number) => {
    if (from !== job) return                       // an earlier list that was dropped
    const utterance = current[index]
    if (type === "start") utterance?.onstart?.()
    else if (type === "boundary") utterance?.onboundary?.({ charIndex: at })
    else if (type === "end") utterance?.onend?.()
    else if (type === "error") utterance?.onerror?.({ error: "synthesis-failed" })
    else stateListeners.forEach(listener => listener(type as AppState))
  }

  return {
    speak(utterance: NativeUtterance) {
      queued.push(utterance)
      if (queued.length === 1) queueMicrotask(send)
    },
    cancel() {
      queued = []
      bridge.halt(appKey())
    },
    /** The app keeps its place; false when this version of the app cannot (the caller then drops the list). */
    pause(): boolean {
      bridge.pause?.(appKey())
      return !!bridge.pause
    },
    resume() { bridge.resume?.(appKey()) },
    getVoices: (): AppVoice[] => appVoices() || [],
  }
}
