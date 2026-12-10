const REGIME_LABELS: Record<string, { label: string; className: string }> = {
  BULL_LARGE: { label: '大盘趋势', className: 'bg-rise-soft text-rise ring-rise/25' },
  BULL_SMALL: { label: '小盘趋势', className: 'bg-rise-soft text-rise ring-rise/25' },
  OSC_LARGE: { label: '大盘震荡', className: 'bg-warning-soft text-warning ring-warning/25' },
  OSC_SMALL: { label: '小盘震荡', className: 'bg-warning-soft text-warning ring-warning/25' },
  BEAR_RISK_OFF: { label: '风险防御', className: 'bg-fall-soft text-fall ring-fall/25' },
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
