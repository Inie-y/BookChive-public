import React from "react"
import { IconCheck, IconChevron } from "../icons"
import { useIsDesktop } from "../hooks/useIsDesktop"
import { Popover } from "./Popover"
import { BottomSheet } from "./BottomSheet"
import type { SettingOption } from "./SettingField"

// One line per setting: "Adult images ........ Cover >". The line opens a list of the options (an anchored Popover on a
// desktop, a BottomSheet on a phone -- the same pair the card "..." menu uses), the current one is ticked. Used by the
// Settings page and the reader's settings modal.

interface SettingRowProps {
  label: string
  value: string
  options: SettingOption[]
  onChange: (value: string) => void
}

// A long list (side margin, line height) opens with the current value in view. Next frame: <Popover> places itself first.
function reveal(el: HTMLButtonElement | null) {
  if (el) requestAnimationFrame(() => el.scrollIntoView?.({ block: "nearest" }))
}

export function SettingRow({ label, value, options, onChange }: SettingRowProps) {
  const isDesktop = useIsDesktop()
  const [sheetOpen, setSheetOpen] = React.useState(false)
  const [inPlace, setInPlace] = React.useState(false)       // inside a dialog the choices unfold under the row
  const current = options.find(([v]) => v === value)

  const face = (
    <>
      <span className="setting-row__label">{label}</span>
      <span className="setting-row__value">{current ? current[1] : value}</span>
      <IconChevron size={14} className="setting-row__chevron" />
    </>
  )

  const list = (done: () => void) => (
    <div className="setting-row__options" role="listbox" aria-label={label}>
      {options.map(([v, text]) => (
        <button
          key={v}
          type="button"
          role="option"
          aria-selected={v === value}
          className="dropdown__item setting-row__option"
          ref={v === value ? reveal : undefined}
          onClick={() => { onChange(v); done() }}
        >
          <span>{text}</span>
          {v === value && <IconCheck size={14} />}
        </button>
      ))}
    </div>
  )

  if (isDesktop) {
    return (
      <Popover
        label={label}
        align="end"
        variant="menu"
        className="setting-row-popover"
        renderTrigger={p => (
          <button type="button" className="setting-row" {...p}>{face}</button>
        )}
      >
        {close => list(close)}
      </Popover>
    )
  }

  return (
    <>
      <button
        type="button"
        className="setting-row"
        aria-haspopup="dialog"
        aria-expanded={sheetOpen || inPlace}
        onClick={e => {
          // no sheet on top of a dialog: the dialog is already a sheet on a phone
          if (e.currentTarget.closest(".modal-card")) setInPlace(v => !v)
          else setSheetOpen(true)
        }}
      >
        {face}
      </button>
      {inPlace && <div className="setting-row__inline">{list(() => setInPlace(false))}</div>}
      {sheetOpen && (
        <BottomSheet label={label} overlayClassName="sheet--over-modal" onClose={() => setSheetOpen(false)}>
          {list(() => setSheetOpen(false))}
        </BottomSheet>
      )}
    </>
  )
}
