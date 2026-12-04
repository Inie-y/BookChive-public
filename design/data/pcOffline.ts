// your-domain.example proxies PC-only routes to app.py. When the PC is off the Worker answers 503 {error: "offline"}.
// Callers used to see the bare word "offline" (or an empty list that read like data loss: "No series yet"), so every
// PC-only fetch helper turns that answer into a PcOfflineError and the screens say what is actually wrong.

export const PC_OFFLINE_MESSAGE = "PC offline"

export class PcOfflineError extends Error {
  readonly offline = true
  constructor() { super(PC_OFFLINE_MESSAGE) }
}

export function isPcOffline(e: unknown): boolean {
  return e instanceof PcOfflineError
}

/** Throws PcOfflineError for the Worker's "PC unreachable" answer; any other failure is left to the caller. */
export function throwIfPcOffline(status: number, body: any): void {
  if (status === 503 && body && body.error === "offline") throw new PcOfflineError()
}

/** Polling delay that backs off while the PC stays unreachable: base, 2x, 4x ... capped at maxMs. */
export function backoffDelay(failures: number, baseMs: number, maxMs: number): number {
  if (failures <= 0) return baseMs
  return Math.min(maxMs, baseMs * 2 ** Math.min(failures, 10))
}
