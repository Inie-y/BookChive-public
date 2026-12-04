// Settings > Reading > Autoplay GIFs: "on" (default) or "off". Kept on <html data-autoplay-gifs> like data-adult-images,
// applied when this module loads from the stored choice so the first card on screen already obeys it.

export type AutoplayGifs = "on" | "off"

export const normalizeAutoplayGifs = (value: unknown): AutoplayGifs => (value === "off" ? "off" : "on")

export function applyAutoplayGifs(value: unknown): AutoplayGifs {
  const mode = normalizeAutoplayGifs(value)
  if (typeof document !== "undefined") document.documentElement.dataset.autoplayGifs = mode
  return mode
}

export const autoplayGifsOn = (): boolean =>
  typeof document === "undefined" || document.documentElement.dataset.autoplayGifs !== "off"

function storedChoice(): unknown {
  try {
    return JSON.parse(localStorage.getItem("bc_tweaks") || "{}")?.autoplayGifs
  } catch {
    return undefined   // storage blocked or not JSON: keep the default (on)
  }
}

applyAutoplayGifs(storedChoice())
