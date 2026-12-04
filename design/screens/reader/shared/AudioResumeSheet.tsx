import { BottomSheet } from "../../../components/BottomSheet"
import type { ResumeAsk } from "../../../hooks/useReaderAudio"
import type { Spot } from "../../../data/readPosition"

// Reading aloud starts where the listener says: where it stopped, at the screen, or at the top.
export function AudioResumeSheet({ ask, chapter, onChoose }: {
  ask: ResumeAsk
  chapter: number
  onChoose: (spot: Spot | null) => void
}) {
  const choices: [string, Spot][] = []
  if (ask.heard) {
    const where = ask.heard.chapter === chapter ? "" : ` (chapter ${ask.heard.chapter + 1})`
    choices.push([`Continue where you stopped listening${where}`, ask.heard])
  }
  if (ask.onScreen !== null) choices.push(["Start from this screen", { chapter, block: ask.onScreen }])
  choices.push(["Start from the beginning", { chapter, block: 0 }])
  return (
    <BottomSheet label="Read aloud" onClose={() => onChoose(null)}>
      {choices.map(([label, spot]) => (
        <button key={label} type="button" className="dropdown__item" onClick={() => onChoose(spot)}>{label}</button>
      ))}
    </BottomSheet>
  )
}
