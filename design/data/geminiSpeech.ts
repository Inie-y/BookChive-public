// The online voice (Gemini, made by the server's /api/tts), in the shape useReaderAudio uses for the browser's
// speechSynthesis. It plays through an ordinary audio element, which a phone keeps playing in the background.
// Short pieces are asked for together (each request takes seconds and counts against a daily allowance); where inside a
// clip the voice is, is estimated from the time, so the highlighted paragraph follows.
import { NativeUtterance } from "./nativeSpeech"
import { silentWav } from "./mediaNotice"

export const GEMINI_VOICE = "gemini"
export const geminiChosen = (): boolean => {
  try { return localStorage.getItem("bc_tts_voice_name") === GEMINI_VOICE } catch { return false }
}

const CLIP_CHARS = 600
const AHEAD = 1                    // clips fetched before they are needed

interface Clip { text: string; members: { utterance: NativeUtterance; at: number }[] }

export function groupClips(utterances: NativeUtterance[], limit = CLIP_CHARS): Clip[] {
  const clips: Clip[] = []
  for (const utterance of utterances) {
    let clip = clips[clips.length - 1]
    if (!clip || clip.text.length + 1 + utterance.text.length > limit) {
      clip = { text: "", members: [] }
      clips.push(clip)
    }
    if (clip.text) clip.text += "\n"
    clip.members.push({ utterance, at: clip.text.length })
    clip.text += utterance.text
  }
  return clips
}

async function fetchClip(text: string): Promise<string> {
  const res = await fetch("/api/tts", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
  })
  if (!res.ok) throw new Error((await res.json().catch(() => null))?.error || `HTTP ${res.status}`)
  return URL.createObjectURL(await res.blob())
}

export function createGeminiSpeech(makeAudio: () => HTMLAudioElement = () => new Audio()) {
  let queued: NativeUtterance[] = []
  let element: HTMLAudioElement | null = null
  let generation = 0
  let paused = false
  let rate = 1
  const clips = new Map<string, Promise<string>>()      // by text: a pause or a skip back does not ask again

  const clipUrl = (text: string) => {
    let url = clips.get(text)
    if (!url) {
      url = fetchClip(text)
      url.catch(() => clips.delete(text))
      clips.set(text, url)
    }
    return url
  }

  function player(): HTMLAudioElement {
    if (!element) {
      element = makeAudio()
      // started while the tap still counts, so the browser lets it play once the clip has arrived
      try {
        element.src = URL.createObjectURL(new Blob([silentWav(1)], { type: "audio/wav" }))
        element.play()?.catch(() => { /* not allowed yet: the clip's own play() reports it */ })
      } catch { /* no object URLs here */ }
    }
    return element
  }

  async function playFrom(list: Clip[], index: number, mine: number) {
    const clip = list[index]
    if (!clip || mine !== generation) return
    let started = -1
    const reach = (member: number) => {
      if (member <= started || mine !== generation) return
      for (let i = started + 1; i <= member; i++) {
        if (i > 0) clip.members[i - 1].utterance.onend?.()
        clip.members[i].utterance.onstart?.()
      }
      started = member
    }
    try {
      const url = await clipUrl(clip.text)
      if (mine !== generation) return
      for (let i = 1; i <= AHEAD; i++) if (list[index + i]) clipUrl(list[index + i].text).catch(() => { /* asked again then */ })
      const audio = player()
      audio.src = url
      audio.playbackRate = rate
      audio.ontimeupdate = () => {
        if (!(audio.duration > 0)) return
        const spoken = (audio.currentTime / audio.duration) * clip.text.length
        let member = 0
        while (member + 1 < clip.members.length && clip.members[member + 1].at <= spoken) member++
        reach(member)
        // where inside the member, by the same estimate: the page moves its bar and word along
        const inside = clip.members[member]
        if (inside && member === started) inside.utterance.onboundary?.({ charIndex: Math.max(0, Math.floor(spoken - inside.at)) })
      }
      audio.onended = () => {
        if (mine !== generation) return
        reach(clip.members.length - 1)
        clip.members[clip.members.length - 1].utterance.onend?.()
        playFrom(list, index + 1, mine)
      }
      reach(0)
      if (!paused) await audio.play()
    } catch (error: any) {
      if (mine !== generation) return
      generation++
      clip.members[Math.max(0, started)].utterance.onerror?.({ error: String(error?.message || error) })
    }
  }

  function send() {
    const list = groupClips(queued)
    rate = queued[0]?.rate || rate
    queued = []
    paused = false
    playFrom(list, 0, generation)
  }

  return {
    speak(utterance: NativeUtterance) {
      player()
      queued.push(utterance)
      if (queued.length === 1) queueMicrotask(send)
    },
    cancel() {
      generation++
      queued = []
      element?.pause()
    },
    pause(): boolean {
      paused = true
      element?.pause()
      return true
    },
    resume() {
      paused = false
      element?.play()?.catch(() => { /* the next tap starts it */ })
    },
    setRate(next: number) {
      rate = next
      if (element) element.playbackRate = next
    },
    getVoices: (): never[] => [],
    speaking: true,
    pending: true,
  }
}
