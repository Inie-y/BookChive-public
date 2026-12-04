import { IconMore } from "../icons"
import React from "react"
import { ConfirmSheet } from "./ConfirmSheet"
import { annotationDeleteNotice } from "../data/annotationScope"
import { AuthorAvatar } from "./AuthorAvatar"
import { FeedCard } from "./LibraryCards"
import { contentCategoryOf } from "./LibraryCommon"
import { Popover } from "./Popover"
import { dedupeSeriesForList } from "./seriesDedupe"
import { authorKeyOf, authorHandleLabel, isIdentifiedAuthor } from "../authorIdentity"

const CONTENT_TABS = ["thread", "text", "image"] as const
type ContentTab = (typeof CONTENT_TABS)[number]

const CONTENT_TAB_LABELS: Record<ContentTab, { label: string }> = {
  thread: { label: "Threads" },
  text: { label: "Posts" },
  image: { label: "Images" },
}

export function AuthorScreen({ author, authorKey, books, openBook, toggleStarred, onDelete, setRating, setComments, annotationsOf }: any) {
  // Identity, not the name string: several unrelated authors can share a name
  // (bug 2026-10-12). `authorKey` is what the clicked card/header resolved to;
  // the name filter below is only the fallback for a caller that passes none.
  const authorBooks = React.useMemo(
    () => books.filter((b: any) => (authorKey ? authorKeyOf(b) === authorKey : b.author === author)),
    [books, author, authorKey]
  );

  const grouped = React.useMemo(() => {
    const g: Record<ContentTab, any[]> = { thread: [], text: [], image: [] };
    for (const b of authorBooks) g[contentCategoryOf(b)].push(b);
    return g;
  }, [authorBooks]);

  const populatedTabs = CONTENT_TABS.filter(t => grouped[t].length > 0);
  const showTabs = populatedTabs.length > 1;
  const [activeTab, setActiveTab] = React.useState<"all" | ContentTab>("all");

  React.useEffect(() => {
    if (activeTab !== "all" && grouped[activeTab].length === 0) setActiveTab("all");
  }, [grouped, activeTab]);

  // The files of the active tab. Normally the list shows ONE row per series (its "+N more" badge opens the episodes)
  // followed in the same list by the standalone works; in select mode every file is listed so a delete / selection
  // acts on exactly the rows you tick (user ask 2026-10-15: a 100-chapter series used to fill the page).
  const displayed = activeTab === "all" ? authorBooks : grouped[activeTab];
  const [selectMode, setSelectMode] = React.useState(false);
  const [selected, setSelected] = React.useState(new Set());
  const [bulkDeleteOpen, setBulkDeleteOpen] = React.useState(false);
  const listed = React.useMemo(() => (selectMode ? displayed : dedupeSeriesForList(displayed)), [selectMode, displayed]);
  const worksIn = (list: any[]) => dedupeSeriesForList(list).length;

  React.useEffect(() => {
    setSelected(prev => {
      const visible = new Set(displayed.map((b: any) => b.id));
      const next = new Set([...prev].filter(id => visible.has(id)));
      const unchanged = next.size === prev.size && [...next].every(id => prev.has(id));
      return unchanged ? prev : next;
    });
    setBulkDeleteOpen(false);
  }, [activeTab, displayed.length]);

  function toggleSelected(id: any) {
    setSelected(prev => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function exitSelect() {
    setSelectMode(false);
    setSelected(new Set());
    setBulkDeleteOpen(false);
  }

  function selectAllVisible() {
    if (selected.size === displayed.length) setSelected(new Set());
    else setSelected(new Set(displayed.map((b: any) => b.id)));
  }

  function confirmDeleteSelected() {
    if (!selected.size) return;
    setBulkDeleteOpen(true);
  }

  function runAuthorBulkDelete() {
    onDelete?.([...selected]);
    exitSelect();
  }

  function openOrSelect(book: any) {
    if (selectMode) {
      toggleSelected(book.id);
      return;
    }
    openBook(book, true);
  }

  const avatar = authorBooks.find((b: any) => b.authorAvatar)?.authorAvatar || null;
  const displayAuthor = authorBooks.find((b: any) => b.displayName)?.displayName || author;
  // Tells same-named authors apart: their @handle, or a note when the books
  // carry no profile link at all.
  const first = authorBooks[0];
  const identityLine = first
    ? (authorHandleLabel(first) || (isIdentifiedAuthor(first) ? "" : "No profile link"))
    : "";

  return (
    <div className="screen author-screen">
      {/* No PageBar/back-row here -- the persistent AppHeader breadcrumb
          (app.tsx, always rendered above this screen) already shows
          "Library > {author}" with its own back-navigation; a second
          "< {author}" row underneath it was pure duplication (2026-09-04,
          user report). */}
      <div className="author-hero">
        <AuthorAvatar src={avatar || ""} name={displayAuthor} size={56} />
        <div className="author-hero-info">
          <div className="author-hero-name">{displayAuthor}</div>
          {identityLine
            ? <div className="p p--faint p--sm author-hero-handle">{identityLine}</div>
            : displayAuthor !== author && <div className="p p--faint p--sm author-hero-handle">@{author}</div>}
          <div className="author-hero-count">
            {`${worksIn(authorBooks)} work${worksIn(authorBooks) !== 1 ? "s" : ""}`}
          </div>
        </div>
      </div>

      <div className="col-scroll">
        <div className="col col--narrow">
          {/* "Select" (select mode) moved here from the old PageBar row, behind
              a "..." overflow toggle. <Popover variant="menu"> owns the
              anchor + light-dismiss (the old .dropdown-wrap had none). */}
          <div className="author-works-head-row">
            <div className="h2">{"Works"}</div>
            <Popover
              label={"More"}
              align="end"
              variant="menu"
              renderTrigger={p => (
                <button {...p} className="icon-btn icon-btn--sm" aria-label={"More"}>
                  <IconMore size={16} />
                </button>
              )}
            >
              {close => (
                <button className="dropdown__item" role="menuitem"
                  onClick={() => { selectMode ? exitSelect() : setSelectMode(true); close(); }}>
                  <span>{selectMode ? ("Cancel select") : ("Select")}</span>
                </button>
              )}
            </Popover>
          </div>

          {showTabs && (
            <div className="author-tabs">
              <button
                className={`author-tab ${activeTab === "all" ? "is-on" : ""}`}
                onClick={() => setActiveTab("all")}
              >
                {"All"}
                <span className="author-tab-count">{worksIn(authorBooks)}</span>
              </button>
              {populatedTabs.map(t => (
                <button
                  key={t}
                  className={`author-tab ${activeTab === t ? "is-on" : ""}`}
                  onClick={() => setActiveTab(t)}
                >
                  {CONTENT_TAB_LABELS[t].label}
                  <span className="author-tab-count">{worksIn(grouped[t])}</span>
                </button>
              ))}
            </div>
          )}

          {selectMode && (
            <div className="select-bar author-select-bar">
              <span className="select-bar__count">
                {`${selected.size} selected`}
              </span>
              <button className="btn btn--sm" onClick={selectAllVisible}>
                {selected.size === displayed.length ? ("Clear") : ("Select all")}
              </button>
              <button className="btn btn--sm btn--danger" disabled={!selected.size} onClick={confirmDeleteSelected}>
                {"Delete"}
              </button>
            </div>
          )}

          <div className="feed-list">
            {listed.map((b: any) => (
              <FeedCard
                key={b.id}
                book={b}
                selected={selected.has(b.id)}
                selectMode={selectMode}
                onOpen={openOrSelect}
                onOpenBook={(id: string) => openBook({ id }, false)}
                onFix={(book: any) => openBook(book, false)}
                onDeleteBook={(book: any) => onDelete?.([book.id])}
                onSelect={toggleSelected}
                toggleStarred={toggleStarred}
                setRating={setRating}
                setComments={setComments}
              />
            ))}
          </div>
        </div>
      </div>

      <ConfirmSheet
        open={bulkDeleteOpen}
        title={"Delete selected"}
        message={`Move ${selected.size} selected item${selected.size === 1 ? "" : "s"} to trash?`}
        detail={`${annotationDeleteNotice(bulkDeleteOpen ? (annotationsOf?.([...selected]) ?? 0) : 0)} Only selected items in this author view will be processed. Server errors will be shown if a delete fails.`.trim()}
        confirmLabel={"Delete"}
        cancelLabel={"Cancel"}
        onCancel={() => setBulkDeleteOpen(false)}
        onConfirm={runAuthorBulkDelete}
      />
    </div>
  );
}
