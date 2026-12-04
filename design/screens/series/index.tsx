import { IconClose, IconSearch } from "../../icons"
﻿import React from "react"
import { PageBar } from "../../components/PageBar"
import { useBroadcastRefresh } from "../../hooks/useBroadcastRefresh"
import { CreateSeriesModal } from "./modals"
import { SeriesDetail } from "./SeriesDetail"
import { Pager } from "../../components/Pager"
import { LoadingPrimitive } from "../../components/LoadingPrimitive"
import { seriesFetch } from "./seriesApi"
import { isPcOffline } from "../../data/pcOffline"

// Series admin screens — list, detail, reorder. The create / edit /
// add-book / merge / confirm-delete modals live in ./modals.

// ── SeriesScreen ──────────────────────────────────────────────────────────────

// True on a wide screen. Embedded in the Admin Series tab the registry then becomes list (left) + detail (right);
// below the breakpoint, or where matchMedia does not exist, a series opens over the list as before.
const WIDE_QUERY = "(min-width: 900px)";
function useWideScreen(enabled: boolean): boolean {
  const read = () => enabled && typeof window !== "undefined" && typeof window.matchMedia === "function"
    && window.matchMedia(WIDE_QUERY).matches;
  const [wide, setWide] = React.useState<boolean>(read);
  React.useEffect(() => {
    if (!enabled || typeof window === "undefined" || typeof window.matchMedia !== "function") { setWide(false); return; }
    const mq = window.matchMedia(WIDE_QUERY);
    const onChange = () => setWide(mq.matches);
    onChange();
    mq.addEventListener?.("change", onChange);
    return () => mq.removeEventListener?.("change", onChange);
  }, [enabled]);
  return wide;
}

