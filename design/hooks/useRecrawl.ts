// The public copy does not fetch pages: a book never changes from outside.
export type RecrawlStatus = "idle" | "requesting" | "polling" | "done" | "timeout" | "error"

export function useRecrawl(_bookId: string, _refetch: (bookId: string) => Promise<any>, _timeoutMs?: number) {
  return { status: "idle" as RecrawlStatus, message: "", trigger: (_chapters?: any[], _confirm?: boolean) => {} }
}
