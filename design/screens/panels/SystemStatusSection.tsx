import React from "react"
import { Card } from "../../components/Card"
import { formatAge } from "../../data/queuedOps"
import { backoffDelay } from "../../data/pcOffline"

// Settings > "Status": is the app (app.py on the PC) running, and when did the last sync to
// your-domain.example run. "Running" = GET /api/status answers: on the PC it is app.py itself; on
// your-domain.example the Worker proxies it to the PC and answers 503 {error:'offline'} when the PC is
// off. The `sync` block is core/sync_status.py (the sync-watch process's heartbeat file).

export interface SyncInfo {
  watcher: "never_run" | "running" | "failing" | "stale"
  heartbeat_age_seconds: number | null
  last_sync_at: number | null
  last_ok: boolean | null
  last_reason: string | null
  consecutive_failures: number
}

type Tone = "ok" | "warn" | "bad" | "dim"
export interface Described { value: string; tone: Tone; note?: string }

const POLL_MS = 5000
const MAX_POLL_MS = 30000
const TIMEOUT_MS = 4000

export function describeSync(sync: SyncInfo | null, appUp: boolean, nowSec: number): Described {
  if (!appUp) {
    if (sync?.last_sync_at == null) return { value: "Unknown", tone: "dim", note: "The app is off, so the last sync cannot be read." }
    const d = describeSync(sync, true, nowSec)
    return { ...d, tone: "dim", note: "The app is off; this is the last sync it reported." }
  }
  if (!sync) return { value: "Unknown", tone: "dim" }
  if (sync.watcher === "never_run") {
    return { value: "No sync yet", tone: "bad", note: "The sync watcher has never run (python server/manage.py sync-watch)." }
  }
  const stale = sync.watcher === "stale"
  const staleNote = "The sync watcher is not running — changes are not reaching your-domain.example."
  if (sync.last_sync_at == null) {
    return { value: "No sync yet", tone: stale ? "warn" : "dim", note: stale ? staleNote : undefined }
  }
  const ago = formatAge(nowSec - sync.last_sync_at)
  if (sync.last_ok === false) {
    const streak = sync.consecutive_failures > 0 ? ` · ${sync.consecutive_failures} in a row` : ""
    return { value: `${ago} · failed`, tone: "bad", note: `${sync.last_reason ?? "unknown reason"}${streak}${stale ? ` — ${staleNote}` : ""}` }
  }
  return { value: `${ago} · OK`, tone: stale ? "warn" : "ok", note: stale ? staleNote : undefined }
}

interface Reading { app: "checking" | "up" | "down"; sync: SyncInfo | null }

function useSystemStatus(): { reading: Reading; nowSec: number } {
  const [reading, setReading] = React.useState<Reading>({ app: "checking", sync: null })
  const [nowSec, setNowSec] = React.useState(() => Date.now() / 1000)
  React.useEffect(() => {
    let alive = true
    let timer: ReturnType<typeof setTimeout> | undefined
    let failures = 0
    async function tick() {
      const abort = new AbortController()
      const guard = setTimeout(() => abort.abort(), TIMEOUT_MS)
      try {
        const res = await fetch("/api/status", { signal: abort.signal })
        if (!res.ok) throw new Error(String(res.status))
        const body = await res.json()
        failures = 0
        if (alive) setReading({ app: "up", sync: (body && body.sync) || null })
      } catch {
        failures += 1
        let saved: SyncInfo | null = null      // PC off: your-domain.example keeps the last sync the PC reported
        try {
          const r = await fetch("/api/sync-status", { signal: abort.signal })
          const b = r.ok ? await r.json() : null
          if (b && b.sync && b.sync.last_sync_at) saved = { watcher: "running", heartbeat_age_seconds: null, ...b.sync }
        } catch { /* no saved record either */ }
        if (alive) setReading({ app: "down", sync: saved })   // 503 offline, network error or timeout
      } finally {
        clearTimeout(guard)
        if (alive) {
          setNowSec(Date.now() / 1000)
          timer = setTimeout(tick, backoffDelay(failures, POLL_MS, MAX_POLL_MS))   // PC off: back off instead of hammering
        }
      }
    }
    tick()
    return () => { alive = false; if (timer) clearTimeout(timer) }
  }, [])
  return { reading, nowSec }
}

function Row({ label, value, tone, note }: { label: string; value: string; tone: Tone; note?: string }) {
  return (
    <div className="sys-row">
      <div className="sys-row__main">
        <div className="sys-row__label">{label}</div>
        {note && <div className="sys-row__note">{note}</div>}
      </div>
      <div className={`sys-row__value sys-row__value--${tone}`}>{value}</div>
    </div>
  )
}

export function SystemStatusSection() {
  const { reading, nowSec } = useSystemStatus()
  const appUp = reading.app === "up"
  const app: Described =
    reading.app === "checking" ? { value: "Checking…", tone: "dim" }
    : appUp ? { value: "Running", tone: "ok" }
    : { value: "Not running", tone: "bad", note: "Changes made on the web are queued until it starts." }
  const lastSync: Described = reading.app === "checking"
    ? { value: "Checking…", tone: "dim" }
    : describeSync(reading.sync, appUp, nowSec)
  return (
    <section className="util-section">
      <div className="h4 h4--row"><span>{"Status"}</span></div>
      <Card>
        <Row label="App" value={app.value} tone={app.tone} note={app.note} />
        <Row label="Last sync to your-domain.example" value={lastSync.value} tone={lastSync.tone} note={lastSync.note} />
      </Card>
    </section>
  )
}
