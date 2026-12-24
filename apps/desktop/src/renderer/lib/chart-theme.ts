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
  BULL_LARGE: 'rgba(255, 130, 140, 0.13)',
  BULL_SMALL: 'rgba(246, 154, 94, 0.12)',
  OSC_LARGE: 'rgba(238, 186, 82, 0.115)',
  OSC_SMALL: 'rgba(96, 176, 245, 0.13)',
  BEAR_RISK_OFF: 'rgba(52, 208, 148, 0.115)',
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
  tooltipShadow: string;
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
  tooltipShadow: '0 8px 24px rgba(13, 27, 36, 0.12)',
  regimeColors: REGIME_COLORS,
};

const DARK_PALETTE: ChartPalette = {
  accent: '#29c7bd',
  benchmark: '#9ab0c2',
  rise: '#ff828c',
  riseArea: 'rgba(255, 130, 140, 0.16)',
  fall: '#34d094',
  fallArea: 'rgba(52, 208, 148, 0.16)',
  neutral: '#4d6070',
  axisLine: 'rgba(214, 234, 248, 0.12)',
  axisLabel: '#9ab0c2',
  axisLabelStrong: '#b0c2d2',
  splitLine: 'rgba(214, 234, 248, 0.065)',
  zeroLine: '#9ab0c2',
  suspendedArea: 'rgba(154, 176, 194, 0.18)',
  suspendedLabel: '#b0c2d2',
  tooltipBg: '#1f2e3d',
  tooltipBorder: 'rgba(214, 234, 248, 0.22)',
  tooltipText: '#eaf2f8',
  tooltipShadow: '0 10px 28px rgba(0, 0, 0, 0.48)',
  regimeColors: REGIME_COLORS_DARK,
};

function readRgbTriplet(style: CSSStyleDeclaration, varName: string): [number, number, number] | null {
  const raw = style.getPropertyValue(varName).trim();
  if (!raw) return null;
  const parts = raw.split(/\s+/).map(Number);
  if (parts.length !== 3 || parts.some((n) => !Number.isFinite(n))) return null;
  return [parts[0]!, parts[1]!, parts[2]!];
}

function rgbToHex([r, g, b]: [number, number, number]): string {
  const toHex = (value: number) => Math.max(0, Math.min(255, Math.round(value))).toString(16).padStart(2, '0');
  return `#${toHex(r)}${toHex(g)}${toHex(b)}`;
}

function rgbToRgba([r, g, b]: [number, number, number], alpha: number): string {
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

export function getChartPalette(theme: ResolvedTheme = 'light'): ChartPalette {
  const fallback = theme === 'dark' ? DARK_PALETTE : LIGHT_PALETTE;
  if (typeof document === 'undefined' || typeof window === 'undefined' || typeof window.getComputedStyle !== 'function') {
    return fallback;
  }
  const root = document.documentElement;
  const activeTheme: ResolvedTheme = root.dataset.theme === 'dark' ? 'dark' : 'light';
  if (activeTheme !== theme) return fallback;

  const style = window.getComputedStyle(root);
  const tide = readRgbTriplet(style, '--ts-tide');
  const muted = readRgbTriplet(style, '--ts-muted');
  const secondary = readRgbTriplet(style, '--ts-secondary');
  const ink = readRgbTriplet(style, '--ts-ink');
  const panel = readRgbTriplet(style, '--ts-panel');
  const rise = readRgbTriplet(style, '--ts-rise');
  const fall = readRgbTriplet(style, '--ts-fall');
  if (!tide || !muted || !secondary || !ink || !panel || !rise || !fall) {
    return fallback;
  }

  const line = style.getPropertyValue('--ts-line').trim() || fallback.axisLine;
  const lineStrong = style.getPropertyValue('--ts-line-strong').trim();
  const surfaceRaised = readRgbTriplet(style, '--ts-surface-raised');
  const bullLarge = readRgbTriplet(style, '--ts-regime-bull-large');
  const bullSmall = readRgbTriplet(style, '--ts-regime-bull-small');
  const oscLarge = readRgbTriplet(style, '--ts-regime-osc-large');
  const oscSmall = readRgbTriplet(style, '--ts-regime-osc-small');
  const bear = readRgbTriplet(style, '--ts-regime-bear');
  const isDark = theme === 'dark';

  return {
    ...fallback,
    accent: rgbToHex(tide),
    benchmark: rgbToHex(muted),
    rise: rgbToHex(rise),
    riseArea: rgbToRgba(rise, isDark ? 0.16 : 0.12),
    fall: rgbToHex(fall),
    fallArea: rgbToRgba(fall, isDark ? 0.16 : 0.12),
    axisLine: line,
    axisLabel: rgbToHex(muted),
    axisLabelStrong: rgbToHex(secondary),
    zeroLine: isDark ? rgbToHex(muted) : fallback.zeroLine,
    suspendedArea: rgbToRgba(muted, isDark ? 0.18 : 0.13),
    suspendedLabel: isDark ? rgbToHex(secondary) : rgbToHex(muted),
    tooltipBg: isDark ? (surfaceRaised ? rgbToHex(surfaceRaised) : fallback.tooltipBg) : rgbToHex(panel),
    tooltipBorder: isDark ? (lineStrong || fallback.tooltipBorder) : line,
    tooltipText: rgbToHex(ink),
    regimeColors: {
      BULL_LARGE: bullLarge ? rgbToRgba(bullLarge, isDark ? 0.13 : 0.08) : fallback.regimeColors.BULL_LARGE,
      BULL_SMALL: bullSmall ? rgbToRgba(bullSmall, isDark ? 0.12 : 0.08) : fallback.regimeColors.BULL_SMALL,
      OSC_LARGE: oscLarge ? rgbToRgba(oscLarge, isDark ? 0.115 : 0.09) : fallback.regimeColors.OSC_LARGE,
      OSC_SMALL: oscSmall ? rgbToRgba(oscSmall, isDark ? 0.13 : 0.085) : fallback.regimeColors.OSC_SMALL,
      BEAR_RISK_OFF: bear ? rgbToRgba(bear, isDark ? 0.115 : 0.08) : fallback.regimeColors.BEAR_RISK_OFF,
    },
  };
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
