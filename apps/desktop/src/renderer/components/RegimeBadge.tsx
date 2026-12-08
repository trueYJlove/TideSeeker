const REGIME_LABELS: Record<string, { label: string; className: string }> = {
  BULL_LARGE: { label: '大盘趋势', className: 'bg-rose-50 text-rise ring-rose-200' },
  BULL_SMALL: { label: '小盘趋势', className: 'bg-rose-50 text-rise ring-rose-200' },
  OSC_LARGE: { label: '大盘震荡', className: 'bg-amber-50 text-warning ring-amber-200' },
  OSC_SMALL: { label: '小盘震荡', className: 'bg-amber-50 text-warning ring-amber-200' },
  BEAR_RISK_OFF: { label: '风险防御', className: 'bg-emerald-50 text-fall ring-emerald-200' },
};

export function RegimeBadge({ regime }: { regime: string | null | undefined }) {
  if (!regime) return <span className="text-sm text-muted">暂无状态</span>;
  const item = REGIME_LABELS[regime] ?? { label: regime, className: 'bg-slate-100 text-slate-700 ring-slate-200' };
  return (
    <span className={`inline-flex items-center rounded-full px-3 py-1 text-xs font-semibold ring-1 ring-inset ${item.className}`}>
      <span className="mr-2 size-1.5 rounded-full bg-current" aria-hidden="true" />
      {item.label}
    </span>
  );
}
