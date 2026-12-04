import { IconClose } from "../../../icons"
import React from "react"
import { ActionBtn } from "../../../components/ActionBtn"
import { Sheet } from "../../../components/Sheet"

interface NoteSheetProps {
  quote: string
  draft: string
  onSave: (note: string) => void
  onClose: () => void
}

export function NoteSheet({ quote, draft, onSave, onClose }: NoteSheetProps) {
  const [value, setValue] = React.useState(draft)
  return (
    <Sheet onClose={onClose} className="fix-sheet">
      <div className="sheet-head">
        <div>
          <div className="sheet-title">{"Note"}</div>
        </div>
        <button className="icon-btn" onClick={onClose} aria-label="Close"><IconClose /></button>
      </div>
      <div className="fix-sheet__original">{quote}</div>
      <textarea
        className="form-textarea fix-sheet__input"
        value={value}
        onChange={e => setValue(e.target.value)}
        placeholder={"Add your thoughts on this highlight"}
        rows={4}
        autoFocus
      />
      <div className="fix-sheet__actions">
        <ActionBtn onClick={onClose}>{"Cancel"}</ActionBtn>
        <ActionBtn
          tone="primary"
          disabled={value === draft}
          onClick={() => onSave(value.trim())}
        >
          {"Save"}
        </ActionBtn>
      </div>
    </Sheet>
  )
}
