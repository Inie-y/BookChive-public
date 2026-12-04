// A small line above a chapter that was machine-translated when it was crawled (core.translation_provenance): says the text is an
// automatic Korean translation. The details (language, engine, original title) sit in the tooltip, the original page behind a link.
const LANGUAGES: Record<string, string> = { ja: "Japanese", en: "English", zh: "Chinese" }
const ENGINES: Record<string, string> = { gemini: "Gemini", deepl: "DeepL", papago: "Papago" }

interface Props {
  translation?: { from?: string; engine?: string; model?: string; sourceTitle?: string }
  sourceUrl?: string
}

export function TranslatedNotice({ translation, sourceUrl }: Props) {
  if (!translation?.engine) return null
  const from = LANGUAGES[translation.from || ""] || translation.from || "another language"
  const engine = ENGINES[translation.engine] || translation.engine
  const detail = `Machine-translated from ${from} by ${engine}${translation.sourceTitle ? ` · Original title: ${translation.sourceTitle}` : ""}`
  return (
    <p className="tr-note" role="note" title={detail}>
      <span>Auto-translated to Korean</span>
      {sourceUrl && <a href={sourceUrl} target="_blank" rel="noreferrer">Original ↗</a>}
    </p>
  )
}
