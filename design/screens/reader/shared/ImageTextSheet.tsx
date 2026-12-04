// "Extract text" on a picture: what Tesseract reads in it, to correct, select or copy. The book is not changed.
import React from "react"
import { Sheet } from "../../../components/Sheet"
import { SettingRow } from "../../../components/SettingRow"
import { IconClose } from "../../../icons"
import { OCR_LANGUAGES, guessOcrLanguage, readImageText } from "../../../data/imageText"

type State = { status: string; text: string | null; failed: boolean }

function useReading(src: string, language: string, attempt: number) {
  const [state, setState] = React.useState<State>({ status: "Preparing…", text: null, failed: false })
  React.useEffect(() => {
    let current = true
    const update = (next: State) => { if (current) setState(next) }
    const reading = readImageText(src, language, status => update({ status, text: null, failed: false }))
    reading.text.then(
      text => update({ status: "", text, failed: false }),
      error => { console.error("[OCR]", error); update({ status: "", text: null, failed: true }) },
    )
    return () => { current = false; reading.cancel() }
  }, [src, language, attempt])
  return [state, setState] as const
}

async function copy(box: HTMLTextAreaElement): Promise<boolean> {
  const chosen = box.value.slice(box.selectionStart, box.selectionEnd) || box.value
  try {
    await navigator.clipboard.writeText(chosen)
    return true
  } catch {                                   // an app view without clipboard permission
    if (box.selectionStart === box.selectionEnd) box.select()
    return document.execCommand("copy")
  }
}

export function ImageTextSheet({ src, hint, onClose }: { src: string; hint: string; onClose: () => void }) {
  const [language, setLanguage] = React.useState(() => guessOcrLanguage(hint))
  const [attempt, setAttempt] = React.useState(0)
  const [copied, setCopied] = React.useState(false)
  const [{ status, text, failed }, setState] = useReading(src, language, attempt)
  const box = React.useRef<HTMLTextAreaElement>(null)
  React.useEffect(() => setCopied(false), [text, language])

  return (
    <Sheet onClose={onClose} className="ocr-sheet">
      <div className="sheet-head sheet-head--panel">
        <div className="sheet-title">Picture text</div>
        <button type="button" className="icon-btn" onClick={onClose} aria-label="Close"><IconClose /></button>
      </div>
      <div className="ocr-sheet__body">
        <SettingRow label="Language" value={language} options={OCR_LANGUAGES} onChange={setLanguage} />
        {status && <div className="ocr-sheet__status" role="status">{status}</div>}
        {failed && <div className="ocr-sheet__status" role="alert">Could not read this picture. Check the connection and try again.</div>}
        {text === "" && <div className="ocr-sheet__status">No text found. Try another language.</div>}
        {text ? (
          <textarea ref={box} className="form-textarea ocr-sheet__text" aria-label="Extracted text" value={text}
            onChange={e => setState({ status: "", text: e.target.value, failed: false })} />
        ) : null}
        {failed && <button type="button" className="btn btn--strong" onClick={() => setAttempt(n => n + 1)}>Try again</button>}
        {text ? (
          <button type="button" className="btn btn--strong"
            onClick={() => { if (box.current) copy(box.current).then(setCopied) }}>
            {copied ? "Copied" : "Copy"}
          </button>
        ) : null}
      </div>
    </Sheet>
  )
}
