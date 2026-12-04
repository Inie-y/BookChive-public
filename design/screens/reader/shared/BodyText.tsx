import { kindClass } from "../../../data/paragraphKind"
import React from "react"
import {
  parseBodyBlocks,
  renderInlines, renderHighlightedBlockText, resolveImageUrl, subBlockIndex,
  inlinesToPlainText, isDialogueParagraph, isEnglishHeavyParagraph,
} from "../../../reader-utils"
import { YoutubeCard, SoundcloudCard, LazyReaderImage, HighlightableImage, GifVideo } from "../../../reader-media"
import type { BodyBlock } from "../../../types"
import { LinkCard } from "./LinkCard"
import type { AudioState } from "../../../hooks/useReaderAudio"

interface Props {
  body: string
  blocks?: BodyBlock[]
  marks?: any[]
  preview?: boolean
  bookId: string
  imageBase?: string
  visualMode: boolean
  readerAlign: string
  idx: number
  audio: AudioState
  onSetLightboxSrc: (src: string) => void
  onImageLongPress?: (src: string, rect: DOMRect, video?: string) => void
}

// Everything renderBlock() needs besides the block itself and its index --
// bundled once so per-type renderers take 3 params instead of the original
// 12 positional ones. Not exported: internal to this file's dispatch table.
interface RenderCtx {
  marks: any[]
  preview: boolean
  visualMode: boolean
  idx: number
  audio: AudioState
  bookId: string
  imageBase: string
  onSetLightboxSrc: (src: string) => void
  onImageLongPress?: (src: string, rect: DOMRect, video?: string) => void
}

// Nested children (callout/box/pullquote/comment/spoiler's own `blocks`
// array) must NOT reuse their local array position `i` as-is for their
// data-block-index -- that collides with whatever top-level block happens
// to sit at that same integer index elsewhere in the chapter, so
// allBlockIndices() returns duplicate values and
// computeHighlightBlockIndices()'s candidate.length === parts.length check
// fails for perfectly valid selections made entirely inside the container
// (devlogs/TODO.md [Bug] -- highlight save "bounces" inside callout/box/
// etc). Same subBlockIndex() fix as this file's/reader-thread.tsx's
// `replies` block.
function recurseBlocks(blocks: any[] | undefined, bi: number, ctx: RenderCtx): React.ReactNode[] {
  return (blocks || []).map((b: any, i: number) => renderBlock(b, subBlockIndex(bi, i), ctx))
}

function audioProps(ctx: RenderCtx, bi: number) {
  const isAudioActive = !ctx.preview && bi === ctx.audio.currentAudioPara && ctx.audio.audioState !== "idle"
  const audioRef = ctx.preview ? undefined : (el: HTMLElement | null) => { ctx.audio.audioParagraphRefs.current[bi] = el }
  return { isAudioActive, audioRef }
}

// Inline content: new schema has `inlines`, old schema has `text`.
function inlineContent(block: any, marks: any[], bi: number): React.ReactNode {
  return block.inlines
    ? renderInlines(block.inlines, marks, bi)
    : renderHighlightedBlockText(block.text, marks, bi)
}

// Recursive content: new schema has `blocks`, old schema has `text`.
function recursiveContent(block: any, bi: number, ctx: RenderCtx): React.ReactNode {
  return block.blocks
    ? recurseBlocks(block.blocks, bi, ctx)
    : renderHighlightedBlockText(block.text, ctx.marks, bi)
}

// ── Layout blocks (schema-agnostic) ────────────────────────────────────────
function renderGapBlock(_block: any, bi: number): React.ReactNode {
  return <div key={bi} className="reader-para-gap" />
}

function renderHrBlock(block: any, bi: number): React.ReactNode {
  return <hr key={bi} className={`reader-hr${block.style === 'dashed' ? ' reader-hr--dashed' : ''}`} />
}

function renderLockedBlock(_block: any, bi: number, _ctx: RenderCtx): React.ReactNode {
  return <p key={bi} className="reader-locked">{"Paid post"}</p>
}

