import type { EChartsOption } from 'echarts';
import type { components } from '../../../shared/api-types';
import { formatNullableNumber, formatPercent } from '../../../shared/formatters';

export type NavPoint = components['schemas']['BacktestNavPoint'];
export type RegimeSegment = {
  regime: string;
  startDate: string;
  endDate: string;
  startIndex: number;
  endIndex: number;
};

const REGIME_COLORS: Record<string, string> = {
  BULL_LARGE: 'rgba(194, 65, 75, 0.075)',
  BULL_SMALL: 'rgba(249, 115, 22, 0.075)',
  OSC_LARGE: 'rgba(217, 151, 40, 0.085)',
  OSC_SMALL: 'rgba(13, 148, 136, 0.075)',
  BEAR_RISK_OFF: 'rgba(22, 129, 93, 0.08)',
};

export function buildRegimeSegments(items: NavPoint[]): RegimeSegment[] {
  const segments: RegimeSegment[] = [];
  let start = -1;
  let regime: string | null = null;

  const closeSegment = (endIndex: number) => {
    if (start < 0 || regime === null) return;
    const first = items[start];
    const last = items[endIndex];
    if (!first || !last) return;
    segments.push({ regime, startDate: first.trade_date, endDate: last.trade_date, startIndex: start, endIndex });
  };

  items.forEach((point, index) => {
    const nextRegime = point.signal_regime;
    if (nextRegime !== regime) {
      closeSegment(index - 1);
      regime = nextRegime;
      start = nextRegime ? index : -1;
    }
  });
  closeSegment(items.length - 1);
  return segments;
}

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

type RegimeArea = [{ xAxis: string; itemStyle: { color: string } }, { xAxis: string }];

function regimeAreaData(segments: RegimeSegment[]): RegimeArea[] {
  return segments.map((segment): RegimeArea => ([
    {
      xAxis: segment.startDate,
      itemStyle: { color: REGIME_COLORS[segment.regime] ?? 'rgba(102, 119, 124, 0.06)' },
    },
    { xAxis: segment.endDate },
  ]));
}

function value(value: number | null | undefined, asPercent = false): string {
  return asPercent ? formatPercent(value) : formatNullableNumber(value);
}

export function buildNavChartOption(items: NavPoint[]): EChartsOption {
  const dates = items.map((point) => point.trade_date);
  const navValues = finiteValues(items.map((point) => point.nav));
  const benchmarkValues = finiteValues(items.map((point) => point.benchmark_nav));
  const drawdownValues = finiteValues(items.map((point) => point.drawdown));
  const navBounds = paddedBounds([...navValues, ...benchmarkValues], 0, 1);
  const drawdownBounds = paddedBounds(drawdownValues, -0.05, 0.01);
  const areas = regimeAreaData(buildRegimeSegments(items));

  return {
    animation: false,
    color: ['#087f78', '#87949a', '#c2414b'],
    grid: [
      { left: 58, right: 24, top: 28, height: '48%' },
      { left: 58, right: 24, top: '69%', bottom: 35 },
    ],
    axisPointer: { link: [{ xAxisIndex: [0, 1] }] },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross' },
      formatter: (input: unknown) => {
        const params = Array.isArray(input) ? input as Array<{ axisValue?: unknown; seriesName?: unknown; data?: unknown }> : [];
        const index = dates.indexOf(String(params[0]?.axisValue ?? ''));
        const point = items[index];
        if (!point) return '';
        const seriesLines = params.map((item) => {
          const raw = item.data;
          const numeric = typeof raw === 'number' && Number.isFinite(raw) ? raw : null;
          return `${String(item.seriesName ?? '')}：${numeric === null ? '—' : value(numeric, String(item.seriesName).includes('回撤'))}`;
        });
        const regime = point.signal_regime ?? '暂无状态';
        return [
          `执行日：${point.trade_date}`,
          `信号日：${point.signal_date ?? '—'}`,
          `生效信号状态：${regime}（该状态来自信号日收盘）`,
          ...seriesLines,
        ].join('<br/>');
      },
    },
    xAxis: [
      { type: 'category', gridIndex: 0, data: dates, boundaryGap: false, axisLabel: { show: false }, axisLine: { lineStyle: { color: '#dce5e1' } } },
      { type: 'category', gridIndex: 1, data: dates, boundaryGap: false, axisLabel: { color: '#66777c', hideOverlap: true }, axisLine: { lineStyle: { color: '#dce5e1' } } },
    ],
    yAxis: [
      { type: 'value', gridIndex: 0, min: navBounds[0], max: navBounds[1], scale: true, axisLabel: { color: '#66777c' }, splitLine: { lineStyle: { color: '#edf1ef' } } },
      { type: 'value', gridIndex: 1, min: drawdownBounds[0], max: Math.max(drawdownBounds[1], 0), scale: true, axisLabel: { color: '#66777c', formatter: (v: number) => `${formatNullableNumber(v * 100, 1)}%` }, splitLine: { lineStyle: { color: '#edf1ef' } } },
    ],
    series: [
      {
        name: '策略净值', type: 'line', xAxisIndex: 0, yAxisIndex: 0,
        data: items.map((point) => Number.isFinite(point.nav) ? point.nav : null),
        showSymbol: items.length === 1, symbolSize: 7, connectNulls: false,
        lineStyle: { width: 2.3 },
        markArea: { silent: true, data: areas },
      },
      {
        name: '基准净值', type: 'line', xAxisIndex: 0, yAxisIndex: 0,
        data: items.map((point) => Number.isFinite(point.benchmark_nav) ? point.benchmark_nav : null),
        showSymbol: items.length === 1, symbolSize: 6, connectNulls: false,
        lineStyle: { width: 1.6, type: 'dashed' },
      },
      {
        name: '回撤', type: 'line', xAxisIndex: 1, yAxisIndex: 1,
        data: items.map((point) => Number.isFinite(point.drawdown) ? point.drawdown : null),
        showSymbol: items.length === 1, symbolSize: 6, connectNulls: false,
        lineStyle: { width: 1.6, color: '#c2414b' }, areaStyle: { color: 'rgba(194, 65, 75, 0.12)' },
        markArea: { silent: true, data: areas },
      },
    ],
  };
}

export function chartHasFiniteNav(items: NavPoint[]): boolean {
  return items.some((point) => typeof point.nav === 'number' && Number.isFinite(point.nav));
}
