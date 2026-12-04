import React from "react";
import { BottomSheet } from "./BottomSheet";

// On a phone every popover is the same bottom sheet (titled with `label`): one menu shape in the app, no anchored box.
const onPhone = () => window.matchMedia?.("(max-width: 767px)").matches === true;

// Anchored, non-modal content panel that drops below its trigger (DESKTOP).
// No scrim, no focus trap -- the page behind stays interactive. Light-dismiss
// on outside mousedown / Esc. Replaces inline `{expanded && <div>}` disclosures
// (the ▼ pattern) that reflow the page. For the SAME content on a phone use
// <BottomSheet>; the two are swapped by `useIsDesktop()` at the call site.
//
//   <Popover
//     label="창가자리 편 목록"
//     align="end"
//     renderTrigger={(p) => <button className="badge" {...p}>외 12편</button>}
//   >
//     {(close) => <EpisodeList onNavigate={close} />}
//   </Popover>

type TriggerProps = {
  ref: React.Ref<any>;
  onClick: (e: React.MouseEvent) => void;
  "aria-haspopup": "dialog";
  "aria-expanded": boolean;
  "aria-controls": string;
};

interface PopoverProps {
  /** aria-label for the panel */
  label: string;
  /** panel content; the function form receives a `close` callback */
  children: React.ReactNode | ((close: () => void) => React.ReactNode);
  /** render the trigger, spreading the given props onto a focusable element */
  renderTrigger: (props: TriggerProps) => React.ReactNode;
  /** which edge of the trigger the panel aligns to (default "end" = right) */
  align?: "start" | "end";
  /** "panel" (default) = 264px arbitrary-content box; "menu" = narrow
   *  auto-width shell for a `.dropdown__item` list (replaces the old
   *  hand-rolled `.dropdown-wrap` + outside-click useEffect). */
  variant?: "panel" | "menu";
  className?: string;
  /** notified on every open<->close transition (light-dismiss / Esc / the
   *  `close` callback included). For a parent that must still know the menu
   *  is open even though <Popover> owns the state -- e.g. the reader
   *  suppresses keyboard page-turn while its "…" menu is open. */
  onOpenChange?: (open: boolean) => void;
  /** close when the page (or any scroller outside the panel) scrolls */
  closeOnScroll?: boolean;
}

export function Popover({ label, children, renderTrigger, align = "end", variant = "panel", className, onOpenChange, closeOnScroll }: PopoverProps) {
  const [open, setOpen] = React.useState(false);
  const anchorRef = React.useRef<HTMLSpanElement>(null);
  const panelRef = React.useRef<HTMLSpanElement>(null);
  const [up, setUp] = React.useState(false);                  // opens above its trigger when there is no room below
  const triggerRef = React.useRef<HTMLElement>(null);
  const panelId = React.useId();
  const asSheet = open && onPhone();

  const prevOpen = React.useRef(open);
  React.useEffect(() => {
    if (prevOpen.current !== open) {
      prevOpen.current = open;
      onOpenChange?.(open);
    }
  });

  const close = React.useCallback(() => {
    setOpen(false);
    triggerRef.current?.focus?.(); // hand focus back for keyboard users
  }, []);

  React.useEffect(() => {
    if (!open || asSheet) return;       // the sheet closes itself (backdrop, Close, Esc, the app's back button)
    function onDocDown(e: MouseEvent) {
      if (!anchorRef.current?.contains(e.target as Node)) setOpen(false);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") { e.stopPropagation(); close(); }
    }
    function onScroll(e: Event) {
      if (!anchorRef.current?.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", onDocDown);
    document.addEventListener("keydown", onKey, true);   // capture: Esc closes this, not a <Modal> underneath
    if (closeOnScroll) window.addEventListener("scroll", onScroll, true);   // capture: scroll does not bubble
    return () => {
      document.removeEventListener("mousedown", onDocDown);
      document.removeEventListener("keydown", onKey, true);
      if (closeOnScroll) window.removeEventListener("scroll", onScroll, true);
    };
  }, [open, asSheet, close, closeOnScroll]);

  // The panel hangs below its trigger; a scroll box or the window can end before it does and cut it off (the last row's "..." menu).
  // So: below when it fits, above when it fits there, else slid up by what overflows (never past the top of the visible area).
  React.useLayoutEffect(() => {
    const panel = panelRef.current;
    const anchor = anchorRef.current;
    panel?.style.removeProperty("--pop-shift");
    if (!open || !panel || !anchor) { setUp(false); return; }
    let limitTop = 0;
    let limitBottom = window.innerHeight;
    for (let el = anchor.parentElement; el; el = el.parentElement) {
      const cs = getComputedStyle(el);
      if (/(hidden|auto|scroll|clip)/.test(cs.overflowY)) {
        const r = el.getBoundingClientRect();
        limitTop = Math.max(limitTop, r.top);
        limitBottom = Math.min(limitBottom, r.bottom);
      }
    }
    limitTop += 4;
    limitBottom -= 4;
    const a = anchor.getBoundingClientRect();
    const h = panel.getBoundingClientRect().height;
    const gap = 6;
    if (a.bottom + gap + h <= limitBottom) { setUp(false); return; }
    if (a.top - gap - h >= limitTop) { setUp(true); return; }
    setUp(false);
    const shift = Math.min(a.bottom + gap + h - limitBottom, Math.max(0, a.bottom + gap - limitTop));
    panel.style.setProperty("--pop-shift", `${-shift}px`);
  }, [open]);

  const triggerProps: TriggerProps = {
    ref: triggerRef,
    onClick: (e) => { e.stopPropagation(); setOpen((v) => !v); },
    "aria-haspopup": "dialog",
    "aria-expanded": open,
    "aria-controls": panelId,
  };

  // A <span> (not <div>) so the anchor is valid inline content -- callers put
  // this next to text (e.g. a badge after a heading). The panel is
  // position:absolute so its block-in-inline nesting never reaches layout.
  const content = () => (typeof children === "function" ? children(close) : children);
  // React events bubble through a portal: a press in the sheet must not also reach the card or row around the trigger.
  const stop = (e: React.SyntheticEvent) => e.stopPropagation();

  return (
    <span className="popover-anchor" ref={anchorRef}>
      {renderTrigger(triggerProps)}
      {asSheet && (
        <span className="popover-sheet-events" onClick={stop} onMouseDown={stop} onKeyDown={stop}>
          <BottomSheet label={label} onClose={close}
            overlayClassName={anchorRef.current?.closest(".modal-card") ? "sheet--over-modal" : undefined}>
            <div id={panelId} className={`popover-sheet${variant === "menu" ? " popover-sheet--menu" : ""}${className ? ` ${className}` : ""}`}>
              {content()}
            </div>
          </BottomSheet>
        </span>
      )}
      {open && !asSheet && (
        <span
          id={panelId}
          ref={panelRef}
          role="dialog"
          aria-label={label}
          className={`popover popover--${align}${up ? " popover--up" : ""}${variant === "menu" ? " popover--menu" : ""}${className ? ` ${className}` : ""}`}
        >
          {content()}
        </span>
      )}
    </span>
  );
}
