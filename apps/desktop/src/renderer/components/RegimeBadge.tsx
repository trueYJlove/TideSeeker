const REGIME_LABELS: Record<string, { label: string; className: string }> = {
  BULL_LARGE: { label: '大盘趋势', className: 'bg-regime-bull-large/12 text-regime-bull-large-ink ring-regime-bull-large/25' },
  BULL_SMALL: { label: '小盘趋势', className: 'bg-regime-bull-small/12 text-regime-bull-small-ink ring-regime-bull-small/25' },
  OSC_LARGE: { label: '大盘震荡', className: 'bg-regime-osc-large/12 text-regime-osc-large-ink ring-regime-osc-large/25' },
  OSC_SMALL: { label: '小盘震荡', className: 'bg-regime-osc-small/12 text-regime-osc-small-ink ring-regime-osc-small/25' },
  BEAR_RISK_OFF: { label: '风险防御', className: 'bg-regime-bear/12 text-regime-bear-ink ring-regime-bear/25' },
};

export function regimeLabel(regime: string | null | undefined): string {
  if (!regime) return '暂无状态';
  return REGIME_LABELS[regime]?.label ?? regime;
}

export function RegimeBadge({ regime, size = 'sm' }: { regime: string | null | undefined; size?: 'sm' | 'lg' }) {
  if (!regime) return <span className="text-xs text-muted">暂无状态</span>;
  const item = REGIME_LABELS[regime] ?? { label: regime, className: 'bg-surface-raised text-secondary ring-line' };
  return (
    <span className={`inline-flex items-center rounded-md font-medium ring-1 ring-inset ${size === 'lg' ? 'gap-2 px-3 py-1.5 text-sm' : 'gap-1.5 px-2 py-0.5 text-xs'} ${item.className}`}>
      <span className={`${size === 'lg' ? 'size-2' : 'size-1.5'} rounded-full bg-current`} aria-hidden="true" />
      {item.label}
    </span>
  );
}
