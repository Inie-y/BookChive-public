import React from "react"
import { ActionBtn } from "./ActionBtn"
import { announceQueued, isQueuedResponse } from "../data/queuedOps"
import {
  MARKER_LINE_RE, caretRangeAt, dragHasFiles, imageSpanHtml, markerSpanHtml, pastedImageFiles, picturesToMarkers,
  sanitizePastedHtml, unescapeText, uploadFileName,
} from "./chapterEditorImages"

// ── WYSIWYG editor helpers ─────────────────────────────────────────────────

// bookId: where a local `[삽화: images/x.webp]` marker's picture lives (the same library image route the reader uses).
export function mdToHtml(text: string, bookId = ""): string {
  const esc = text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  // Media markers ([삽화:] [움짤:] [gif:] [갤러리:]) are parked behind placeholders so the bold / italic rules below never
  // read a "*" inside a URL; a marker with nothing to draw is left as the text it was.
  const pictures: string[] = [];
  const parked = esc.replace(MARKER_LINE_RE, (line: string, kind: string, raw: string) => {
    const span = markerSpanHtml(kind, unescapeText(raw), bookId);
    if (!span) return line;
    pictures.push(span);
    return `${pictures.length - 1}`;
  });
  const b = parked.replace(/\*\*([^*]+?)\*\*/g, '<strong>$1</strong>');
  const i = b.replace(/(?<!\*)\*([^*\n]+?)\*(?!\*)/g, '<em>$1</em>');
  const html = i.split('\n\n').map(p => `<p>${p.replace(/\n/g, '<br>')}</p>`).join('\n');
  return html.replace(/(\d+)/g, (_m, n: string) => pictures[Number(n)]);
}

