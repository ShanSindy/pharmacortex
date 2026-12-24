/** Inline magnitude bar for table cells (probabilities 0-1). The number is always printed; the bar is supplementary. */
export function BarCell({ value, threshold }: { value: number; threshold?: number }) {
  const w = Math.max(0, Math.min(1, value)) * 100;
  return (
    <span className="barcell">
      <span className="num">{value < 0.01 ? "<1%" : value > 0.99 ? ">99%" : `${(value * 100).toFixed(1)}%`}</span>   {/* a simulation cannot show certainty */}
      <svg viewBox="0 0 100 8" width="80" height="8" aria-hidden="true" className="barcell-svg">
        <rect x="0" y="0" width="100" height="8" rx="4" className="bar-track" />
        <rect x="0" y="0" width={w} height="8" rx="4" className={threshold !== undefined && value >= threshold ? "bar-fill bar-alert" : "bar-fill"} />
        {threshold !== undefined && <line x1={threshold * 100} x2={threshold * 100} y1="0" y2="8" className="bar-threshold" />}
      </svg>
    </span>
  );
}
