// Where on the screen the voice is: the sentence being read and, where the voice reports it, the word (어절). Drawn with
// the browser's highlight registry (::highlight in reader.css), which colours ranges of text without touching the page's own
// elements -- the reader's marks and links stay as they are.

const SENTENCE_END = /[.!?。！？…]+["'”’」』)\]]*(?=\s|$)/g

/** The sentence and the word around `at` in a paragraph's text, as [start, end). */
export function spokenSpans(text: string, at: number): { sentence: [number, number]; word: [number, number] } {
  const here = Math.max(0, Math.min(at, text.length - 1))
  let start = 0
  let end = text.length
  for (const found of text.matchAll(SENTENCE_END)) {
    const stop = (found.index ?? 0) + found[0].length
    if (stop <= here) start = stop
    else { end = stop; break }
  }
  while (start < end && /\s/.test(text[start]!)) start++
  let from = Math.max(here, start)
  while (from < end && /\s/.test(text[from]!)) from++
  while (from > start && !/\s/.test(text[from - 1]!)) from--
  let to = from
  while (to < end && !/\s/.test(text[to]!)) to++
  return { sentence: [start, end], word: [from, to] }
}

const solid = (s: string) => s.replace(/\s+/g, "")

/** The element's text without any space, and where each of its characters sits. */
function characters(element: Node): { text: string; places: [Text, number][] } {
  const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT)
  const places: [Text, number][] = []
  let text = ""
  for (let node = walker.nextNode() as Text | null; node; node = walker.nextNode() as Text | null) {
    for (let i = 0; i < node.data.length; i++) {
      if (/\s/.test(node.data[i]!)) continue
      text += node.data[i]
      places.push([node, i])
    }
  }
  return { text, places }
}

/** Ranges in `element` for the sentence and word around `at` of the spoken `text`. The two texts are matched without
 *  spaces (the page breaks lines where the voice reads a space); null where the page shows something else. */
export function spokenRanges(element: Node, text: string, at: number): { sentence: Range | null; word: Range | null } {
  const spans = spokenSpans(text, at)
  const shown = characters(element)
  const wanted = solid(text.slice(...spans.sentence))
  const near = solid(text.slice(0, spans.sentence[0])).length
  let found = wanted ? shown.text.indexOf(wanted, Math.max(0, near - 20)) : -1
  if (found < 0) found = shown.text.indexOf(wanted)
  if (!wanted || found < 0) return { sentence: null, word: null }
  const range = (from: number, length: number): Range | null => {
    const first = shown.places[from]
    const last = shown.places[from + length - 1]
    if (!length || !first || !last) return null
    const r = document.createRange()
    r.setStart(first[0], first[1])
    r.setEnd(last[0], last[1] + 1)
    return r
  }
  const before = solid(text.slice(spans.sentence[0], spans.word[0])).length
  return { sentence: range(found, wanted.length), word: range(found + before, solid(text.slice(...spans.word)).length) }
}

/** Put the ranges on screen (or take them off); nothing happens in a browser without the highlight registry. */
export function showSpoken(sentence: Range | null, word: Range | null): void {
  const registry = (globalThis as any).CSS?.highlights
  const Highlight = (globalThis as any).Highlight
  if (!registry || !Highlight) return
  for (const [name, range, priority] of [["tts-sentence", sentence, 0], ["tts-word", word, 1]] as const) {
    if (!range) { registry.delete(name); continue }
    const highlight = new Highlight(range)
    highlight.priority = priority
    registry.set(name, highlight)
  }
}
