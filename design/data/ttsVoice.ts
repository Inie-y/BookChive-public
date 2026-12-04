// Which voice reads a text: the one chosen in Settings when it speaks the text's language, else the best installed one.
// Browsers ship very different voices; the first of the list is often the weakest.

export function speechLang(text: string): "ko-KR" | "ja-JP" | "en-US" {
  const count = (re: RegExp) => (text.match(re) || []).length
  const hangul = count(/[가-힣]/g)
  const kana = count(/[぀-ヿ]/g)
  const latin = count(/[A-Za-z]/g)
  if (kana > hangul && kana > latin * 0.1) return "ja-JP"
  // a Korean letter carries about three Latin letters' worth of sound
  return hangul * 3 >= latin * 0.5 ? "ko-KR" : "en-US"
}

interface Voice { name: string; lang: string; localService?: boolean }

function quality(voice: Voice, lang: string): number {
  let score = 0
  if (/natural|neural/i.test(voice.name)) score += 8
  if (/online|premium|enhanced|siri/i.test(voice.name)) score += 4
  if (/google/i.test(voice.name)) score += 3
  if (voice.lang.replace("_", "-") === lang) score += 1
  return score
}

export function pickVoice<T extends Voice>(voices: T[], lang: string, preferred = ""): T | undefined {
  const spoken = voices.filter(v => v.lang.toLowerCase().startsWith(lang.slice(0, 2)))
  return spoken.find(v => v.name === preferred)
    ?? [...spoken].sort((a, b) => quality(b, lang) - quality(a, lang))[0]
}

/** Chrome's own online voices go silent in the middle of a long utterance: they get shorter pieces. */
export const pieceLimit = (voice: Voice | undefined, normal: number): number =>
  voice && voice.localService === false && /google/i.test(voice.name) ? Math.min(normal, 160) : normal
