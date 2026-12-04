import React from "react"
import { ActionBtn } from "../../../components/ActionBtn"

// The one floating panel of the reader (text selection, saved highlight, image): every divider and note editor (buttons are ActionBtn)
// of those panels comes from here, so a new action cannot get its own font, weight or height.

export type SelPanelLayout = "pill" | "bottom" | "card" | "top"

type PanelProps = React.HTMLAttributes<HTMLDivElement> & { layout?: SelPanelLayout }

/** `pill`: a row above the selection (placed by --sel-x/--sel-y). `bottom`: the same row at the screen bottom (touch).
 *  `card`: a column next to a highlight (--hl-left/--hl-top). `top`: a column at the top, clear of the keyboard. */
export const SelPanel = React.forwardRef<HTMLDivElement, PanelProps>(function SelPanel(
  { layout = "pill", className, ...rest }, ref,
) {
  return <div ref={ref} className={`sel-panel sel-panel--${layout}${className ? ` ${className}` : ""}`} {...rest} />
})

export function SelDivider() {
  return <span className="sel-divider" />
}

export function SelActions({ end, children }: { end?: boolean; children: React.ReactNode }) {
  return <div className={`sel-panel__actions${end ? " sel-panel__actions--end" : ""}`}>{children}</div>
}

/** Note text box + Cancel / Save, shared by the text and the image note panels. */
export function SelNoteEditor({ value, onChange, placeholder, onCancel, onSave }: {
  value: string
  onChange: (v: string) => void
  placeholder: string
  onCancel: () => void
  onSave: () => void
}) {
  return (
    <div className="sel-panel__editor">
      <textarea
        className="form-textarea sel-panel__input"
        value={value}
        onChange={e => onChange(e.target.value)}
        placeholder={placeholder}
        rows={3}
        autoFocus
      />
      <SelActions end>
        <ActionBtn onClick={onCancel}>Cancel</ActionBtn>
        <SelDivider />
        <ActionBtn onClick={onSave}>Save</ActionBtn>
      </SelActions>
    </div>
  )
}
