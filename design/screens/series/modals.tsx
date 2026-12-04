import React from "react"
import { Modal, ModalBody, ModalFoot } from "../../components/Modal"
import { postJson } from "../panels"
import { apiGroupSeries } from "../../data/seriesGroupClient"
import { BookPicker } from "./BookPicker"

// Series admin modals — create / edit / add-book / merge / confirm-delete.
// All five sit on the shared <Modal> primitive (design/components/Modal.tsx)
// since 2026-09-09; the hand-rolled .series-modal* shell is gone.

// Shared footer: quiet 취소 + one filled submit. No danger colour variant —
// monochrome, .btn--strong is the single emphasised action per dialog.
export function SeriesModalFoot({ onClose, busy = false, submitLabel, busyLabel, disabled = false }: any) {
  return (
    <ModalFoot>
      <button type="button" className="btn" onClick={onClose}>Cancel</button>
      <button type="submit" className="btn btn--strong" disabled={busy || disabled}>
        {busy ? busyLabel : submitLabel}
      </button>
    </ModalFoot>
  );
}

// ── CreateSeriesModal ─────────────────────────────────────────────────────────

export function CreateSeriesModal({ onClose, onCreated, setToast }: any) {
  const [title, setTitle]   = React.useState('');
  const [author, setAuthor] = React.useState('');
  const [busy, setBusy]     = React.useState(false);

  const [selected, setSelected]       = React.useState<Set<string>>(new Set());
  const titleRef = React.useRef<HTMLInputElement>(null);

  React.useEffect(() => { titleRef.current?.focus(); }, []);

  function toggleBook(id: string) {
    setSelected(prev => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  }

  async function submit(e: any) {
    e.preventDefault();
    if (!title.trim()) { setToast?.('Enter a title'); return; }
    setBusy(true);
    try {
      if (selected.size > 0) {
        // ONE request. create + add as two requests could half-apply: from the phone both are queued (202), the
        // client-side "delete the empty series if the add fails" never runs, and a refused add (409) left an empty
        // series behind (2026-11-14). The server picks the id; files that sit in another series are MOVED here.
        const { queued, result } = await apiGroupSeries({ fileIds: Array.from(selected), title: title.trim(), author: author.trim() });
        if (queued) onClose();                 // the PC applies it later: there is no series to open yet
        else onCreated(result.series_id);
      } else {
        const sid = `custom:${Date.now()}`;
        await postJson('/api/series/create', {
          id: sid, title: title.trim(), author: author.trim(), platform: 'custom',
        });
        onCreated(sid);
      }
    } catch (e: any) {
      setToast?.('Create failed: ' + e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal onClose={onClose} title="New series" size="tall" onSubmit={submit}>
      <ModalBody>
        <label className="field">
          <span className="field__label">Title <span className="req">*</span></span>
          <input
            ref={titleRef}
            className="field-input"
            type="text"
            placeholder="Title"
            value={title}
            onChange={e => setTitle(e.target.value)}
            required
          />
        </label>

        <label className="field">
          <span className="field__label">Author</span>
          <input
            className="field-input"
            type="text"
            placeholder="Author"
            value={author}
            onChange={e => setAuthor(e.target.value)}
          />
        </label>

        <div className="field series-pick-field">
          <span className="field__label">Select entries{selected.size > 0 && <span className="series-pick-badge">{selected.size} selected</span>}</span>
          <BookPicker selected={selected} onToggle={toggleBook} pageSize={60} />
        </div>
      </ModalBody>

      <SeriesModalFoot onClose={onClose} busy={busy} busyLabel="Creating…" submitLabel="Create" />
    </Modal>
  );
}

// ── AddBookModal ──────────────────────────────────────────────────────────────

export function AddBookModal({ seriesId, existingIds, onClose, onAdded, setToast }: any) {
  const [busy, setBusy]   = React.useState(false);
  const [selected, setSelected] = React.useState<Set<string>>(new Set());
  // The picked library rows, kept so a write that is only queued (PC off) can still show them in the series.
  const pickedRows = React.useRef(new Map<string, any>());

  function toggleBook(id: string, book?: any) {
    setSelected(prev => {
      const next = new Set(prev);
      if (next.has(id)) { next.delete(id); pickedRows.current.delete(id); }
      else { next.add(id); if (book) pickedRows.current.set(id, book); }
      return next;
    });
  }

  // Several entries in one request (the picks survive a changed search, so results from different queries can be
  // collected before adding). `onAdded({ queued, books })`: queued = the PC has not applied it yet.
  async function addSelected(e: any) {
    e.preventDefault();
    const ids = Array.from(selected).filter(id => !existingIds.includes(id));
    if (ids.length === 0) return;
    setBusy(true);
    try {
      const reply = await postJson('/api/series/books/add', { series_id: seriesId, file_ids: ids });
      onAdded({ queued: !!reply?.queued, books: ids.map(id => pickedRows.current.get(id)).filter(Boolean) });
    } catch (err: any) {
      setToast?.('Add failed: ' + err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal onClose={onClose} title="Add entry" size="tall" onSubmit={addSelected}>
      <ModalBody>
        <BookPicker selected={selected} onToggle={toggleBook} pageSize={50} memberIds={existingIds} autoFocus />
      </ModalBody>
      <SeriesModalFoot
        onClose={onClose} busy={busy} busyLabel="Adding…"
        submitLabel={selected.size > 0 ? `Add ${selected.size}` : 'Add'} disabled={selected.size === 0}
      />
    </Modal>
  );
}

// ── MergeSeriesModal ──────────────────────────────────────────────────────────

export function MergeSeriesModal({ series, allSeries, onClose, onMerged, setToast }: any) {
  const [targetId, setTargetId] = React.useState('');
  const [busy, setBusy]         = React.useState(false);

  const candidates = (allSeries || []).filter((s: any) => s.id !== series.id);

  async function doMerge(e: any) {
    e.preventDefault();
    if (!targetId) { setToast?.('Choose a merge target'); return; }
    setBusy(true);
    try {
      await postJson('/api/series/merge', { from_id: series.id, into_id: targetId });
      onMerged();
    } catch (e) {
      setToast?.('Merge failed: ' + e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal onClose={onClose} title="Merge series" size="md" onSubmit={doMerge}>
      <ModalBody>
        <p className="p p--soft">
          Moves every entry of <strong>"{series.title}"</strong> into the selected series.<br />
          This series is deleted after the merge.
        </p>
        <label className="field">
          <span className="field__label">Merge into series</span>
          <select
            className="field-select"
            value={targetId}
            onChange={e => setTargetId(e.target.value)}
            required
          >
            <option value="">Choose…</option>
            {candidates.map((s: any) => (
              <option key={s.id} value={s.id}>{s.title || s.id} ({s.count})</option>
            ))}
          </select>
        </label>
      </ModalBody>
      <SeriesModalFoot onClose={onClose} busy={busy} busyLabel="Merging…" submitLabel="Merge" disabled={!targetId} />
    </Modal>
  );
}

// ── ConfirmModal ──────────────────────────────────────────────────────────────

export function ConfirmModal({ message, onConfirm, onCancel }: any) {
  return (
    <Modal onClose={onCancel} label="Confirm" size="sm">
      <ModalBody>
        <p className="p series-confirm-msg">{message}</p>
      </ModalBody>
      <ModalFoot>
        <button type="button" className="btn" onClick={onCancel}>Cancel</button>
        <button type="button" className="btn btn--strong" onClick={onConfirm}>Delete</button>
      </ModalFoot>
    </Modal>
  );
}
