export const REGIMES = [
  'BULL_LARGE',
  'BULL_SMALL',
  'OSC_LARGE',
  'OSC_SMALL',
  'BEAR_RISK_OFF',
] as const;

export type RegimeName = (typeof REGIMES)[number];

export const REGIME_COLORS: Record<RegimeName, string> = {
  BULL_LARGE: 'rgba(194, 65, 75, 0.075)',
  BULL_SMALL: 'rgba(249, 115, 22, 0.075)',
  OSC_LARGE: 'rgba(217, 151, 40, 0.085)',
  OSC_SMALL: 'rgba(13, 148, 136, 0.075)',
  BEAR_RISK_OFF: 'rgba(22, 129, 93, 0.08)',
};

export interface RegimePoint {
  trade_date: string;
  signal_regime?: string | null;
  confirmed_regime?: string | null;
}

export interface RegimeSegment {
  regime: string;
  startDate: string;
  endDate: string;
  startIndex: number;
  endIndex: number;
  startCoord: number;
  endCoord: number;
}

export function escapeHtml(value: unknown): string {
  return String(value).replace(/[&<>"']/g, (character) => {
    switch (character) {
      case '&': return '&amp;';
      case '<': return '&lt;';
      case '>': return '&gt;';
      case '"': return '&quot;';
      case "'": return '&#39;';
      default: return character;
    }
  });
}

export function buildRegimeSegments<T extends RegimePoint>(
  items: readonly T[],
  options: { boundaryGap?: boolean } = {},
): RegimeSegment[] {
  const boundaryGap = options.boundaryGap ?? false;
  const segments: RegimeSegment[] = [];
  let start = -1;
  let regime: string | null = null;

  const closeSegment = (endIndex: number) => {
    if (start < 0 || regime === null || endIndex < start) return;
    const first = items[start];
    const last = items[endIndex];
    if (!first || !last) return;
    const startCoord = start === 0 ? (boundaryGap ? -0.5 : 0) : start - 0.5;
    const endCoord = endIndex === items.length - 1
      ? (boundaryGap ? items.length - 0.5 : endIndex)
      : endIndex + 0.5;
    segments.push({
      regime,
      startDate: first.trade_date,
      endDate: last.trade_date,
      startIndex: start,
      endIndex,
      startCoord,
      endCoord,
    });
  };

  items.forEach((point, index) => {
    const nextRegime = point.signal_regime ?? point.confirmed_regime ?? null;
    if (nextRegime !== regime) {
      closeSegment(index - 1);
      regime = nextRegime;
      start = nextRegime ? index : -1;
    }
  });
  closeSegment(items.length - 1);
  return segments;
}
