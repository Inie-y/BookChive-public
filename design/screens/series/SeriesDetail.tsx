import React from "react"
import { IconBack } from "../../icons";
import { PageBar } from "../../components/PageBar"
import { postJson } from "../panels"
import { AddBookModal, MergeSeriesModal, ConfirmModal } from "./modals"
import { InlineText } from "./InlineText"
import { SeriesImages } from "./SeriesImages"
import { SeriesMemberList } from "./SeriesMemberList"
import { ORDER_MODES, SeriesSortMenu, type OrderMode } from "./SeriesSortMenu"
import { appendNewRows, applyOrder, moveToPosition, pickerBookToSeriesRow } from "./seriesEdits"
import { seriesDetailMetaLabel, seriesFetch } from "./seriesApi"

// ── SeriesDetail ──────────────────────────────────────────────────────────────

type UndoAction = { label: string; run: () => Promise<void> };

export function SeriesDetail({ series: initialSeries, allSeries, onBack, setToast, embedded = false, split = false }: any) {
  const [series, setSeries]       = React.useState(initialSeries);
  // True while saves are queued or running. It only holds back actions that must not run on a moving target (Merge,
  // Delete series); editing, reordering and removing stay usable -- the screen already shows the new state.
  const [syncing, setSyncing]     = React.useState(false);
  const [showAdd, setShowAdd]     = React.useState(false);
  const [showMerge, setShowMerge] = React.useState(false);
  const [confirmDel, setConfirmDel] = React.useState(false);
  const [selected, setSelected]   = React.useState<Set<string>>(new Set());
  const [undo, setUndo]           = React.useState<UndoAction | null>(null);

  // An undo offer disappears by itself: a late click on a stale one would surprise more than it helps.
  React.useEffect(() => {
    if (!undo) return;
    const timer = setTimeout(() => setUndo(null), 20000);
    return () => clearTimeout(timer);
  }, [undo]);

  const books = series.books || [];
  const order: string[] = books.map((b: any) => b.file_id);

  async function refresh() {
    try {
      const data = await seriesFetch('/api/series/detail?id=' + encodeURIComponent(series.id));
      setSeries(data);
      const live = new Set<string>((data.books || []).map((b: any) => b.file_id));
      setSelected(prev => new Set([...prev].filter(id => live.has(id))));
    } catch (e) {
      setToast?.('Refresh failed: ' + e.message);
    }
  }

  // True once any write of the current round was only QUEUED (the PC is off): the server still has the old state, so the
  // re-read at the end of the round would bring the old list back over what the screen already shows.
  const sawQueued = React.useRef(false);
  const failedRound = React.useRef(false);
  async function write(url: string, body: any) {
    const reply = await postJson(url, body);
    if (reply?.queued) sawQueued.current = true;
    return reply;
  }

  const saveOrder = (ids: string[]) =>
    write('/api/series/books/reorder', { series_id: series.id, ordered_file_ids: ids });

  // Every write goes through ONE queue: a click updates the screen at once, the requests reach the server one after
  // another (two registry writes at the same time would race), and the list is re-read from the server only once the
  // queue is empty AND something needs the server's answer (a remove, a sort, an undo) or a save failed.
  const queue = React.useRef<Promise<void>>(Promise.resolve());
  const queued = React.useRef(0);
  const needsReload = React.useRef(false);
  function enqueue(label: string, work: () => Promise<void>, opts: { reload?: boolean } = {}) {
    queued.current += 1;
    setSyncing(true);
    queue.current = queue.current.then(work).catch((e: any) => {
      needsReload.current = true;                                     // show what the server really has
      failedRound.current = true;
      setToast?.(`${label} failed: ${e.message}`);
    }).then(async () => {
      if (opts.reload) needsReload.current = true;
      queued.current -= 1;
      if (queued.current > 0) return;
      setSyncing(false);
      const keepScreen = sawQueued.current && !failedRound.current;
      sawQueued.current = false;
      failedRound.current = false;
      if (!needsReload.current) return;
      needsReload.current = false;
      if (keepScreen) return;
      await refresh();
    });
  }

  function toggle(fileId: string) {
    setSelected(prev => {
      const next = new Set(prev);
      if (next.has(fileId)) next.delete(fileId); else next.add(fileId);
      return next;
    });
  }

  function toggleAll() {
    setSelected(prev => (prev.size === order.length ? new Set() : new Set(order)));
  }

  function moveBook(fileId: string, position: number) {
    const next = moveToPosition(order, fileId, position);
    if (next.join('\n') === order.join('\n')) return;
    const byId = new Map<string, any>(books.map((b: any) => [b.file_id, b]));
    setSeries((s: any) => ({ ...s, manual_order: true, books: next.map(id => byId.get(id)) }));
    enqueue('Reorder', async () => { await saveOrder(next); });
  }

  function removeSelected() {
    const ids = order.filter(id => selected.has(id));
    if (!ids.length) return;
    const gone = books
      .filter((b: any) => selected.has(b.file_id))
      .map((b: any) => ({ file_id: b.file_id, published_at: b.published_at || '', platform: b.platform || '' }));
    const previousOrder = order;
    const wasManual = !!series.manual_order;
    const goneIds = new Set(ids);
    setSeries((s: any) => ({ ...s, books: (s.books || []).filter((b: any) => !goneIds.has(b.file_id)) }));   // gone at once
    setSelected(new Set());
    enqueue('Remove', async () => {
      for (const id of ids) {
        await write('/api/series/books/remove', { series_id: series.id, file_id: id });
      }
      setUndo({
        label: `Removed ${ids.length}`,
        run: async () => {
          for (const g of gone) {
            await write('/api/series/books/add', { series_id: series.id, ...g });
          }
          if (wasManual) await saveOrder(previousOrder);
        },
      });
    }, { reload: true });
  }

  function sortBy(mode: OrderMode) {
    const previousOrder = order;
    const wasManual = !!series.manual_order;
    const previousMode: OrderMode = series.order_mode === "story" ? "story" : "upload";
    const label = ORDER_MODES.find(o => o.value === mode)?.label ?? mode;
    // Shown at once from the order lists the server sent with this series (the PC's own "Sort" gives the same result); when the
    // PC is on, the re-read below replaces it with the server's answer anyway.
    if (series.orders?.[mode]) {
      setSeries((s: any) => ({ ...s, manual_order: false, order_mode: mode, books: applyOrder(s.books || [], s.orders[mode]) }));
    }
    enqueue('Sort', async () => {
      await write('/api/series/books/reorder', { series_id: series.id, auto: true, mode });
      setToast?.(`Sorted by ${label.toLowerCase()}`);
      // Undo hands back what the series had: the hand-made order, or the previous automatic mode.
      setUndo({
        label: `Sorted by ${label.toLowerCase()}`,
        run: async () => {
          if (wasManual) await saveOrder(previousOrder);
          else await write('/api/series/books/reorder', { series_id: series.id, auto: true, mode: previousMode });
        },
      });
    }, { reload: true });                                              // the automatic order is computed by the server
  }

  function rename(field: 'title' | 'author', value: string) {
    // Shown at once; the save runs in the background and needs no re-read when it succeeds.
    setSeries((s: any) => ({
      ...s, [field]: value, [field === 'title' ? 'display_title' : 'display_author']: value,
    }));
    enqueue('Save', async () => {
      await write('/api/series/update', { id: series.id, [field]: value });
      setToast?.('Saved');
    });
  }

  function runUndo() {
    const action = undo;
    setUndo(null);
    if (action) enqueue('Undo', action.run, { reload: true });
  }

  async function deleteSeries() {
    setConfirmDel(false);
    try {
      await postJson('/api/series/delete', { id: series.id });
      setToast?.('Series deleted');
      onBack();
    } catch (e) {
      setToast?.(`Delete failed: ${e.message}`);
      await refresh();
    }
  }

  const seriesTitle = series.display_title || series.title || series.id;
  const seriesAuthor = series.display_author || series.author || "";
  const seriesMetaLabel = seriesDetailMetaLabel(series);

  const undoBar = undo ? (
    <div className="series-undo-bar" role="status">
      <span className="p p--sm">{undo.label}</span>
      <button type="button" className="adm-btn adm-btn--ghost adm-btn--sm" onClick={runUndo}>Undo</button>
      <button type="button" className="icon-btn icon-btn--sm" aria-label="Dismiss" onClick={() => setUndo(null)}>×</button>
    </div>
  ) : null;

  const actionBar = (
    <div className="series-action-bar">
      <button className="adm-btn adm-btn--ghost adm-btn--sm" onClick={() => setShowAdd(true)}>
        Add entry
      </button>
      <SeriesSortMenu
        current={series.manual_order ? null : (series.order_mode === "story" ? "story" : "upload")}
        disabled={books.length < 2}
        onPick={sortBy}
      />
      <button className="adm-btn adm-btn--ghost adm-btn--sm" onClick={() => setShowMerge(true)} disabled={syncing}>
        Merge
      </button>
      <button className="adm-btn adm-btn--danger adm-btn--sm" onClick={() => setConfirmDel(true)} disabled={syncing}>
        Delete series
      </button>
    </div>
  );

  return (
    <div className={`screen series-screen${embedded ? " series-screen--embedded" : ""}`}>
      {embedded ? (
        // split view: the list is right there, no Back button
        split ? null : (
          <div className="series-detail-embed-head">
            <button type="button" className="icon-btn icon-btn--sm" onClick={onBack} aria-label="Back to list">
              <IconBack size={18} />
            </button>
          </div>
        )
      ) : (
        <PageBar title="Series" onBack={onBack} />
      )}

      <div className="col-scroll">
        <div className="col col--narrow">
          <SeriesImages series={series} onChanged={refresh} setToast={setToast} />

          {/* series info: title and author are edited in place */}
          <div className="series-info-edit">
            <InlineText
              className="series-title-edit"
              value={seriesTitle}
              label="Series title"
              editLabel="Rename series"
              onCommit={v => rename('title', v)}
            />
            <div className="series-info-strip">
              {seriesMetaLabel && <span className="series-info-id">{seriesMetaLabel}</span>}
              <InlineText
                className="series-author-edit"
                value={seriesAuthor}
                label="Series author"
                editLabel="Edit author"
                placeholder="Add author"
                onCommit={v => rename('author', v)}
              />
              <span className="series-info-count muted tnum">{books.length}</span>
            </div>
          </div>

          {selected.size > 0 && (
            <div className="series-selection-bar">
              <span className="p p--sm">{selected.size} selected</span>
              <button type="button" className="adm-btn adm-btn--danger adm-btn--sm" onClick={removeSelected}>
                Remove selected ({selected.size})
              </button>
              <button type="button" className="adm-btn adm-btn--ghost adm-btn--sm" onClick={() => setSelected(new Set())}>
                Clear
              </button>
            </div>
          )}

          {/* embedded in the admin page (no scroll container of its own): inline above the list, never floating */}
          {embedded && undoBar}
          {embedded && actionBar}

          {books.length === 0 ? (
            <div className="series-empty">
              <p>This series has no entries</p>
            </div>
          ) : (
            <SeriesMemberList
              books={books}
              selected={selected}
              onToggle={toggle}
              onToggleAll={toggleAll}
              onMove={moveBook}
            />
          )}
        </div>
      </div>

      {!embedded && undoBar}

      {/* standalone page: the bar is full-width and sticky at the bottom of its own scroll container */}
      {!embedded && actionBar}

      {/* modals */}
      {showAdd && (
        <AddBookModal
          seriesId={series.id}
          existingIds={books.map((b: any) => b.file_id)}
          onClose={() => setShowAdd(false)}
          onAdded={async ({ queued: onlyQueued, books: added }: { queued?: boolean; books?: any[] } = {}) => {
            setShowAdd(false);
            if (onlyQueued) {
              // The PC has not applied it: a re-read would show the old list, so show the rows that were picked.
              setSeries((s: any) => ({ ...s, books: appendNewRows(s.books || [], (added || []).map(pickerBookToSeriesRow)) }));
              return;
            }
            await refresh();
            setToast?.('Added');
          }}
          setToast={setToast}
        />
      )}
      {showMerge && (
        <MergeSeriesModal
          series={series}
          allSeries={allSeries}
          onClose={() => setShowMerge(false)}
          onMerged={() => { setToast?.('Merged'); onBack(); }}
          setToast={setToast}
        />
      )}
      {confirmDel && (
        <ConfirmModal
          message={`Delete the "${seriesTitle}" series.\nThe entry files are not deleted.`}
          onConfirm={deleteSeries}
          onCancel={() => setConfirmDel(false)}
        />
      )}
    </div>
  );
}
