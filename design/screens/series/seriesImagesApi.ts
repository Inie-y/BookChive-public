// Set / remove a series cover or an author profile picture. A picture is a file upload, so unlike the other series
// writes it cannot wait in the offline queue: with the PC off it fails with a message that says so.
import { throwIfPcOffline } from "../../data/pcOffline"

export const MAX_IMAGE_BYTES = 12 * 1024 * 1024

async function send(url: string, init: RequestInit): Promise<Record<string, unknown>> {
  const res = await fetch(url, init)
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    throwIfPcOffline(res.status, data)
    throw new Error(typeof data.error === "string" && data.error ? data.error : res.statusText || `HTTP ${res.status}`)
  }
  return data
}

function upload(url: string, field: string, owner: string, file: File): Promise<Record<string, unknown>> {
  if (file.size > MAX_IMAGE_BYTES) return Promise.reject(new Error("image is larger than 12 MB"))
  const form = new FormData()
  form.append(field, owner)
  form.append("image", file, file.name)
  return send(url, { method: "POST", body: form })
}

function remove(url: string, body: Record<string, string>): Promise<Record<string, unknown>> {
  return send(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
}

export const uploadSeriesCover = (seriesId: string, file: File) => upload("/api/series/cover", "id", seriesId, file)
export const removeSeriesCover = (seriesId: string) => remove("/api/series/cover/delete", { id: seriesId })
export const uploadAuthorAvatar = (authorKey: string, file: File) => upload("/api/author/avatar", "author_key", authorKey, file)
export const removeAuthorAvatar = (authorKey: string) => remove("/api/author/avatar/delete", { author_key: authorKey })
