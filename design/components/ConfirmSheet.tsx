import { Sheet } from "./Sheet";

type ConfirmSheetProps = {
  open: boolean;
  title: string;
  message: string;
  detail?: string;
  confirmLabel: string;
  cancelLabel?: string;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
};

export function ConfirmSheet({
  open,
  title,
  message,
  detail,
  confirmLabel,
  cancelLabel = "Cancel",
  busy = false,
  onConfirm,
  onCancel,
}: ConfirmSheetProps) {
  if (!open) return null;
  return (
    <Sheet onClose={onCancel} overlayClassName="confirm-sheet" className="sheet-card--confirm">
      <div className="confirm-sheet__body">
        <div className="confirm-sheet__eyebrow">{title}</div>
        <div className="confirm-sheet__message">{message}</div>
        {detail && <div className="p p--soft confirm-sheet__detail">{detail}</div>}
      </div>
      <div className="confirm-sheet__actions">
        <button className="btn btn--ghost" onClick={onCancel} disabled={busy}>
          {cancelLabel}
        </button>
        <button className="btn btn--danger" onClick={onConfirm} disabled={busy}>
          {confirmLabel}
        </button>
      </div>
    </Sheet>
  );
}
