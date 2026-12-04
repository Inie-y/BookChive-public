// The writing in a picture, read on this device with Tesseract. Nothing runs until it is asked for. The engine and the
// language files come from its CDN the first time (a few MB each); the picture itself is not sent anywhere.
export const OCR_LANGUAGES: [string, string][] = [
  ["kor+eng", "Korean"],
  ["eng", "English"],
  ["chi_sim+eng", "Chinese (simplified)"],
  ["chi_tra+eng", "Chinese (traditional)"],
  ["jpn+eng", "Japanese"],
]

const AUTO_LAYOUT = "3"                 // finds the columns itself; the library's default reads straight across them
const TIME_LIMIT_MS = 120_000           // a download that never answers must not leave the reader waiting

/** The language to try first, from the title and author of the book the picture is in. */
export function guessOcrLanguage(text: string): string {
  if (/[가-힣]/.test(text)) return "kor+eng"
  if (/[぀-ヿ]/.test(text)) return "jpn+eng"
  if (/[㐀-鿿]/.test(text)) return "chi_sim+eng"
  return /[A-Za-z]/.test(text) ? "eng" : "kor+eng"
}

// Chinese and Japanese are written without spaces; Tesseract puts one between nearly every pair of characters.
const WIDE = /[　-ヿ㐀-鿿＀-￯]/.source
const GAP_BETWEEN_WIDE = new RegExp(`(?<=${WIDE})[ \\t]+(?=${WIDE})`, "g")
const GAP_AROUND_MARK = new RegExp(`(?<=${WIDE})[ \\t]*([:;,!?])[ \\t]*(?=${WIDE})`, "g")
const ENDS_WIDE = new RegExp(`${WIDE}$`)
const STARTS_WIDE = new RegExp(`^${WIDE}`)
const FULL_LINE = 0.75                  // a line this close to the longest one was wrapped, not ended

function joinWrapped(lines: string[]): string {
  const longest = Math.max(...lines.map(line => line.length))
  return lines.reduce((text, line, i) => {
    if (i === 0) return line
    if (lines[i - 1].length < longest * FULL_LINE) return `${text}\n${line}`
    return ENDS_WIDE.test(text) && STARTS_WIDE.test(line) ? text + line : `${text} ${line}`
  }, "")
}

export function tidyText(raw: string): string {
  return raw
    .split(/\n\s*\n/)
    .map(block => block.split("\n")
      .map(line => line.trim().replace(GAP_AROUND_MARK, "$1").replace(GAP_BETWEEN_WIDE, ""))
      .filter(Boolean))
    .filter(lines => lines.length)
    .map(joinWrapped)
    .join("\n\n")
}

export interface Reading { text: Promise<string>; cancel: () => void }

export function readImageText(src: string, language: string, onStatus: (status: string) => void): Reading {
  let worker: { terminate: () => unknown } | null = null
  let cancelled = false
  let timer: ReturnType<typeof setTimeout> | undefined
  const cancel = () => {
    cancelled = true
    clearTimeout(timer)
    worker?.terminate()
    worker = null
  }

  async function run(): Promise<string> {
    onStatus("Preparing…")
    const response = await fetch(src, { credentials: "include" })
    if (!response.ok) throw new Error(`picture: HTTP ${response.status}`)
    const picture = await response.blob()
    const { createWorker } = await import("tesseract.js")
    const made = await createWorker(language, 1, {
      logger: m => {
        if (cancelled) return
        onStatus(m.status === "recognizing text" ? `Reading… ${Math.round(m.progress * 100)}%` : "Preparing…")
      },
      errorHandler: error => console.error("[OCR]", error),
    })
    if (cancelled) { made.terminate(); return "" }
    worker = made
    await made.setParameters({ tessedit_pageseg_mode: AUTO_LAYOUT as any })
    const { data } = await made.recognize(picture)
    return tidyText(data.text)
  }

  const limit = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new Error("timed out")), TIME_LIMIT_MS)
  })
  return { text: Promise.race([run(), limit]).finally(cancel), cancel }
}
