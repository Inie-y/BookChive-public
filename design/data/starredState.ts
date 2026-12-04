// A book's star as the user sees it. Two sets describe what THIS device decided (useAnnotations): `starredIds` (starred
// here) and `unstarredIds` (un-starred here). Anything not in either follows the server's flag (`book.starred`).
//
// It used to be `starredIds.has(id) || book.starred`, which made a server-starred book impossible to un-star: removing the
// id from starredIds only fell back to the server flag, still true until the list was fetched again (2026-11-05, the star
// un-filled and came straight back). A decision made here has to beat the server's older answer.
export function resolveStarred(
  id: string,
  serverStarred: boolean | undefined,
  starredIds: Set<string>,
  unstarredIds: Set<string>,
): boolean {
  if (unstarredIds.has(id)) return false
  return starredIds.has(id) || !!serverStarred
}
