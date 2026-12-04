
interface LongOpChipProps {
  ops: { id: string; label: string; pct?: number }[];
  
}

export function LongOpChip({ ops }: LongOpChipProps) {
  const op = ops[ops.length - 1];
  const extra = ops.length - 1;
  return (
    <div className="longop-chip" role="status" aria-live="polite">
      <div className="bc-spinner bc-spinner--sm" />
      <div className="longop-chip-label">{op.label}</div>
      {extra > 0 && <span className="longop-chip-more tnum">+{extra}</span>}
    </div>
  );
}
