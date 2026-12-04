// A GIF is stored as `gif_NNN_poster.<ext>` next to `gif_NNN.mp4` (core/image_store.py, Twitter thread imports).
// List previews only carry the poster, so the clip is found by this naming rule.
const POSTER = /_poster\.(?:webp|jpe?g|png)$/i

export const isGifPoster = (url: string): boolean => POSTER.test(url)

export function gifVideoFor(url: string): string | null {
  return POSTER.test(url) ? url.replace(POSTER, ".mp4") : null
}
