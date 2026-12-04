/**
 * Shared list of design/ CSS files that make up the built stylesheet.
 * Single source of truth for scripts/build-css.mjs and
 * scripts/check_css_duplicates.mjs — do not duplicate this list elsewhere.
 *
 * Layer order matters for build-css.mjs (cascade). check_css_duplicates.mjs
 * doesn't care about order, just needs the same file set.
 */
export const layers = [
  "design/css/0-tokens.css",     // Design tokens: :root (light) + [data-theme="dark"] overrides. MUST stay first.
  "design/css/0-reset.css",      // Browser reset, fonts, base element styles (tokens moved to 0-tokens.css 2026-09-06)
  "design/css/1-primitives.css", // Shared atoms: page-bar, btn, icon-btn, col-scroll, headings (.h1-.h4), pills
  "design/components/LoadingPrimitive.css", // In-content loading indicator (every screen)
  "design/components/Pager.css", // Numbered page switcher (Series + Library lists)
  "design/components/PullToRefresh.css", // Installed app: pull down at the top of a list to reload
  "design/components/ActionBtn.css", // Flat text button (reader panels, sheets, banners)
  "design/css/1-layout.css",     // App shell, nav sidebar, phone frame
  "design/screens/library/library.css",  // Library screen only
  "design/screens/reader/reader.css",   // Reader screen only
  "design/screens/reader/shared/SelPanel.css", // Reader selection / highlight / image floating panel
  "design/screens/reader/thread/ThreadSeriesRail.css", // Thread reader: the series beside the thread (desktop)
  "design/css/4-overlays.css",   // Sheets, toasts, audio bar, audio player
  "design/css/5-screens.css",    // Shared screen utilities: screen shells, chip-row, empty-state, util-card
  "design/css/adult-images.css", // Images of adult works: blur / hide / show (design/adultImages.ts)
  "design/screens/panels/panels.css",   // Search, Add, BookDetail, Settings, Login
  "design/screens/panels/QueuedOpsSection.css", // Settings > Queued operations list
  "design/screens/panels/SystemStatusSection.css", // Settings > Status (app running, last sync)
  "design/screens/author/author.css",   // Author screen only (moved out of panels.css/library.css 2026-09-13)
  "design/components/BookEditPage.css", // Unified book-edit page (not yet wired into any screen)
  "design/components/CommentList.css", // Series comment list (detail, notes, card menu, edit page)
  "design/screens/notes/notes.css",     // Notes screen
  "design/screens/series/series.css",   // Series admin screen
  "design/screens/admin/admin.css",             // Admin shell: topbar, tab nav, shared design-system primitives
  "design/screens/admin/tabs/CrawlTab.css",
  "design/screens/admin/tabs/OrganizeTab.css",
  "design/screens/admin/tabs/SeriesTab.css",
  "design/screens/admin/tabs/DuplicatesTab.css",
  "design/screens/admin/components/BadTitleDiagnostic.css",
  "design/screens/admin/components/BookPanel.css",
  "design/screens/admin/components/IgnoredList.css",
  "design/screens/admin/components/NoAuthorBulk.css",
  "design/screens/admin/components/MergePanel.css",
  "design/screens/admin/components/SeriesPanel.css",
  "design/screens/admin/components/SharedUI.css",
  "design/screens/admin/components/StagedImport.css",
  "design/components/BottomNav.css", // Android app: the bottom tab bar and what moves up above it
  "design/components/BookHero.css", // the big-picture head of a book's own page (Notes, work detail)
  "design/components/ScrollTabs.css", // Android app: the big sideways-scrolling tab words of the header
  "design/css/6-platforms.css",   // Final platform overrides: mobile, desktop, installed app
  "design/css/7-touch.css",       // Phone / app look: sheets, switches, finger-sized targets. MUST stay last.
];

// A `SHARED_LAYER_FILES` set used to live here, for a shared-layer-file vs.
// screen-file heuristic that would have auto-classified a duplicate class
// as "probably safe" whenever one occurrence was in a shared layer file.
// Removed 2026-09-02 (devlogs/TODO.md [Bug/gap] "half-wired feature" --
// investigation found it was never actually half-wired, it was FULLY
// removed on purpose): check_css_duplicates.mjs's own docstring already
// explains why -- an early version of that script used exactly this
// heuristic and it would have misclassified the real .op-item leftover-
// duplicate bug (2026-08-19) as benign, since a grouped selector can be
// either a legitimate shared trait OR an accidental leftover from a split
// that was never cleaned up, and only reading the actual properties tells
// them apart. Re-wiring this set back in would resurrect that exact
// false-negative bug class, not finish an unfinished feature.
