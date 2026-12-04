import { resolveImageUrl } from "../reader-utils"
import { VIDEO_SRC_RE } from "../reader-media"

// Media in the chapter editor (2026-11-03, user: "images show up as [link] text, hard to see which one, hard to add
// and remove", then "[움짤:] / [갤러리:] too, and dropping image files"). The body text keeps its marker line --
// `[삽화: images/x.webp]`, `[움짤: poster|video]`, `[gif: poster|video]`, `[갤러리: a||b]`, the only forms the reader
// and core/image_store.py know -- while the editor shows the PICTURE / VIDEO / GALLERY:
//   marker line  <->  <span class="cep__img" contenteditable="false" data-bc-kind=".." data-bc-marker=".."> .. <button x></span>
// `data-bc-marker` is the marker's own value and `data-bc-kind` its keyword, so a save writes back exactly what was read
// (or what an upload / a paste / a drop produced). Drawing follows the reader (reader-utils._matchInlineVideo /
// _matchGallery, reader-media.GifVideo): a video file plays, any other [움짤:] src is a picture, a gallery shows all.

// A marker that is the WHOLE line with a space after the colon: the reader only draws such a line, so a mid-sentence
// marker (or "[삽화:x]") stays text.
export const MARKER_LINE_RE = /^[ \t]*\[(image|gif|gallery|삽화|움짤|갤러리):[ \t]+([^\]\n]+?)[ \t]*\][ \t]*$/gm
const MARKER_KINDS = new Set(["image", "gif", "gallery", "삽화", "움짤", "갤러리"])

const BLOCK_TAGS = new Set(["P", "DIV", "LI", "H1", "H2", "H3", "H4", "H5", "H6", "TR", "BLOCKQUOTE"])
const UPLOAD_EXTENSION: Record<string, string> = {
  "image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp", "image/avif": ".avif",
}

function escapeText(text: string): string {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
}