function renderImageBlock(block: any, bi: number, ctx: RenderCtx): React.ReactNode {
  // Already-resolved URLs start with '/'; raw paths (Python blocks) need resolveImageUrl.
  const src = block.url && !block.url.startsWith('/') ? resolveImageUrl(block.url, ctx.bookId, ctx.imageBase) : (block.url || '')
  const alreadySaved = (ctx.marks || []).some((m: any) => m.imageUrl === src)
  return (
    <HighlightableImage
      key={bi}
      src={src}
      imgClassName={`reader-image${ctx.visualMode ? " reader-image--strip" : ""}`}
      onOpen={ctx.onSetLightboxSrc}
      onImageLongPress={!ctx.preview ? ctx.onImageLongPress : undefined}
      alreadySaved={alreadySaved}
    />
  )
}

function renderVideoBlock(block: any, bi: number, ctx: RenderCtx): React.ReactNode {
  // Same already-resolved-vs-raw rule as the 'image' block above.
  const src    = block.src    && !block.src.startsWith('/')    ? resolveImageUrl(block.src, ctx.bookId, ctx.imageBase)    : (block.src || '')
  const poster = block.poster && !block.poster.startsWith('/') ? resolveImageUrl(block.poster, ctx.bookId, ctx.imageBase) : (block.poster || '')
  return (
    <div key={bi} className="reader-img-box">
      <GifVideo src={src} poster={poster} className={`reader-image${ctx.visualMode ? " reader-image--strip" : ""}`} onOpen={ctx.onSetLightboxSrc}
        onLongPress={!ctx.preview ? ctx.onImageLongPress : undefined} highlights={ctx.marks} />
    </div>
  )
}

function renderGalleryBlock(block: any, bi: number, ctx: RenderCtx): React.ReactNode {
  return (
    <div key={bi} className={`reader-gallery${(block.urls || []).length > 4 ? " reader-gallery--many" : ""}`}>
      {(block.urls || []).map((u: string, gi: number) => {
        // Same rule as the single 'image' block above: already-resolved
        // URLs (old client-parsed schema, via parseBodyBlocks's own
        // _resolveImg) start with '/' -- re-running resolveImageUrl() on
        // those double-resolved them into a broken /api/library/.../
        // images//api/proxy/... path. Raw URLs (new server schema) don't
        // start with '/' and still need resolveImageUrl() (also fixes a
        // second bug: raw external https:// urls were previously used
        // unproxied here, unlike the single-image block). [Cleaning]
        const src = u.startsWith('/') ? u : resolveImageUrl(u, ctx.bookId, ctx.imageBase)
        const alreadySaved = (ctx.marks || []).some((m: any) => m.imageUrl === src)
        return (
          <div key={gi} className={`reader-gallery-cell${alreadySaved ? " is-saved" : ""}`}>
            <LazyReaderImage
              className="reader-gallery-img"
              src={src}
              onOpen={ctx.onSetLightboxSrc}
              onLongPress={ctx.onImageLongPress && !ctx.preview ? (rect) => ctx.onImageLongPress!(src, rect) : undefined}
            />
          </div>
        )
      })}
    </div>
  )
}

// Old schema uses 'yt-card', new schema uses 'yt' -- same renderer, both keys in the dispatch table.
function renderYtBlock(block: any, bi: number): React.ReactNode {
  return <YoutubeCard key={bi} videoId={block.videoId} url={block.url} />
}

// Old schema uses 'soundcloud-card', new schema uses 'soundcloud' -- same renderer, both keys in the dispatch table.
function renderSoundcloudBlock(block: any, bi: number): React.ReactNode {
  return <SoundcloudCard key={bi} url={block.url} embedUrl={block.embed_url} height={block.height} />
}

function renderLinkCardBlock(block: any, bi: number): React.ReactNode {
  return <LinkCard key={bi} card={block} />
}

