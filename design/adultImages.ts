// How images of ADULT works are shown: "cover" (default), "hide" or "show" -- one setting, Settings > Reading > Adult images.
// "cover" is a flat neutral tile, not a blur: a blurred erotic picture keeps its shape and reads as MORE suggestive.
//
// The images of an adult work used to appear in full the moment a list, a note or the reader rendered them, with no
// warning. The mode lives on <html data-adult-images="..."> and the images are told apart by a `data-adult="1"` on
// their container (BookCover, the feed image strip, the reader, a note), so one CSS file (design/css/adult-images.css)
// does the rest. The attribute is set when this module loads, from the stored choice, so the very first paint is
// already covered -- waiting for React would show the image uncovered for a moment.

export type AdultImagesMode = "cover" | "hide" | "show"

export const ADULT_IMAGES_DEFAULT: AdultImagesMode = "cover"
export const ADULT_IMAGES_OPTIONS: Array<[AdultImagesMode, string]> = [
  ["cover", "Cover"], ["hide", "Hide"], ["show", "Show"],
]

export function normalizeAdultImages(value: unknown): AdultImagesMode {
  if (value === "blur") return "cover"          // the first version of this setting (a few hours old) was called "blur"
  return value === "hide" || value === "show" || value === "cover" ? value : ADULT_IMAGES_DEFAULT
}

export function applyAdultImagesMode(value: unknown): AdultImagesMode {
  const mode = normalizeAdultImages(value)
  if (typeof document !== "undefined") document.documentElement.dataset.adultImages = mode
  return mode
}

// The choice as the tweaks store (hooks/useTweaks.ts, key bc_tweaks) saved it on this device.
function storedMode(): AdultImagesMode {
  try {
    const raw = localStorage.getItem("bc_tweaks")
    return normalizeAdultImages(raw ? JSON.parse(raw)?.adultImages : undefined)
  } catch {
    return ADULT_IMAGES_DEFAULT
  }
}

// In "cover" mode a tap on a covered reader / note image uncovers THAT image; once uncovered it behaves like any image
// (a tap opens the lightbox) and stays uncovered until the page is reloaded. Covers in lists are never uncovered by a
// tap: a tap there opens the book. Delegated, so images that render later work too.
function onClick(event: MouseEvent) {
  if (document.documentElement.dataset.adultImages !== "cover") return
  const img = (event.target as HTMLElement | null)?.closest?.("img[data-revealable], video[data-revealable]") as HTMLElement | null
  if (!img || !img.closest('[data-adult="1"]')) return
  if (img.dataset.revealed === "1") return
  img.dataset.revealed = "1"
  event.stopPropagation()          // the first tap only uncovers; it must not also open a lightbox / toggle a highlight
}

let installed = false
export function installAdultImages(): void {
  if (installed || typeof document === "undefined") return
  installed = true
  applyAdultImagesMode(storedMode())
  document.addEventListener("click", onClick, true)
}

installAdultImages()