export function htmlToMd(html: string): string {
  return picturesToMarkers(html)
    .replace(/<strong>([\s\S]*?)<\/strong>/gi, '**$1**')
    .replace(/<b>([\s\S]*?)<\/b>/gi, '**$1**')
    .replace(/<em>([\s\S]*?)<\/em>/gi, '*$1*')
    .replace(/<i>([\s\S]*?)<\/i>/gi, '*$1*')
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/p>\s*<p>/gi, '\n\n')
    .replace(/^<p>([\s\S]*?)<\/p>$/gim, '$1')
    .replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
    .replace(/<[^>]+>/g, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

// Exposed so a parent (e.g. BookEditPage, see devlogs/TODO.md "BookEditPage
// currently has TWO independent save buttons") can trigger a save itself
// and fold the result into one combined save action, instead of this panel
// owning its own separate save button. Returns whether the save succeeded
// (false on validation failure or a request error -- the panel still shows
// its own inline message either way).
export interface ChapterEditorPanelHandle {
  save: () => Promise<boolean>
}

function CepActions({ msg, onCancel, saving, hideSaveButton, save }: {
  msg: string
  onCancel?: () => void
  saving: boolean
  hideSaveButton: boolean
  save: () => void
}) {
  if (!msg && !onCancel && hideSaveButton) return null
  return (
    <div className="cep__actions">
      {msg && <span className={`adm-msg ${msg.startsWith("Error") || msg.startsWith("Error") ? "adm-msg--err" : "adm-msg--ok"}`}>{msg}</span>}
      {onCancel && (
        <button className="adm-btn adm-btn--ghost" disabled={saving} onClick={onCancel}>
          {"Cancel"}
        </button>
      )}
      {!hideSaveButton && (
        <button className="adm-btn adm-btn--primary" onClick={save} disabled={saving}>
          {saving ? ("Saving…") : ("Save")}
        </button>
      )}
    </div>
  )
}

export const ChapterEditorPanel = React.forwardRef<ChapterEditorPanelHandle, {
  bookId: string
  chapterIndex: number
  chapterTitle: string
  chapterBody: string
  chapterAdult?: boolean
  // When true, this panel's own save button is hidden -- the parent is
  // expected to trigger save() via ref instead (BookEditPage's case).
  // Defaults to false so BookPanel.tsx's existing standalone usage is
  // unaffected.
  hideSaveButton?: boolean
  onSaved: (patch: { title: string; body: string; adult: boolean }) => void
  onCancel?: () => void
  onDeleteRequest?: () => void
  // Fires on the first edit after a (re)mount, mirroring the internal
  // `dirty` state below -- lets a parent (BookEditPage) that owns its own
  // combined save/navigation-guard state find out this panel has an
  // unsaved edit, since `dirty` itself was previously never surfaced.
  onDirty?: () => void
  // Why a save did not happen ("Error: ...", "Queued -- ..."): the parent shows it next to its own save state.
  onMessage?: (message: string) => void
}>(function ChapterEditorPanel({
  bookId,
  chapterIndex,
  chapterTitle,
  chapterBody,
  chapterAdult = false,
  hideSaveButton = false,
  onSaved,
  onCancel,
  onDeleteRequest,
  onDirty,
  onMessage,
}, ref) {
  const [title, setTitle]   = React.useState(chapterTitle)
  const [adult, setAdult]   = React.useState(chapterAdult)
  const [dirty, setDirty]   = React.useState(false)
  const [saving, setSaving] = React.useState(false)
  const [msg, setMsg]       = React.useState("")
  const [dropping, setDropping] = React.useState(false)     // image files are being dragged over the body
  const bodyRef = React.useRef<HTMLDivElement>(null)
  // What this panel itself last saved, and which chapter it showed: when the parent hands that same text back (its
  // reaction to onSaved), the editor must NOT be reset -- with autosave that would happen mid-typing, jump the caret
  // and swallow what was typed while the request was in flight.
  const savedRef = React.useRef<{ title: string; body: string } | null>(null)
  const shownKey = React.useRef(`${bookId}:${chapterIndex}`)

  function markDirty() { setDirty(true); onDirty?.() }

  React.useEffect(() => {
    const key = `${bookId}:${chapterIndex}`
    const sameChapter = shownKey.current === key
    shownKey.current = key
    if (sameChapter && savedRef.current && savedRef.current.title === chapterTitle && savedRef.current.body === chapterBody) return
    setTitle(chapterTitle)
    setAdult(chapterAdult)
    setDirty(false)
    setMsg("")
    if (bodyRef.current) bodyRef.current.innerHTML = mdToHtml(chapterBody, bookId)
  }, [bookId, chapterIndex, chapterTitle, chapterBody, chapterAdult])

  function applyFormat(cmd: string) {
    bodyRef.current?.focus()
    document.execCommand(cmd, false)
  }

  // Pictures (2026-11-03): the body shows [삽화:] markers as pictures (chapterEditorImages.ts); a picture is removed with
  // its x button, and added by pasting -- an image file (screenshot, "Copy image") is uploaded to this book first, an
  // <img> in copied web HTML is kept as an external-URL marker. Plain-text pastes are left to the browser.
  function insertHtml(html: string, range: Range | null = null) {
    const body = bodyRef.current
    if (!body) return
    body.focus()
    if (range) {
      const selection = window.getSelection()
      selection?.removeAllRanges()
      selection?.addRange(range)
    }
    document.execCommand("insertHTML", false, html)
    markDirty()
  }

  async function insertImageFiles(files: File[], range: Range | null) {
    setMsg("Uploading image…")
    let place = range                       // only the first picture goes where the caret was; the rest follow it
    for (const file of files) {
      const name = uploadFileName(file)
      if (!name) { setMsg("Error: unsupported image type"); continue }
      const form = new FormData()
      form.append("book_id", bookId)
      form.append("image", file, name)
      try {
        const res = await fetch("/api/book/image-upload", { method: "POST", body: form })
        const data = await res.json().catch(() => ({}))
        if (res.status === 503) throw new Error("the PC is off. A picture can only be added while it is running (it names the file)")
        if (!res.ok || !data.filename) throw new Error(data.error || `HTTP ${res.status}`)
        insertHtml(imageSpanHtml(`images/${data.filename}`, bookId), place)
        place = null
        setMsg("")
      } catch (e: any) {
        setMsg(`Error: ${e.message}`)
      }
    }
  }

  // A paste or a drop that carries pictures: image FILES are uploaded, an <img> in copied web HTML is kept as an
  // external-URL marker. True = taken over (the caller cancels the browser's own handling); false = leave it alone.
  function takePictures(data: DataTransfer | null, range: Range | null): boolean {
    const files = pastedImageFiles(data)
    if (files.length) {
      void insertImageFiles(files, range)
      return true
    }
    const html = data?.getData("text/html") || ""
    if (!/<img\b/i.test(html)) return false           // text only: the browser handles it as before
    const cleaned = sanitizePastedHtml(html, bookId)
    if (!cleaned.includes("cep__img")) return false   // no picture worth keeping (e.g. a data: URL)
    insertHtml(cleaned, range)
    return true
  }

  function currentRange(): Range | null {
    const selection = window.getSelection()
    return selection && selection.rangeCount ? selection.getRangeAt(0).cloneRange() : null
  }

  function handlePaste(e: React.ClipboardEvent<HTMLDivElement>) {
    if (takePictures(e.clipboardData, currentRange())) e.preventDefault()
  }

  function handleDrop(e: React.DragEvent<HTMLDivElement>) {
    setDropping(false)
    const body = bodyRef.current
    if (takePictures(e.dataTransfer, body ? caretRangeAt(e.clientX, e.clientY, body) : null)) e.preventDefault()
  }

  function handleDragLeave(e: React.DragEvent<HTMLDivElement>) {
    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDropping(false)   // moving onto a child is not leaving
  }

  function handleBodyClick(e: React.MouseEvent<HTMLDivElement>) {
    const remove = (e.target as HTMLElement).closest?.(".cep__img-del")
    if (!remove) return
    remove.closest(".cep__img")?.remove()
    markDirty()
  }

  async function save(): Promise<boolean> {
    if (!title.trim()) { setMsg("Title is required"); onMessage?.("Chapter title is required"); return false }
    const body = bodyRef.current ? htmlToMd(bodyRef.current.innerHTML) : chapterBody
    setSaving(true); setMsg("")
    try {
      const res = await fetch("/api/book/chapter", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: bookId, chapterIndex, title: title.trim(), body, adult }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`)
      if (isQueuedResponse(res)) {        // not saved yet: the PC applies it later
        announceQueued("/api/book/chapter")
        setMsg("Queued — saves when your PC is online")
        onMessage?.("Queued — saves when your PC is online")
        return false
      }
      savedRef.current = { title: title.trim(), body }
      setDirty(false)
      setMsg("Chapter saved")
      onSaved({ title: title.trim(), body, adult })
      return true
    } catch (e: any) {
      setMsg(`${"Error"}: ${e.message}`)
      onMessage?.(`Chapter: ${e.message}`)
      return false
    } finally {
      setSaving(false)
    }
  }

  React.useImperativeHandle(ref, () => ({ save }))

  return (
    <div className="cep">
      <div className="cep__nav">
        <span className="adm-section-title">{"Edit chapter"}</span>
        {dirty && <span className="cep__dirty">{"Unsaved"}</span>}
      </div>

      <div className="cep__field">
        <label className="cep__label">{"Chapter title"}</label>
        <input
          className="adm-input"
          value={title}
          onChange={e => { setTitle(e.target.value); markDirty() }}
          onKeyDown={e => { if (e.key === "Enter") { e.preventDefault(); bodyRef.current?.focus() } }}
        />
      </div>

      <div className="cep__toolbar" role="toolbar" aria-label="Formatting">
        <button type="button" className="editor-tool editor-tool--bold"
          title="Bold (Ctrl+B)" aria-label="Bold"
          onMouseDown={e => { e.preventDefault(); applyFormat("bold") }}><strong>B</strong></button>
        <button type="button" className="editor-tool editor-tool--italic"
          title="Italic (Ctrl+I)" aria-label="Italic"
          onMouseDown={e => { e.preventDefault(); applyFormat("italic") }}><em>I</em></button>
        <button type="button" className="editor-tool editor-tool--underline"
          title="Underline (Ctrl+U)" aria-label="Underline"
          onMouseDown={e => { e.preventDefault(); applyFormat("underline") }}>U</button>
        <div className="cep__sep" />
        <label className="adult-toggle" title={"Mark as adult"}>
          <input type="checkbox" checked={adult}
            onChange={e => { setAdult(e.target.checked); markDirty() }}
            disabled={saving} />
          <span>19</span>
        </label>
        {onDeleteRequest && (
          <ActionBtn tone="danger" className="action-btn--start" disabled={saving}
            onClick={onDeleteRequest} title={"Delete chapter"}>
            Delete
          </ActionBtn>
        )}
      </div>

      <div
        ref={bodyRef}
        className={`cep__body${dropping ? " cep__body--drop" : ""}`}
        contentEditable
        suppressContentEditableWarning
        role="textbox"
        aria-label={"Chapter body"}
        onInput={markDirty}
        onPaste={handlePaste}
        onDragEnter={e => { if (dragHasFiles(e.dataTransfer)) setDropping(true) }}
        onDragOver={e => { if (dragHasFiles(e.dataTransfer)) e.preventDefault() }}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        onClick={handleBodyClick}
        onKeyDown={e => {
          if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey &&
              (e.key === "s" || e.key === "S")) {
            e.preventDefault(); save()
          }
        }}
      />

      <CepActions msg={msg} onCancel={onCancel} saving={saving} hideSaveButton={hideSaveButton} save={save} />
    </div>
  )
})
