// The numbered Library list keeps its page in the URL (`/library?page=5`) so that
// back / forward / refresh land on the same page instead of page 1. Pure helpers
// only: reading and writing window.history lives in hooks/useLibraryPage.ts.

/** Page number carried by a query string; anything missing or malformed is page 1. */
export function readLibraryPage(search: string): number {
  const raw = new URLSearchParams(search).get("page");
  if (raw === null || !/^\d+$/.test(raw)) return 1;
  const n = Number(raw);
  return Number.isSafeInteger(n) && n >= 1 ? n : 1;
}

/** `pathname + search` with `page` set (page 1 is the default, so it carries no param). Other params are kept. */
export function libraryUrlWithPage(pathname: string, search: string, page: number): string {
  const params = new URLSearchParams(search);
  if (page > 1) params.set("page", String(page));
  else params.delete("page");
  const qs = params.toString();
  return qs ? `${pathname}?${qs}` : pathname;
}
