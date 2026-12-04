// The read-aloud voice, chosen in the audio bar: the device's voices, or the online one.
import React from "react"
import { SettingRow } from "../../../components/SettingRow"
import type { SettingOption } from "../../../components/SettingField"
import { appBridge, appVoices } from "../../../data/nativeSpeech"
import { GEMINI_VOICE } from "../../../data/geminiSpeech"

const KEY = "bc_tts_voice_name"
const ONLINE: SettingOption = [GEMINI_VOICE, "Gemini (online, natural)"]

function useDeviceVoices(): SpeechSynthesisVoice[] {
  const [voices, setVoices] = React.useState<SpeechSynthesisVoice[]>([])
  React.useEffect(() => {
    const synth = window.speechSynthesis
    if (!synth || appBridge()) return
    const load = () => {
      const all = synth.getVoices()
      const korean = all.filter(v => v.lang.startsWith("ko"))      // every voice when the device has no Korean one
      setVoices(korean.length ? korean : all)
    }
    load()
    synth.onvoiceschanged = load
    return () => { synth.onvoiceschanged = null }
  }, [])
  return voices
}

function options(voices: SpeechSynthesisVoice[]): SettingOption[] {
  if (appBridge()) return [["", "Phone default"], ONLINE, ...(appVoices() || []).map((v): SettingOption => [v.name, v.label])]
  if (!window.speechSynthesis) return [ONLINE]
  const first: SettingOption = ["", voices.length ? "Automatic (best voice)" : "Loading…"]
  return [first, ONLINE, ...voices.map((v): SettingOption => [v.name, `${v.name} (${v.lang})`])]
}

export function VoiceField({ onPicked }: { onPicked: () => void }) {
  const voices = useDeviceVoices()
  const [selected, setSelected] = React.useState(() => localStorage.getItem(KEY) || "")
  function pick(name: string) {
    setSelected(name)
    localStorage.setItem(KEY, name)
    onPicked()
  }
  return <SettingRow label="Voice" value={selected} options={options(voices)} onChange={pick} />
}
