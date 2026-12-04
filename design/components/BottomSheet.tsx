import React from "react";
import { Sheet } from "./Sheet";
import { IconClose } from "../icons";

// MOBILE-ONLY. On desktop use <Popover> for the same content -- swap the two by
// `useIsDesktop()` at the call site:
//
//   isDesktop
//     ? <Popover label={label} renderTrigger={...}>{panel}</Popover>
//     : (<>
//         <button onClick={() => setOpen(true)} aria-haspopup="dialog">…</button>
//         {open && <BottomSheet label={label} onClose={() => setOpen(false)}>{panel}</BottomSheet>}
//       </>)
//
// This is the compact, small-content sheet (`.sheet-card--panel`), built on the
// shared <Sheet> primitive (Portal + `.sheet` scrim + grip + close-on-backdrop).
// The reader's full-height settings / confirm sheets use <Sheet> directly.

interface BottomSheetProps {
  /** aria-label for the sheet's dialog region */
  label: string;
  onClose: () => void;
  /** extra class on the scrim, e.g. to open above a <Modal> */
  overlayClassName?: string;
  children: React.ReactNode;
}

export function BottomSheet({ label, onClose, overlayClassName, children }: BottomSheetProps) {
  React.useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") { e.stopPropagation(); onClose(); }
    }
    // capture: runs before a <Modal>'s own Esc listener, so only this sheet closes
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  return (
    <Sheet onClose={onClose} className="sheet-card--panel" overlayClassName={overlayClassName}>
      <div role="dialog" aria-label={label}>
        <div className="sheet-head sheet-head--panel">
          <span className="sheet-title">{label}</span>
          <button type="button" className="icon-btn" aria-label="Close" onClick={onClose}><IconClose size={18} /></button>
        </div>
        <div className="sheet-panel__body">{children}</div>
      </div>
    </Sheet>
  );
}
