const REGIME_LEGEND_ITEMS = [
  ['BULL_LARGE', '大盘趋势', 'border-regime-bull-large/60 bg-regime-bull-large/25'],
  ['BULL_SMALL', '小盘趋势', 'border-regime-bull-small/60 bg-regime-bull-small/25'],
  ['OSC_LARGE', '大盘震荡', 'border-regime-osc-large/60 bg-regime-osc-large/25'],
  ['OSC_SMALL', '小盘震荡', 'border-regime-osc-small/60 bg-regime-osc-small/25'],
  ['BEAR_RISK_OFF', '风险防御', 'border-regime-bear/60 bg-regime-bear/25'],
] as const;

export function RegimeLegend({ presentRegimes }: { presentRegimes?: ReadonlySet<string> }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <span className="text-muted">背景色带</span>
      {REGIME_LEGEND_ITEMS.map(([key, label, swatchClass]) => (
        <span
          key={key}
          className={`flex items-center gap-1.5 transition-opacity duration-150 ${presentRegimes && presentRegimes.size > 0 && !presentRegimes.has(key) ? 'opacity-40' : ''}`}
        >
          <i className={`regime-swatch ${swatchClass}`} aria-hidden="true" />
          <span>{label}</span>
        </span>
      ))}
    </div>
  );
}
