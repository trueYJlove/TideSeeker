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
  BULL_LARGE: 'rgba(201, 42, 55, 0.08)',
  BULL_SMALL: 'rgba(214, 96, 34, 0.08)',
  OSC_LARGE: 'rgba(184, 125, 20, 0.09)',
  OSC_SMALL: 'rgba(30, 111, 184, 0.085)',
  BEAR_RISK_OFF: 'rgba(16, 122, 82, 0.08)',
};

export const REGIME_COLORS_DARK: Record<RegimeName, string> = {
  BULL_LARGE: 'rgba(242, 102, 113, 0.13)',
  BULL_SMALL: 'rgba(242, 144, 82, 0.12)',
  OSC_LARGE: 'rgba(232, 179, 73, 0.115)',
  OSC_SMALL: 'rgba(82, 164, 235, 0.13)',
  BEAR_RISK_OFF: 'rgba(48, 200, 140, 0.115)',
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
  accent: '#067482',
  benchmark: '#566979',
  rise: '#c92a37',
  riseArea: 'rgba(201, 42, 55, 0.12)',
  fall: '#107a52',
  fallArea: 'rgba(16, 122, 82, 0.12)',
  neutral: '#b8c6d3',
  axisLine: '#d6dfe7',
  axisLabel: '#566979',
  axisLabelStrong: '#3a4c5a',
  splitLine: 'rgba(13, 27, 36, 0.065)',
  zeroLine: '#869aae',
  suspendedArea: 'rgba(86, 105, 121, 0.13)',
  suspendedLabel: '#566979',
  tooltipBg: '#ffffff',
  tooltipBorder: '#d6dfe7',
  tooltipText: '#0d1b24',
  regimeColors: REGIME_COLORS,
};

const DARK_PALETTE: ChartPalette = {
  accent: '#29c7bd',
  benchmark: '#869cae',
  rise: '#f26671',
  riseArea: 'rgba(242, 102, 113, 0.16)',
  fall: '#30c88c',
  fallArea: 'rgba(48, 200, 140, 0.16)',
  neutral: '#4d6070',
  axisLine: 'rgba(214, 234, 248, 0.12)',
  axisLabel: '#869cae',
  axisLabelStrong: '#a8baca',
  splitLine: 'rgba(214, 234, 248, 0.065)',
  zeroLine: '#869cae',
  suspendedArea: 'rgba(134, 156, 174, 0.18)',
  suspendedLabel: '#a8baca',
  tooltipBg: '#111a23',
  tooltipBorder: 'rgba(214, 234, 248, 0.14)',
  tooltipText: '#eaf2f8',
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
