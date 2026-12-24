export function formatNullableNumber(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return new Intl.NumberFormat('zh-CN', { maximumFractionDigits: digits }).format(Object.is(value, -0) ? 0 : value);
}

export function formatFixedNumber(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return new Intl.NumberFormat('zh-CN', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(Object.is(value, -0) ? 0 : value);
}

export function formatPercent(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  const percent = value * 100;
  const formatted = `${formatNullableNumber(percent, digits)}%`;
  return percent > 0 ? `+${formatted}` : formatted;
}

export function formatFixedPercent(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  const percent = value * 100;
  const formatted = `${formatFixedNumber(percent, digits)}%`;
  return percent > 0 ? `+${formatted}` : formatted;
}

export function formatRatePercent(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return `${formatNullableNumber(value * 100, digits)}%`;
}

export function formatFixedRatePercent(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return `${formatFixedNumber(value * 100, digits)}%`;
}

export function formatDateRange(
  bounds: { start?: string | null; end?: string | null } | null | undefined,
): string {
  if (!bounds?.start || !bounds.end) return '暂无行情区间';
  return `${bounds.start} — ${bounds.end}`;
}

export function changeTone(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value) || value === 0) return 'text-muted';
  return value > 0 ? 'text-rise' : 'text-fall';
}
