import { IconClose } from "../icons"
import React from "react";
import { Portal } from "./Portal";
import { useBackLayer } from "../data/backLayers";
;

// Shared centered dialog. Portal + scrim + card; Esc and backdrop close.
// Replaces the four hand-rolled modal shells (.col-modal* / .series-modal* /
// .adm-merge-inbox-* / .adm-modal*). Monochrome: no accent fill, one filled
// action per dialog (`.btn.btn--strong` in the footer). CSS: design/css/
// 4-overlays.css `.modal-*`.
//
//   <Modal title="New series" size="tall" onClose={close} onSubmit={submit}>
//     <ModalBody> …fields… </ModalBody>
//     <ModalFoot>
//       <button type="button" className="btn" onClick={close}>Cancel</button>
//       <button type="submit" className="btn btn--strong">생성</button>
//     </ModalFoot>
//   </Modal>

interface ModalProps {
  onClose: () => void;
  /** visible dialog title + a close button. Omit for a headless card. */
  title?: string;
  /** aria-label when there is no visible title */
  label?: string;
  /** card max-width: sm 340 / md 420 (default) / tall 500 */
  size?: "sm" | "md" | "tall";
  /** when set, the card renders as <form> and this fires on submit */
  onSubmit?: (e: React.FormEvent) => void;
  /** extra class on the card */
  className?: string;
  children: React.ReactNode;
}

export function Modal({ onClose, title, label, size = "md", onSubmit, className, children }: ModalProps) {
  useBackLayer(onClose);
  React.useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") { e.stopPropagation(); onClose(); }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const cardClass = `modal-card modal-card--${size}${className ? ` ${className}` : ""}`;
  const stop = (e: React.MouseEvent) => e.stopPropagation();

  const inner = (
    <>
      {title != null && (
        <div className="modal-head">
          <span className="modal-title">{title}</span>
          <button type="button" className="modal-x" onClick={onClose} aria-label="Close">
            <IconClose size={16} />
          </button>
        </div>
      )}
      {children}
    </>
  );

  return (
    <Portal>
      <div className="modal-overlay" onMouseDown={onClose}>
        {onSubmit ? (
          <form
            className={cardClass}
            role="dialog"
            aria-modal="true"
            aria-label={label ?? title}
            onMouseDown={stop}
            onSubmit={onSubmit}
          >
            {inner}
          </form>
        ) : (
          <div
            className={cardClass}
            role="dialog"
            aria-modal="true"
            aria-label={label ?? title}
            onMouseDown={stop}
          >
            {inner}
          </div>
        )}
      </div>
    </Portal>
  );
}

export function ModalBody({ flush, children }: { flush?: boolean; children: React.ReactNode }) {
  return <div className={`modal-body${flush ? " modal-body--flush" : ""}`}>{children}</div>;
}

export function ModalFoot({ split, children }: { split?: boolean; children: React.ReactNode }) {
  return <div className={`modal-foot${split ? " modal-foot--split" : ""}`}>{children}</div>;
}
