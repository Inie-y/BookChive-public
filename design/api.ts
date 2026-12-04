let _onUnauthorized: (() => void) | null = null;

export function setUnauthorizedHandler(fn: () => void) {
  _onUnauthorized = fn;
}

/** Open the sign-in screen. Also called by writes that bypass fetchJson (annotationOutbox.ts). */
export function notifyUnauthorized() {
  _onUnauthorized?.();
}

export async function fetchJson(url: string, options?: RequestInit): Promise<any> {
  const res = await fetch(url, options);
  if (res.status === 401) {
    notifyUnauthorized();
    throw new Error(`401 ${url}`);
  }
  if (!res.ok) throw new Error(`${res.status} ${url}`);
  return res.json();
}

// The merge-suggestion helpers (fetchMergeSuggestions / acceptMergeSuggestion /
// ignoreMergeSuggestion + the MergeSuggestion type) were removed 2026-09-06 with
// the Library home-screen merge sheet. The Admin merge tab (MergePanel.tsx) talks
// to /api/series/* directly. See devlogs/DEVLOG-2026-09.md.
