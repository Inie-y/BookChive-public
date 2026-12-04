// The one in-content loading indicator: centered, a small spinner and a faint label, fading in over 150ms.
// Every screen shows this instead of its own spinner / text / box (user ask 2026-10-14). `fullscreen` dims the
// whole page (a light 12% scrim) and blocks clicks; `inline` drops the vertical padding for use inside a row.
// Operation progress (the sync toast, long-op chip) is a different thing and keeps its own component.

export function LoadingPrimitive({ label = "Loading…", fullscreen = false, inline = false }: {
  label?: string
  fullscreen?: boolean
  inline?: boolean
}) {
  const mod = `${fullscreen ? " loading--fullscreen" : ""}${inline ? " loading--inline" : ""}`
  return (
    <div className={`loading${mod}`} role="status" aria-live="polite">
      <span className="loading__spinner" aria-hidden="true" />
      {label ? <span className="loading__label">{label}</span> : null}
    </div>
  )
}
