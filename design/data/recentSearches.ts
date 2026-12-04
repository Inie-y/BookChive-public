// The search page's "Recent" list: the last few terms, kept in this browser. It used to start from a hardcoded example seed
// and never persist (see devlogs/TODO.md); it now lives here so the search screen, Settings and the app share one store.
export const RECENT_STORAGE_KEY = "bookchive.recentSearches"

export function loadRecentSearches(): string[] {
  try {
    const parsed = JSON.parse(localStorage.getItem(RECENT_STORAGE_KEY) || "[]")
    return Array.isArray(parsed) ? parsed.filter((x) => typeof x === "string") : []
  } catch {
    return []
  }
}

export function saveRecentSearches(list: string[]): void {
  try {
    localStorage.setItem(RECENT_STORAGE_KEY, JSON.stringify(list))
  } catch { /* localStorage unavailable (private mode/quota) -- just won't persist */ }
}

export function clearRecentSearches(): void {
  try {
    localStorage.removeItem(RECENT_STORAGE_KEY)
  } catch { /* nothing stored that could be removed */ }
}
