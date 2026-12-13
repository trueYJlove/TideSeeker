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
  accent: '#0a7872',
  benchmark: '#6b7882',
  rise: '#c43842',
  riseArea: 'rgba(196, 56, 66, 0.12)',
  fall: '#167b59',
  fallArea: 'rgba(22, 123, 89, 0.12)',
  neutral: '#b5b8b4',
  axisLine: '#e3e1d9',
  axisLabel: '#606a6e',
  axisLabelStrong: '#4a5458',
  splitLine: 'rgba(23, 29, 31, 0.065)',
  zeroLine: '#8a9498',
  suspendedArea: 'rgba(108, 119, 123, 0.14)',
  suspendedLabel: '#606a6e',
  tooltipBg: '#ffffff',
  tooltipBorder: '#e3e1d9',
  tooltipText: '#171d1f',
  regimeColors: REGIME_COLORS,
};

const DARK_PALETTE: ChartPalette = {
  accent: '#27b8aa',
  benchmark: '#798790',
  rise: '#f06570',
  riseArea: 'rgba(240, 101, 112, 0.16)',
  fall: '#3bc492',
  fallArea: 'rgba(59, 196, 146, 0.16)',
  neutral: '#536068',
  axisLine: 'rgba(236, 242, 245, 0.12)',
  axisLabel: '#8d9ba3',
  axisLabelStrong: '#c2cdd3',
  splitLine: 'rgba(236, 242, 245, 0.065)',
  zeroLine: '#798790',
  suspendedArea: 'rgba(125, 139, 147, 0.20)',
  suspendedLabel: '#a4b1b8',
  tooltipBg: '#1a1f24',
  tooltipBorder: 'rgba(236, 242, 245, 0.14)',
  tooltipText: '#ecf2f5',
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
