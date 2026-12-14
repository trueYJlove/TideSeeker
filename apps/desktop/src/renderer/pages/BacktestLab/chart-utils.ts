import type { EChartsOption } from 'echarts';
import type { components } from '../../../shared/api-types';
import { formatNullableNumber, formatRatePercent } from '../../../shared/formatters';
import { regimeLabel } from '../../../shared/labels';
import { buildRegimeSegments, escapeHtml, getChartPalette } from '../../lib/chart-theme';
import type { RegimeSegment, RegimeName } from '../../lib/chart-theme';
import type { ResolvedTheme } from '../../lib/theme';

export { buildRegimeSegments, escapeHtml, REGIME_COLORS } from '../../lib/chart-theme';
export type { RegimeSegment } from '../../lib/chart-theme';

export type NavPoint = components['schemas']['BacktestNavPoint'];

function finiteValues(values: Array<number | null | undefined>): number[] {
  return values.filter((value): value is number => typeof value === 'number' && Number.isFinite(value));
}

function paddedBounds(values: number[], fallbackMin: number, fallbackMax: number): [number, number] {
  if (values.length === 0) return [fallbackMin, fallbackMax];
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min;
  const pad = span === 0 ? Math.max(Math.abs(max) * 0.05, 0.01) : span * 0.12;
  return [min - pad, max + pad];
}

type RegimeArea = [
  { xAxis: number | string; itemStyle: { color: string } },
  { xAxis: number | string },
];

function regimeAreaData(segments: RegimeSegment[], regimeColors: Record<RegimeName, string>): RegimeArea[] {
  return segments.map((segment): RegimeArea => ([
    {
      xAxis: segment.startCoord,
      itemStyle: {
        color: regimeColors[segment.regime as RegimeName] ?? 'rgba(102, 119, 124, 0.06)',
      },
    },
    { xAxis: segment.endCoord },
  ]));
}

function value(value: number | null | undefined, asPercent = false): string {
  return asPercent ? formatRatePercent(value, 6) : formatNullableNumber(value, 6);
}

export function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined'
    && typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export function buildNavChartOption(items: NavPoint[], theme: ResolvedTheme = 'light'): EChartsOption {
  const palette = getChartPalette(theme);
  const animate = !prefersReducedMotion();
  const dates = items.map((point) => point.trade_date);
  const navValues = finiteValues(items.map((point) => point.nav));
  const benchmarkValues = finiteValues(items.map((point) => point.benchmark_nav));
  const drawdownValues = finiteValues(items.map((point) => point.drawdown));
  const navBounds = paddedBounds([...navValues, ...benchmarkValues], 0, 1);
  const drawdownBounds = paddedBounds(drawdownValues, -0.05, 0.01);
  const areas = regimeAreaData(buildRegimeSegments(items), palette.regimeColors);

  // The extrema are padded, not data points. Label only the readable interior ticks.
  const tickLabel = { color: palette.axisLabel, hideOverlap: true, showMinLabel: false, showMaxLabel: false };

  return {
    animation: animate,
    animationDuration: 260,
    animationEasing: 'cubicOut',
    animationDurationUpdate: 300,
    animationEasingUpdate: 'cubicOut',
    color: [palette.accent, palette.benchmark, palette.fall],
    grid: [
      { left: 66, right: 22, top: 20, height: '49%' },
      { left: 66, right: 22, top: '68%', bottom: 32 },
    ],
    axisPointer: { link: [{ xAxisIndex: [0, 1] }] },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross' },
      backgroundColor: palette.tooltipBg,
      borderColor: palette.tooltipBorder,
      textStyle: { color: palette.tooltipText, fontSize: 12 },
      formatter: (input: unknown) => {
        const params = Array.isArray(input) ? input as Array<{ axisValue?: unknown; seriesName?: unknown; data?: unknown }> : [];
        const index = dates.indexOf(String(params[0]?.axisValue ?? ''));
        const point = items[index];
        if (!point) return '';
        const seriesLines = params.map((item) => {
          const raw = item.data;
          const numeric = typeof raw === 'number' && Number.isFinite(raw) ? raw : null;
          const name = String(item.seriesName ?? '');
          return `${escapeHtml(name)}：${numeric === null ? '—' : value(numeric, name.includes('回撤'))}`;
        });
        const regime = point.signal_regime ? regimeLabel(point.signal_regime) : '暂无状态';
        return [
          `执行日：${escapeHtml(point.trade_date)}`,
          `信号日：${escapeHtml(point.signal_date ?? '—')}`,
          `生效信号状态：${escapeHtml(regime)}（该状态来自信号日收盘）`,
          ...seriesLines,
        ].join('<br/>');
      },
    },
    xAxis: [
      { type: 'category', gridIndex: 0, data: dates, boundaryGap: false, axisLabel: { show: false }, axisLine: { lineStyle: { color: palette.axisLine } } },
      { type: 'category', gridIndex: 1, data: dates, boundaryGap: false, axisLabel: { color: palette.axisLabel, hideOverlap: true }, axisLine: { lineStyle: { color: palette.axisLine } } },
    ],
    yAxis: [
      { type: 'value', gridIndex: 0, min: navBounds[0], max: navBounds[1], scale: true, axisLabel: { ...tickLabel, formatter: (v: number) => value(v) }, splitLine: { lineStyle: { color: palette.splitLine } } },
      { type: 'value', gridIndex: 1, min: drawdownBounds[0], max: Math.max(drawdownBounds[1], 0), scale: true, splitNumber: 3, axisLabel: { ...tickLabel, formatter: (v: number) => value(v, true) }, splitLine: { lineStyle: { color: palette.splitLine } } },
    ],
    series: [
      {
        id: 'strategy-nav',
        name: '策略净值', type: 'line', xAxisIndex: 0, yAxisIndex: 0,
        data: items.map((point) => Number.isFinite(point.nav) ? point.nav : null),
        showSymbol: items.length === 1, symbolSize: 7, connectNulls: false,
        lineStyle: { width: 2.3 },
        markArea: { silent: true, data: areas },
      },
      {
        id: 'benchmark-nav',
        name: '基准净值', type: 'line', xAxisIndex: 0, yAxisIndex: 0,
        data: items.map((point) => Number.isFinite(point.benchmark_nav) ? point.benchmark_nav : null),
        showSymbol: items.length === 1, symbolSize: 6, connectNulls: false,
        lineStyle: { width: 1.6, type: 'dashed' },
      },
      {
        id: 'drawdown',
        name: '回撤', type: 'line', xAxisIndex: 1, yAxisIndex: 1,
        data: items.map((point) => Number.isFinite(point.drawdown) ? point.drawdown : null),
        showSymbol: items.length === 1, symbolSize: 6, connectNulls: false,
        lineStyle: { width: 1.6, color: palette.fall }, areaStyle: { color: palette.fallArea },
        markArea: { silent: true, data: areas },
      },
    ],
  };
}

export function chartHasFiniteNav(items: NavPoint[]): boolean {
  return items.some((point) => typeof point.nav === 'number' && Number.isFinite(point.nav));
}
