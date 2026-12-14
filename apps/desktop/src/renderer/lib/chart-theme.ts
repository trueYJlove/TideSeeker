import type { ResolvedTheme } from './theme';

export const REGIMES = [
  'BULL_LARGE',
  'BULL_SMALL',
  'OSC_LARGE',
  'OSC_SMALL',
  'BEAR_RISK_OFF',
] as const;

export type RegimeName = (typeof REGIMES)[number];

export const REGIME_COLORS: Record<RegimeName, string> = {
  BULL_LARGE: 'rgba(196, 56, 66, 0.075)',
  BULL_SMALL: 'rgba(224, 110, 44, 0.075)',
  OSC_LARGE: 'rgba(196, 138, 28, 0.085)',
  OSC_SMALL: 'rgba(10, 120, 114, 0.075)',
  BEAR_RISK_OFF: 'rgba(22, 123, 89, 0.08)',
};

export const REGIME_COLORS_DARK: Record<RegimeName, string> = {
  BULL_LARGE: 'rgba(240, 101, 112, 0.11)',
  BULL_SMALL: 'rgba(242, 140, 74, 0.10)',
  OSC_LARGE: 'rgba(226, 165, 66, 0.10)',
  OSC_SMALL: 'rgba(39, 184, 170, 0.10)',
  BEAR_RISK_OFF: 'rgba(59, 196, 146, 0.10)',
};

export interface ChartPalette {
  accent: string;
  benchmark: string;
  rise: string;
  riseArea: string;
  fall: string;
  fallArea: string;
  neutral: string;
  axisLine: string;
  axisLabel: string;
  axisLabelStrong: string;
  splitLine: string;
  zeroLine: string;
  suspendedArea: string;
  suspendedLabel: string;
  tooltipBg: string;
  tooltipBorder: string;
  tooltipText: string;
  regimeColors: Record<RegimeName, string>;
}

const LIGHT_PALETTE: ChartPalette = {
  accent: '#0b6e75',
  benchmark: '#5f7282',
  rise: '#c8323b',
  riseArea: 'rgba(200, 50, 59, 0.12)',
  fall: '#137a55',
  fallArea: 'rgba(19, 122, 85, 0.12)',
  neutral: '#aeb9c4',
  axisLine: '#dce3ea',
  axisLabel: '#5f7282',
  axisLabelStrong: '#435563',
  splitLine: 'rgba(15, 26, 34, 0.065)',
  zeroLine: '#8499aa',
  suspendedArea: 'rgba(95, 114, 130, 0.13)',
  suspendedLabel: '#5f7282',
  tooltipBg: '#ffffff',
  tooltipBorder: '#dce3ea',
  tooltipText: '#0f1a22',
  regimeColors: REGIME_COLORS,
};

const DARK_PALETTE: ChartPalette = {
  accent: '#2bc4b5',
  benchmark: '#8499aa',
  rise: '#f0646e',
  riseArea: 'rgba(240, 100, 110, 0.16)',
  fall: '#34c78e',
  fallArea: 'rgba(52, 199, 142, 0.16)',
  neutral: '#4d6070',
  axisLine: 'rgba(224, 238, 248, 0.12)',
  axisLabel: '#8499aa',
  axisLabelStrong: '#a6b8c7',
  splitLine: 'rgba(224, 238, 248, 0.065)',
  zeroLine: '#8499aa',
  suspendedArea: 'rgba(132, 153, 170, 0.18)',
  suspendedLabel: '#a6b8c7',
  tooltipBg: '#141c24',
  tooltipBorder: 'rgba(224, 238, 248, 0.14)',
  tooltipText: '#e8f0f6',
  regimeColors: REGIME_COLORS_DARK,
};

export function getChartPalette(theme: ResolvedTheme = 'light'): ChartPalette {
  return theme === 'dark' ? DARK_PALETTE : LIGHT_PALETTE;
}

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