function renderCommentBlock(block: any, bi: number, ctx: RenderCtx): React.ReactNode {
  const { isAudioActive, audioRef } = audioProps(ctx, bi)
  return (
    <div key={bi} ref={audioRef} className={`reader-comment${isAudioActive ? " audio-para-active" : ""}`}>
      <div className="reader-comment-header">{renderInlines(block.header || [], ctx.marks)}</div>
      {recurseBlocks(block.blocks, bi, ctx)}
    </div>
  )
}

function renderBubbleBlock(block: any, bi: number, ctx: RenderCtx): React.ReactNode {
  const { isAudioActive, audioRef } = audioProps(ctx, bi)
  return (
    <div key={bi} ref={audioRef} data-block-index={bi}
      className={`reader-bubble reader-bubble--${block.dir}${isAudioActive ? " audio-para-active" : ""}`}>
      <span className="reader-bubble-text">{inlineContent(block, ctx.marks, bi)}</span>
    </div>
  )
}

function isEmptyBlock(block: any): boolean {
  if (block.url || block.src || block.urls?.length || block.videoId) return false
  const text = block.text ?? (block.inlines ? inlinesToPlainText(block.inlines) : "")
  const inner: any[] = [...(block.blocks || []), ...(block.items || [])]
  return !String(text).trim() && inner.every(isEmptyBlock)
}

// box/callout/pullquote render identically except for their container CSS
// class -- one function, 3 dispatch-table entries binding the class name.
function renderContainerBlock(block: any, bi: number, ctx: RenderCtx, cssClass: string): React.ReactNode {
  // an empty box (a post often has one between two cards) draws only a gap that pushes its neighbours apart
  if (isEmptyBlock(block)) return null
  const { isAudioActive, audioRef } = audioProps(ctx, bi)
  return (
    <blockquote key={bi} ref={audioRef} data-block-index={bi} className={`${cssClass}${isAudioActive ? " audio-para-active" : ""}`}>
      {recursiveContent(block, bi, ctx)}
    </blockquote>
  )
}

function renderSpoilerBlock(block: any, bi: number, ctx: RenderCtx): React.ReactNode {
  return (
    <details key={bi} className="reader-spoiler">
      <summary className="reader-spoiler-title">{block.title}</summary>
      <div>{recursiveContent(block, bi, ctx)}</div>
    </details>
  )
}

// [UX, 사용자 제보] Used to render as a visually distinct gray/indented/
// smaller-font "reply" group (.reader-reply--depth-N) with a "ㄴ" bullet.
// Dropped: the ㄴ-detection in parseBodyBlocks only ever groups CONSECUTIVE
// ㄴ-prefixed lines into one item each -- a comment's actual body text on
// the following (non-ㄴ-prefixed) line is a separate, plain `para` block.
// That made only a comment's header line get the reply styling while its
// own body text right below it looked like ordinary text, which read as
// more broken than no styling at all. Each item now renders as a plain
// paragraph, identical to a `para` block -- still keeps its own
// subBlockIndex() (see [Highlight Position P5]) since siblings can still
// share duplicate text and need independently anchored highlights.
function renderRepliesBlock(block: any, bi: number, ctx: RenderCtx): React.ReactNode {
  const { isAudioActive, audioRef } = audioProps(ctx, bi)
  return (
    <React.Fragment key={bi}>
      {(block.items || []).map((r: any, ri: number) => {
        const itemBi = subBlockIndex(bi, ri)
        const itemText = r.inlines ? inlinesToPlainText(r.inlines) : (r.text || "")
        return (
          <p key={ri} ref={ri === 0 ? audioRef : undefined} data-block-index={itemBi}
            className={[
              "reader-para",
              isAudioActive ? "audio-para-active" : "",
              isDialogueParagraph(itemText) ? "reader-para--dialogue" : "",
              kindClass(itemText),
              isEnglishHeavyParagraph(itemText) ? "reader-para--en-heavy" : "",
            ].filter(Boolean).join(" ")}
          >
            {r.inlines ? renderInlines(r.inlines, ctx.marks, itemBi) : renderHighlightedBlockText(r.text, ctx.marks, itemBi)}
          </p>
        )
      })}
    </React.Fragment>
  )
}

