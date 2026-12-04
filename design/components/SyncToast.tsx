import { shortToast } from "../data/toastText";

// Notice of a library refresh that went wrong: an error / degraded notice (click to dismiss). A successful refresh
// shows nothing (the "N books synced" toast was removed 2026-10-15) and there is no in-progress variant either.
// Only the short label is drawn; the reason (`sub`) and the full label stay in the tooltip.
interface SyncToastProps {
  toast: { type: string; label: string; sub?: string } | null;
  onDismiss: () => void;
}

export function SyncToast({ toast, onDismiss }: SyncToastProps) {
  if (!toast) return null;
  const detail = [toast.label, toast.sub].filter(Boolean).join(" — ");
  return (
    <div
      className={`sync-toast sync-toast--${toast.type} sync-toast--dismissible`}
      role="alert"
      aria-live="assertive"
      title={detail}
      onClick={onDismiss}
    >
      <span className="sync-toast__icon">!</span>
      <div className="sync-toast__body">
        <b className="sync-toast__label">{shortToast(toast.label)}</b>
      </div>
    </div>
  );
}