// Imperative handle so an embedding parent can trigger "New series" from its
// OWN header row instead of stacking a second thin `.series-embed-head` bar
// below its own (devlogs/TODO.md, "Follow-up to the 2026-09-06 Merge-tab
// redesign" sub-item 2) -- pass `hideEmbedHead` + a ref to suppress this
// screen's own header and drive it externally; SeriesTab is the only caller
// that does so today.
const SeriesScreen = React.forwardRef(function SeriesScreen(
  { onBack = null as (() => void) | null, setToast, embedded = false, hideEmbedHead = false }: any,
  ref: React.Ref<{ openCreate: () => void }>,
) {
  const [view, setView]             = React.useState('list');
  const [seriesList, setSeriesList] = React.useState<any[]>([]);
  const [current, setCurrent]       = React.useState<any>(null);
  const [loading, setLoading]       = React.useState(false);
  const [loadError, setLoadError]   = React.useState('');
  const [showCreate, setShowCreate] = React.useState(false);
  // Page of the list. It lives here (not in the list markup), so opening a series and coming back lands on
  // the same page; `pageDir` drives the slide direction of the page transition ('' = no animation).
  const [page, setPage] = React.useState(1);
  const [pageDir, setPageDir] = React.useState<'' | 'next' | 'prev'>('');
  const listTopRef = React.useRef<HTMLDivElement>(null);
  const [query, setQuery] = React.useState('');
  const split = useWideScreen(embedded);
  const [detailLoading, setDetailLoading] = React.useState(false);
  const seriesPreviewLimit = embedded ? 10 : 16;

  React.useImperativeHandle(ref, () => ({ openCreate: () => setShowCreate(true) }), []);

  // Client-side filter: /api/series/list already ships the whole array, and
  // the registry can hold 50+ entries -- scrolling the preview list to find
  // one is the friction this removes. Matches title / author / platform,
  // and the raw id (so pasting a UUID still finds its series even though
  // the UUID is not shown on the card).
  const q = query.trim().toLowerCase();
  const filteredSeries = q
    ? seriesList.filter(s =>
        [s.display_title, s.title, s.display_author, s.author, s.platform, s.id]
          .filter(Boolean).join(' ').toLowerCase().includes(q))
    : seriesList;
  // Pages instead of "Show all": the matches (or the whole registry) are split into pages of seriesPreviewLimit.
  const totalPages = Math.max(1, Math.ceil(filteredSeries.length / seriesPreviewLimit));
  const currentPage = Math.min(page, totalPages);
  const visibleSeries = filteredSeries.slice((currentPage - 1) * seriesPreviewLimit, currentPage * seriesPreviewLimit);
  const showSearch = seriesList.length > seriesPreviewLimit;

  // The list shrank (delete / filter): step back instead of showing an empty page.
  React.useEffect(() => { if (page > totalPages) setPage(totalPages); }, [page, totalPages]);

  function goToPage(next: number) {
    const target = Math.min(Math.max(next, 1), totalPages);
    if (target === currentPage) return;
    setPageDir(target > currentPage ? 'next' : 'prev');
    setPage(target);
    listTopRef.current?.scrollIntoView?.({ block: 'start', behavior: 'smooth' });
  }

  function changeQuery(value: string) {
    setQuery(value);
    setPage(1);
    setPageDir('');
  }

  async function loadList() {
    setLoading(true);
    setLoadError('');
    try {
      const data = await seriesFetch('/api/series/list');
      setSeriesList(Array.isArray(data) ? data : []);
    } catch (e) {
      // A list that could not be read must not look like an empty registry ("No series yet" reads like data loss).
      setLoadError(isPcOffline(e) ? e.message : 'Failed to load series: ' + e.message);
    } finally {
      setLoading(false);
    }
  }

  React.useEffect(() => { loadList(); }, []);

  useBroadcastRefresh(loadList);

  async function openDetail(id: string) {
    setPageDir('');
    // Split view: the list stays on screen, so only the detail pane waits (and keeps showing the current series
    // while a refresh is in flight instead of flashing).
    if (split) setDetailLoading(true); else setLoading(true);
    try {
      const data = await seriesFetch('/api/series/detail?id=' + encodeURIComponent(id));
      setCurrent(data);
      setView('detail');
    } catch (e) {
      setToast?.('Load failed: ' + e.message);
    } finally {
      if (split) setDetailLoading(false); else setLoading(false);
    }
  }

  function backToList() {
    setView('list');
    setCurrent(null);
    loadList();
  }

  if (view === 'detail' && current && !split) {
    return (
      <SeriesDetail
        series={current}
        allSeries={seriesList}
        onBack={backToList}
        onRefresh={() => openDetail(current.id)}
        setToast={setToast}
        embedded={embedded}
      />
    );
  }

  const listColumn = (
    <div className="col-scroll">
      <div className="col col--narrow">
          {loading && <LoadingPrimitive />}

          {!loading && loadError && (
            <div className="series-empty" role="alert">
              <p>{loadError}</p>
              <button className="adm-btn adm-btn--ghost" onClick={() => loadList()}>Try again</button>
            </div>
          )}

          {!loading && !loadError && seriesList.length === 0 && (
            <div className="series-empty">
              <p>No series yet</p>
              <button className="adm-btn adm-btn--ghost" onClick={() => setShowCreate(true)}>
                Create your first series
              </button>
            </div>
          )}

          {showSearch && (
            <div className="series-search-wrap series-list-search">
              <IconSearch size={15} />
              <input
                className="field-input"
                placeholder="Search series"
                value={query}
                onChange={e => changeQuery(e.target.value)}
              />
              {query && (
                <button type="button" onClick={() => changeQuery('')} aria-label="Clear">
                  <IconClose size={14} />
                </button>
              )}
            </div>
          )}

          {q && filteredSeries.length === 0 && (
            <div className="p p--faint series-status">No series match “{query.trim()}”</div>
          )}

          <div ref={listTopRef} />
          {/* key = page: the list remounts on a page change, which restarts the CSS enter animation */}
          <div className="series-list page-slide" key={currentPage} data-dir={pageDir}>
            {visibleSeries.map(s => {
              const id = String(s.id || "");
              const title = s.display_title || s.title || id || "Untitled";
              const author = s.display_author || s.author || "";
              return (
                <div key={s.id} className={`series-card-wrap${split && current?.id === s.id ? " is-active" : ""}`}>
                  <button className="series-card" onClick={() => openDetail(s.id)}>
                    <div className="series-card__body">
                      <span className="series-card__title">{title}</span>
                      <span className="series-card__meta muted">
                        {author && <span className="series-card__author">{author}</span>}
                      </span>
                    </div>
                  </button>
                </div>
              );
            })}
          </div>
          <Pager page={currentPage} totalPages={totalPages} onPage={goToPage} label="Series pages" />
      </div>
    </div>
  );

  const detailPane = !split ? null : (
    <div className="series-split__detail">
      {current ? (
        <SeriesDetail
          key={current.id}
          series={current}
          allSeries={seriesList}
          onBack={backToList}
          onRefresh={() => openDetail(current.id)}
          setToast={setToast}
          embedded
          split
        />
      ) : detailLoading ? (
        <LoadingPrimitive />
      ) : (
        <p className="p p--faint series-split__empty">Select a series to see and edit its entries</p>
      )}
    </div>
  );

  return (
    <div className={`screen series-screen${embedded ? " series-screen--embedded" : ""}`}>
      {embedded ? (
        hideEmbedHead ? null : (
          <div className="series-embed-head">
            <button className="adm-btn adm-btn--ghost adm-btn--sm" onClick={() => setShowCreate(true)}>
              New series
            </button>
          </div>
        )
      ) : (
        <PageBar
          title="Series"
          onBack={onBack}
          actions={<button className="icon-btn" onClick={() => setShowCreate(true)} title="New series">New</button>}
        />
      )}

      {split ? (
        <div className="series-split">
          <div className="series-split__list">{listColumn}</div>
          {detailPane}
        </div>
      ) : listColumn}

      {showCreate && (
        <CreateSeriesModal
          onClose={() => setShowCreate(false)}
          onCreated={(sid: string) => {
            // Jump straight into the new series' detail. A just-created
            // series with 0-1 books is below the "counts as a series"
            // threshold and won't show in the list yet (see
            // api/series.py::series_list) -- opening detail keeps it
            // reachable so you can add the 2nd book.
            setShowCreate(false);
            setToast?.('Series created');
            if (sid) openDetail(sid); else loadList();
          }}
          setToast={setToast}
        />
      )}
    </div>
  );
});

export { SeriesScreen }
export { seriesDetailMetaLabel, seriesShortId } from "./seriesApi"


