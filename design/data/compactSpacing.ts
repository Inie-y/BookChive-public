// The reading setting "Tight lists and comments" (on unless turned off), kept in this browser. reader.css reads the
// attribute on <html>.
const KEY = "bc_compact_spacing"

export function compactSpacing(): "on" | "off" {
  try { return localStorage.getItem(KEY) === "off" ? "off" : "on" } catch { return "on" }
}

function apply(value: string) {
  if (typeof document !== "undefined") document.documentElement.dataset.compactSpacing = value
}

export function setCompactSpacing(value: "on" | "off") {
  try { localStorage.setItem(KEY, value) } catch { /* storage off: for this visit only */ }
  apply(value)
}

apply(compactSpacing())
