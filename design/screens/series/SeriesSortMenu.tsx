import { Popover } from "../../components/Popover"
import { IconCheck, IconSort } from "../../icons"

export type OrderMode = "upload" | "story";

// Must match server/core/series_order.py ORDER_MODES (the server rejects any other value).
export const ORDER_MODES: { value: OrderMode; label: string; hint: string }[] = [
  { value: "upload", label: "Upload order", hint: "By registration date; numbered episodes are re-ranked by number among themselves" },
  { value: "story", label: "Story order", hint: "By episode number: an unnumbered title first, side stories last" },
];

// The button shows what is in effect, not the word "Sort".
const BUTTON_LABEL: Record<OrderMode, string> = { upload: "Upload", story: "Story" };

/** Sort button + menu. `current` is the series' automatic mode, or null while a hand-made order is in effect. */
export function SeriesSortMenu({ current, disabled, onPick }: {
  current: OrderMode | null;
  disabled: boolean;
  onPick: (mode: OrderMode) => void;
}) {
  return (
    <Popover
      label="Sort order"
      align="start"
      variant="menu"
      className="series-sort-menu"
      renderTrigger={p => (
        <button {...p} type="button" className="adm-btn adm-btn--ghost adm-btn--sm" disabled={disabled}>
          <IconSort size={14} /> {current ? BUTTON_LABEL[current] : "Custom"}
        </button>
      )}
    >
      {close => ORDER_MODES.map(o => (
        <button
          key={o.value}
          type="button"
          className={`dropdown__item dropdown__item--check${current === o.value ? " is-on" : ""}`}
          title={o.hint}
          onClick={() => { onPick(o.value); close(); }}
        >
          <span>{o.label}</span>
          {current === o.value && <IconCheck size={13} />}
        </button>
      ))}
    </Popover>
  );
}