function escapeAttr(text: string): string {
  return escapeText(text).replace(/"/g, "&quot;")
}

export function unescapeText(text: string): string {
  return text.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&")
}

/** A video or its poster: external URLs are used as they are (the reader does not proxy media), local paths are library files. */
function mediaUrl(raw: string, bookId: string): string {
  return /^https?:\/\//.test(raw) ? raw : resolveImageUrl(raw, bookId, "")
}

function pictureInner(raw: string, bookId: string): string {
  return `<img src="${escapeAttr(resolveImageUrl(raw, bookId, ""))}" alt="">`
}

/** [움짤: poster|src] / [움짤: src]: a <video> for a video file, a plain <img> for anything else (a raw .gif). "" = nothing to show. */
function motionInner(raw: string, bookId: string): string {
  const bar = raw.indexOf("|")
  const poster = bar >= 0 ? raw.slice(0, bar).trim() : ""
  const src = (bar >= 0 ? raw.slice(bar + 1) : raw).trim()
  if (!src) return ""
  if (!VIDEO_SRC_RE.test(src)) return `<img src="${escapeAttr(mediaUrl(src, bookId))}" alt="">`
  const posterAttr = poster ? ` poster="${escapeAttr(mediaUrl(poster, bookId))}"` : ""
  return `<video src="${escapeAttr(mediaUrl(src, bookId))}"${posterAttr} muted loop playsinline controls preload="metadata"></video>`
}

/** [갤러리: a||b||c]: its pictures in a grid. "" = nothing to show. */
function galleryInner(raw: string, bookId: string): string {
  const urls = raw.split("||").map(url => url.trim()).filter(Boolean)
  return urls.length ? `<span class="cep__gallery">${urls.map(url => pictureInner(url, bookId)).join("")}</span>` : ""
}

const INNER_BY_KIND: Record<string, (raw: string, bookId: string) => string> = {
  image: pictureInner, gif: motionInner, gallery: galleryInner, "삽화": pictureInner, "움짤": motionInner, "갤러리": galleryInner,
}
const CLASS_BY_KIND: Record<string, string> = { image: "", gif: " cep__img--video", gallery: " cep__img--gallery", "삽화": "", "움짤": " cep__img--video", "갤러리": " cep__img--gallery" }

/** The editor's HTML for one marker: `kind` is its keyword, `raw` its value as stored. "" when there is nothing to draw
 *  (the line then stays text, as the reader draws nothing for it either). */
export function markerSpanHtml(kind: string, raw: string, bookId: string): string {
  const inner = INNER_BY_KIND[kind]?.(raw, bookId)
  if (!inner) return ""
  return `<span class="cep__img${CLASS_BY_KIND[kind]}" contenteditable="false" data-bc-kind="${kind}" data-bc-marker="${escapeAttr(raw)}">`
    + inner
    + `<button type="button" class="cep__img-del" aria-label="Remove image" title="Remove image">×</button></span>`
}

/** The editor's HTML for one [삽화:] picture (an upload, a paste or a drop). */
export function imageSpanHtml(raw: string, bookId: string): string {
  return markerSpanHtml("image", raw, bookId)
}

/** The marker value an <img> stands for: a library image path -> "images/<file>", an http(s) URL as is, else "". */
function markerOfImg(img: Element): string {
  const src = img.getAttribute("src") || ""
  if (/^https?:\/\//i.test(src)) return src
  const library = /^\/api\/library\/[^/]+\/images\/(.+)$/.exec(src)
  return library ? "images/" + decodeURIComponent(library[1]) : ""
}

/** The marker text a media node stands for ("" when it stands for nothing): a wrapper's own keyword and value, or a bare <img>. */
function markerText(node: Element): string {
  if (!node.classList.contains("cep__img")) {
    const bare = markerOfImg(node)
    return bare ? `[image: ${bare}]` : ""
  }
  const declared = node.getAttribute("data-bc-kind") || ""
  const kind = MARKER_KINDS.has(declared) ? declared : "image"
  const value = node.getAttribute("data-bc-marker") || ""
  return value ? `[${kind}: ${value}]` : ""
}

/** Editor HTML -> the same HTML with every picture / video / gallery replaced by its marker text, each on a line of its own. */
export function picturesToMarkers(html: string): string {
  if (!/<(?:img|video)\b/i.test(html)) return html
  const template = document.createElement("template")
  template.innerHTML = html
  template.content.querySelectorAll(".cep__img, img").forEach(node => {
    if (!template.content.contains(node)) return                                // an <img> inside a wrapper replaced just before
    const text = markerText(node)
    const prev = node.previousSibling
    const next = node.nextSibling
    const newlineBefore = prev && prev.nodeName !== "BR" && !(prev.nodeType === 3 && (prev.textContent || "").endsWith("\n"))
    const newlineAfter = next && next.nodeName !== "BR"
    node.replaceWith(document.createTextNode(text ? `${newlineBefore ? "\n" : ""}${text}${newlineAfter ? "\n" : ""}` : ""))
  })
  return template.innerHTML
}

const DROPPED_TAGS = new Set(["SCRIPT", "STYLE", "NOSCRIPT"])

function emphasisTag(tag: string): string {
  if (tag === "B" || tag === "STRONG") return "strong"
  return tag === "I" || tag === "EM" ? "em" : ""
}

/** A pasted <img> as editor HTML: only http(s) pictures can be kept (a data: URL or a missing src is dropped). */
function pastedPictureHtml(img: Element, bookId: string): string {
  const src = img.getAttribute("src") || ""
  return /^https?:\/\//i.test(src) ? imageSpanHtml(src, bookId) : ""
}

/** Clipboard HTML copied from another page -> editor HTML: text, bold / italic and http(s) pictures only. */
export function sanitizePastedHtml(html: string, bookId: string): string {
  const doc = new DOMParser().parseFromString(html, "text/html")
  let out = ""
  const walk = (node: Node): void => {
    if (node.nodeType === 3) { out += escapeText(node.textContent || ""); return }
    if (node.nodeType !== 1) return
    const el = node as Element
    const tag = el.tagName
    if (DROPPED_TAGS.has(tag)) return
    if (tag === "IMG") { out += pastedPictureHtml(el, bookId); return }
    if (tag === "BR") { out += "<br>"; return }
    const emphasis = emphasisTag(tag)
    if (emphasis) out += `<${emphasis}>`
    el.childNodes.forEach(walk)
    if (emphasis) out += `</${emphasis}>`
    if (BLOCK_TAGS.has(tag)) out += "<br>"
  }
  doc.body.childNodes.forEach(walk)
  return out.replace(/(?:<br>)+$/, "")
}

/** The image files on the clipboard (a screenshot, "Copy image" from a page); other files are ignored. */
export function pastedImageFiles(data: Pick<DataTransfer, "files" | "items"> | null): File[] {
  if (!data) return []
  const files = Array.from(data.files || []).filter(file => file.type.startsWith("image/"))
  if (files.length) return files
  return Array.from(data.items || [])
    .filter(item => item.kind === "file" && item.type.startsWith("image/"))
    .map(item => item.getAsFile())
    .filter((file): file is File => !!file)
}

/** The name to upload a clipboard image under (the server keeps the extension and picks its own file name), or null
 *  for a type the upload route does not accept. */
export function uploadFileName(file: File): string | null {
  const extension = UPLOAD_EXTENSION[file.type]
  return extension ? `pasted${extension}` : null
}

/** True while the drag carries files (an image dragged in from the desktop). */
export function dragHasFiles(data: Pick<DataTransfer, "types"> | null): boolean {
  return !!data && Array.from(data.types || []).includes("Files")
}

/** Where a drop landed, as a collapsed Range inside `root`; null when the browser cannot tell or it is outside `root`. */
export function caretRangeAt(x: number, y: number, root: Node): Range | null {
  let range: Range | null = null
  if (typeof document.caretRangeFromPoint === "function") {
    range = document.caretRangeFromPoint(x, y)
  } else {
    const position = (document as Document & {
      caretPositionFromPoint?: (x: number, y: number) => { offsetNode: Node; offset: number } | null
    }).caretPositionFromPoint?.(x, y)
    if (position) {
      range = document.createRange()
      range.setStart(position.offsetNode, position.offset)
      range.collapse(true)
    }
  }
  return range && root.contains(range.startContainer) ? range : null
}
