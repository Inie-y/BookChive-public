// An app left open does not load again when it comes back to the screen, so it kept showing the list it started with.
// This asks for the tiny library version and, only when it moved, takes the changed rows.
import type { Book } from "../types"
import { apiFetchLibraryVersion, apiLoadLibraryDelta } from "./libraryClient"
import { loadLibraryCache, saveLibraryCache } from "./libraryCache"

export async function catchUpLibrary(
  apply: (books: Book[], total: number) => void,
  reload: () => unknown,
): Promise<"current" | "updated" | "reloaded"> {
  const version = await apiFetchLibraryVersion()
  if (!version) return "current"                                  // offline, or the server cannot say
  const cached = await loadLibraryCache()
  // no kept list, or the first walk is still filling it: nothing to compare with
  if (!cached?.complete || cached.version === version) return "current"
  const delta = await apiLoadLibraryDelta(cached)
  if (!delta) { await reload(); return "reloaded" }               // too much changed (or the PC app): the whole list
  apply(delta.books, delta.total)
  void saveLibraryCache(delta.version, delta.total, delta.books)
  return "updated"
}
