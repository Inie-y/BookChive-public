import React from "react"
import { AuthorAvatar } from "../../components/AuthorAvatar"
import { BookCover } from "../../components/BookCover"
import { isPcOffline } from "../../data/pcOffline"
import { notifyRefresh } from "../admin/adminApi"
import { ConfirmModal } from "./modals"
import { removeAuthorAvatar, removeSeriesCover, uploadAuthorAvatar, uploadSeriesCover } from "./seriesImagesApi"

type Which = "cover" | "avatar"

type SeriesImagesProps = {
  series: {
    id: string
    display_title?: string
    title?: string
    display_author?: string
    author?: string
    author_key?: string
    cover?: string
    has_custom_cover?: boolean
    author_avatar?: string
    has_custom_avatar?: boolean
  }
  /** re-read the series after a change (the removal falls back to the book's own picture, which only the server knows) */
  onChanged: () => Promise<void> | void
  setToast?: (message: string) => void
}

function ImageSlot({ label, preview, hasCustom, busy, disabled, hint, onPick, onRemove }: {
  label: string
  preview: React.ReactNode
  hasCustom: boolean
  busy: boolean
  disabled?: boolean
  hint?: string
  onPick: (file: File) => void
  onRemove: () => void
}) {
  const input = React.useRef<HTMLInputElement>(null)
  return (
    <div className="series-image-slot">
      {preview}
      <span className="series-image-slot__label">{label}</span>
      <div className="series-image-slot__actions">
        <button type="button" className="adm-btn adm-btn--ghost adm-btn--sm" disabled={busy || disabled}
          title={hint} onClick={() => input.current?.click()}>
          {hasCustom ? "Change" : "Set"}
        </button>
        {hasCustom && (
          <button type="button" className="adm-btn adm-btn--danger adm-btn--sm" disabled={busy} onClick={onRemove}>
            Remove
          </button>
        )}
      </div>
      <input ref={input} type="file" accept="image/*" hidden
        onChange={e => {
          const file = e.target.files?.[0]
          e.target.value = ""                       // the same file can be picked again after a removal
          if (file) onPick(file)
        }} />
    </div>
  )
}

export function SeriesImages({ series, onChanged, setToast }: SeriesImagesProps) {
  const [busy, setBusy] = React.useState<Which | "">("")
  const [confirm, setConfirm] = React.useState<Which | null>(null)
  const title = series.display_title || series.title || series.id
  const author = series.display_author || series.author || ""
  const authorKey = series.author_key || ""

  async function run(which: Which, verb: string, work: () => Promise<unknown>) {
    setBusy(which)
    try {
      await work()
      await onChanged()
      notifyRefresh()
      setToast?.(`${which === "cover" ? "Cover" : "Profile picture"} ${verb}`)
    } catch (e) {
      const message = isPcOffline(e) ? "the PC is off: pictures can only be changed while it is running" : (e as Error).message
      setToast?.(`${which === "cover" ? "Cover" : "Profile picture"} failed: ${message}`)
    } finally {
      setBusy("")
    }
  }

  const coverSrc = series.cover || ""
  const avatarSrc = series.author_avatar || ""
  return (
    <div className="series-images">
      <ImageSlot
        label="Cover"
        preview={<div className="series-image-slot__cover"><BookCover key={coverSrc} book={{ title, cover: coverSrc }} variant="detail" /></div>}
        hasCustom={!!series.has_custom_cover}
        busy={busy === "cover"}
        onPick={file => run("cover", "saved", () => uploadSeriesCover(series.id, file))}
        onRemove={() => setConfirm("cover")}
      />
      <ImageSlot
        label={author ? `${author}'s picture` : "Author picture"}
        preview={<AuthorAvatar key={avatarSrc} src={avatarSrc} name={author} size={56} />}
        hasCustom={!!series.has_custom_avatar}
        busy={busy === "avatar"}
        disabled={!authorKey}
        hint={authorKey ? undefined : "This series has no author to attach a picture to"}
        onPick={file => run("avatar", "saved", () => uploadAuthorAvatar(authorKey, file))}
        onRemove={() => setConfirm("avatar")}
      />
      {confirm && (
        <ConfirmModal
          message={confirm === "cover"
            ? `Remove the cover you set for "${title}"?\nThe first entry's own picture is shown again.`
            : `Remove the profile picture you set for ${author || "this author"}?\nThe original picture is shown again.`}
          onConfirm={() => {
            const which = confirm
            setConfirm(null)
            run(which, "removed", () => (which === "cover" ? removeSeriesCover(series.id) : removeAuthorAvatar(authorKey)))
          }}
          onCancel={() => setConfirm(null)}
        />
      )}
    </div>
  )
}
