// Option helpers for <SettingRow> (the reader settings modal and the Settings page).

export type SettingOption = [value: string, label: string];

// Float-safe key shared by the options and the `value` prop so 0.1 + 0.2-style
// drift can never make the current value miss its own option.
export const numKey = (n: number): string => String(+n.toFixed(5));

interface NumericSpec {
  min: number;
  max: number;
  step: number;
  /** lattice origin; defaults to `min`. Font size anchors at 1 so 100% sits on it. */
  anchor?: number;
  /** persisted value; kept as an option even when it sits off the lattice */
  current: number;
  format: (n: number) => string;
}

export function numericOptions({ min, max, step, anchor = min, current, format }: NumericSpec): SettingOption[] {
  const values = new Set<number>([+current.toFixed(5)]);
  for (let k = Math.ceil((min - anchor) / step - 1e-9); anchor + k * step <= max + 1e-9; k++) {
    values.add(+(anchor + k * step).toFixed(5));
  }
  return [...values].sort((a, b) => a - b).map((n): SettingOption => [numKey(n), format(n)]);
}