// para (default, and the fallback for any unrecognized block.type) --
// classified from its own text at render time (no stored dialogue/narrative
// field exists on the block, see reader-utils.tsx) so format-based
// paragraph spacing (reader.css) and CJK line-breaking's English-word
// exception work for every existing library book unchanged.
function renderParaBlock(block: any, bi: number, ctx: RenderCtx): React.ReactNode {
  const { isAudioActive, audioRef } = audioProps(ctx, bi)
  const plainText = block.inlines ? inlinesToPlainText(block.inlines) : (block.text || "");
  return (
    <p key={bi} ref={audioRef} data-block-index={bi}
      className={[
        "reader-para",
        isAudioActive ? "audio-para-active" : "",
        block.align && ["left","center","right","justify"].includes(block.align) ? `reader-para--align-${block.align}` : "",
        block.font_category ? `reader-para--font-${block.font_category}` : "",
        isDialogueParagraph(plainText) ? "reader-para--dialogue" : "",
        kindClass(plainText),
        isEnglishHeavyParagraph(plainText) ? "reader-para--en-heavy" : "",
      ].filter(Boolean).join(" ")}
    >{inlineContent(block, ctx.marks, bi)}</p>
  )
}

const BLOCK_RENDERERS: Record<string, (block: any, bi: number, ctx: RenderCtx) => React.ReactNode> = {
  gap: renderGapBlock,
  hr: renderHrBlock,
  locked: renderLockedBlock,
  image: renderImageBlock,
  video: renderVideoBlock,
  gallery: renderGalleryBlock,
  yt: renderYtBlock,
  'yt-card': renderYtBlock,
  soundcloud: renderSoundcloudBlock,
  'soundcloud-card': renderSoundcloudBlock,
  'link-card': renderLinkCardBlock,
  comment: renderCommentBlock,
  bubble: renderBubbleBlock,
  box: (block, bi, ctx) => renderContainerBlock(block, bi, ctx, "reader-box"),
  callout: (block, bi, ctx) => renderContainerBlock(block, bi, ctx, "reader-callout"),
  pullquote: (block, bi, ctx) => renderContainerBlock(block, bi, ctx, "reader-pullquote"),
  spoiler: renderSpoilerBlock,
  replies: renderRepliesBlock,
}

// Unified block renderer — accepts both old-schema blocks (from parseBodyBlocks, have `text: string`)
// and new-schema blocks (server-computed, have `inlines: Inline[]`).
// Structural blocks (gap, hr, image) are identical in both schemas.
function renderBlock(block: any, bi: number, ctx: RenderCtx): React.ReactNode {
  const handler = BLOCK_RENDERERS[block.type]
  return handler ? handler(block, bi, ctx) : renderParaBlock(block, bi, ctx)
}

export function BodyText({
  body, blocks: propBlocks, marks = [], preview = false,
  bookId, imageBase = '',
  visualMode, readerAlign, idx,
  audio,
  onSetLightboxSrc, onImageLongPress,
}: Props) {
  // New-schema blocks from server take priority; fall back to parsing body text.
  const blocks = propBlocks && propBlocks.length > 0
    ? propBlocks
    : parseBodyBlocks(body, bookId, imageBase)

  const ctx: RenderCtx = { marks, preview, visualMode, idx, audio, bookId, imageBase, onSetLightboxSrc, onImageLongPress }

  return (
    <div className={[
      "reader-text",
      preview ? "reader-text--preview" : "",
      visualMode ? "reader-text--strip" : "",
      !preview && readerAlign === "justify" ? "reader-text--justify" : "",
    ].filter(Boolean).join(" ")}>
      {blocks.map((block: any, bi: number) => renderBlock(block, bi, ctx))}
    </div>
  )
}
