import { IconBack, IconChevron, IconPause, IconPlay, IconSpeaker, IconStop } from "../../../icons"
import React from "react"
import { VoiceField } from "./VoiceField"
import { setCssVars } from "../../../dom-vars"

const SPEED = { min: 0.5, max: 2, step: 0.1 }
const COMMIT_DELAY_MS = 300      // a drag along the bar restarts the voice once, where it ends

interface AudioBarProps {
  audio: any
  audioState: string
  rate: number
  title: React.ReactNode
  author?: string
}

// how far a thin slider is filled (css/4-overlays.css)
const fill = (part: number, whole: number) => (el: HTMLInputElement | null) =>
  setCssVars(el, { "--fill": `${whole > 0 ? Math.min(100, (part / whole) * 100) : 0}%` })
const clock = (seconds: number) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`

// Where the reading is in this chapter; drag to move. The times are estimates from the text's length and the speed.
function ProgressSlider({ at, length, secondsAt, onSeek }: { at: number; length: number; secondsAt: (n: number) => number; onSeek: (n: number) => void }) {
  const [draft, setDraft] = React.useState<number | null>(null)
  const timer = React.useRef<ReturnType<typeof setTimeout> | null>(null)
  React.useEffect(() => () => { if (timer.current) clearTimeout(timer.current) }, [])
  function move(value: number) {
    setDraft(value)
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(() => { setDraft(null); onSeek(value) }, COMMIT_DELAY_MS)
  }
  const shown = draft ?? at
  return (
    <div className="audio-bar__progress">
      <span className="audio-bar__time tnum">{clock(secondsAt(shown))}</span>
      <input type="range" className="thin-slider" aria-label="Playback position" min={0} max={Math.max(1, length)} step={1}
        value={shown} ref={fill(shown, length)} onChange={e => move(Number(e.target.value))} />
      <span className="audio-bar__time tnum">{clock(secondsAt(length))}</span>
    </div>
  )
}

function SpeedSlider({ rate, onChange }: { rate: number; onChange: (rate: number) => void }) {
  const [draft, setDraft] = React.useState(rate)
  const timer = React.useRef<ReturnType<typeof setTimeout> | null>(null)
  React.useEffect(() => setDraft(rate), [rate])
  React.useEffect(() => () => { if (timer.current) clearTimeout(timer.current) }, [])
  function move(value: number) {
    setDraft(value)
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(() => onChange(value), COMMIT_DELAY_MS)
  }
  return (
    <label className="audio-bar__speed">
      <span className="audio-bar__label">Speed</span>
      <input type="range" className="thin-slider" aria-label="Speed" {...SPEED} value={draft}
        ref={fill(draft - SPEED.min, SPEED.max - SPEED.min)} onChange={e => move(Number(e.target.value))} />
      <span className="audio-bar__speed-value tnum">{`${draft.toFixed(1)}×`}</span>
    </label>
  )
}

// The read-aloud player: what is being read, and paragraph back / play / paragraph on. A press on the title opens the
// rest under it: speed, voice, stop.
export function AudioBar({ audio, audioState, rate, title, author }: AudioBarProps) {
  const [open, setOpen] = React.useState(false)
  if (audioState === "idle") return null
  const playing = audioState === "playing"
  const loading = audioState === "loading"
  return (
    <div className={`audio-bar${open ? " is-open" : ""}`} role="group" aria-label="Read aloud">
      <button type="button" className="audio-bar__head" aria-expanded={open}
        aria-label={open ? "Hide reading settings" : "Show reading settings"} onClick={() => setOpen(v => !v)}>
        <span className="audio-bar__grip" aria-hidden="true" />
        <span className="audio-bar__what">
          <span className="audio-bar__title">{title}</span>
          {author && <span className="audio-bar__author">{author}</span>}
        </span>
      </button>

      <ProgressSlider at={audio.progress?.at ?? 0} length={audio.progress?.length ?? 0}
        secondsAt={audio.secondsAt ?? (() => 0)} onSeek={n => audio.seek?.(n)} />

      <div className="audio-bar__controls">
        <button type="button" className="audio-bar__step" disabled={loading}
          onClick={() => audio.skipParagraph(-1)} aria-label="Previous paragraph">
          <IconBack size={20} />
        </button>
        <button type="button" className={`audio-bar__play${loading ? " is-loading" : ""}`} disabled={loading}
          onClick={() => playing ? audio.pauseAudio() : audio.playAudio()}
          aria-label={loading ? "Preparing audio" : playing ? "Pause" : "Play"}>
          {playing ? <IconPause size={22} /> : <IconPlay size={22} />}
        </button>
        <button type="button" className="audio-bar__step" disabled={loading}
          onClick={() => audio.skipParagraph(1)} aria-label="Next paragraph">
          <IconChevron size={20} />
        </button>
      </div>

      {audio.voiceNote && <div className="audio-bar__note" role="alert">{audio.voiceNote}</div>}

      {open && (
        <div className="audio-bar__more">
          <SpeedSlider rate={rate} onChange={audio.changeRate} />
          <VoiceField onPicked={audio.changeVoice} />
          <button type="button" className="audio-bar__stop" onClick={() => audio.stopAudio()}>
            <IconStop size={16} />
            <span>Stop reading</span>
          </button>
        </div>
      )}
    </div>
  )
}

interface AudioMenuItemProps {
  audio: any
  onDone: () => void
}

export function AudioMenuItem({ audio, onDone }: AudioMenuItemProps) {
  const on = audio.audioState !== "idle"
  return (
    <button className="dropdown__item" role="menuitem"
      onClick={() => { if (on) audio.stopAudio(); else audio.playAudio(); onDone() }}>
      {on ? <IconStop size={18} /> : <IconSpeaker size={18} />}
      <span>{on ? "Stop reading" : "Read aloud"}</span>
    </button>
  )
}
