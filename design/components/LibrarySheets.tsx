import React from "react";
import { Sheet } from "./Sheet";
import { LoadingPrimitive } from "./LoadingPrimitive";
import { IconClose } from "../icons";

export function TrashSheet({ onClose, onRestored, onPurged }: {
  onClose: () => void
  onRestored: () => void
  onPurged: () => void
}) {
  const [items, setItems] = React.useState<any[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [busy, setBusy] = React.useState<string | null>(null);
  const [purgeConfirm, setPurgeConfirm] = React.useState(false);

  React.useEffect(() => {
    fetch('/api/trash')
      .then(r => r.json())
      .then(d => { setItems(d.items || []); setLoading(false); })
      .catch(() => setLoading(false));
  }, []);

  function displayName(item: any) {
    if (item.title) return item.title;
    return String(item.id).replace(/\.raw$/, '').replace(/\.txt$/, '');
  }

  function daysUntilDeletion(item: any) {
    const days = Math.ceil((new Date(item.expires).getTime() - Date.now()) / 86400000);
    if (days <= 0) return 'Deletes today';
    return `Deletes in ${days} day${days > 1 ? 's' : ''}`;
  }

  // "author  ·  Deletes in 30 days": the name line stays the title alone, so long titles do not push the author around.
  function metaLine(item: any) {
    return [item.title ? item.author : "", daysUntilDeletion(item)].filter(Boolean).join(" · ");
  }

  async function restore(item: any) {
    setBusy(item.id);
    try {
      const res = await fetch(`/api/trash/${encodeURIComponent(item.id)}/restore`, { method: 'POST' });
      if (!res.ok) throw new Error('restore failed');
      setItems(prev => prev.filter(i => i.id !== item.id));
      onRestored();
    } catch {}
    setBusy(null);
  }

  async function purge() {
    setBusy('__purge__');
    try {
      const res = await fetch('/api/trash/purge-all', { method: 'DELETE' });
      if (!res.ok) throw new Error('purge failed');
      onPurged();
      onClose();
    } catch {}
    setBusy(null);
    setPurgeConfirm(false);
  }

  return (
    <Sheet onClose={onClose} className="sheet-card--trash">
          <div className="sheet-head sheet-head--trash">
            <div>
              <div className="sheet-title">{"Trash"}</div>
              {!loading && (
                <div className="p p--faint p--sm sheet-sub">
                  {items.length === 0
                    ? ("Nothing here")
                    : (`${items.length} item${items.length > 1 ? 's' : ''} · removed for good after 30 days`)}
                </div>
              )}
            </div>
            <button type="button" className="icon-btn icon-btn--sm" aria-label="Close" onClick={onClose}>
              <IconClose size={16} />
            </button>
          </div>

          {loading && <LoadingPrimitive />}

          {!loading && items.length === 0 && (
            <div className="trash-sheet-empty">{"Nothing in the trash"}</div>
          )}

          {!loading && items.length > 0 && (
            <div className="trash-sheet-list">
              {items.map(item => (
                <div key={item.id} className="trash-item">
                  <div className="trash-item__info">
                    <div className="trash-item__name">{displayName(item)}</div>
                    <div className="trash-item__meta">{metaLine(item)}</div>
                  </div>
                  <button
                    className="trash-item__restore"
                    onClick={() => restore(item)}
                    disabled={busy === item.id}
                  >
                    {busy === item.id ? 'Restoring…' : 'Restore'}
                  </button>
                </div>
              ))}
            </div>
          )}

          {!loading && items.length > 0 && (
            <div className="trash-sheet-footer">
              {purgeConfirm ? (
                <div className="trash-purge-confirm">
                  <span className="trash-purge-confirm__text">
                    {"This cannot be undone."}
                  </span>
                  <button
                    className="trash-purge-confirm__yes"
                    onClick={purge}
                    disabled={busy === '__purge__'}
                  >
                    {busy === '__purge__' ? 'Emptying…' : 'Empty trash'}
                  </button>
                  <button className="trash-purge-confirm__no" onClick={() => setPurgeConfirm(false)}>
                    {'Cancel'}
                  </button>
                </div>
              ) : (
                <button className="trash-sheet-purge" onClick={() => setPurgeConfirm(true)}>
                  {'Empty trash'}
                </button>
              )}
            </div>
          )}
    </Sheet>
  );
}
