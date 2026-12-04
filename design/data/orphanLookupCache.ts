// Notes asks the server about a book that is gone; once it answered 404, do not ask again for a while.

const KEY = "bc_orphan_missing";
export const MISSING_TTL_MS = 7 * 24 * 60 * 60 * 1000;

type Store = Pick<Storage, "getItem" | "setItem">;

function defaultStore(): Store | null {
  try { return window.localStorage; } catch { return null; }
}

function read(store: Store): Record<string, number> {
  try {
    const parsed = JSON.parse(store.getItem(KEY) || "{}");
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
  } catch {
    return {};
  }
}

export function isKnownMissing(id: string, now = Date.now(), store: Store | null = defaultStore()): boolean {
  if (!store) return false;
  const at = read(store)[id];
  return typeof at === "number" && now - at < MISSING_TTL_MS;
}

export function markMissing(id: string, now = Date.now(), store: Store | null = defaultStore()): void {
  if (!store) return;
  const fresh: Record<string, number> = {};
  for (const [k, at] of Object.entries(read(store))) {
    if (typeof at === "number" && now - at < MISSING_TTL_MS) fresh[k] = at;
  }
  fresh[id] = now;
  try { store.setItem(KEY, JSON.stringify(fresh)); } catch { /* storage full or blocked: ask again next time */ }
}
