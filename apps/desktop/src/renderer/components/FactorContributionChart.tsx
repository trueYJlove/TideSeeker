import { useMemo } from 'react';
import type { EChartsOption } from 'echarts';
import type { components } from '../../shared/api-types';
import { formatNullableNumber } from '../../shared/formatters';
import { factorLabel } from '../../shared/labels';
import { escapeHtml, getChartPalette } from '../lib/chart-theme';
import { useTheme } from '../lib/theme';
import { useECharts } from '../lib/useECharts';

type Contribution = components['schemas']['FactorContributionItem'];

function finiteNumber(value: number | null | undefined): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

export function FactorContributionChart({ items }: { items: Contribution[] }) {
  const { resolved } = useTheme();
  const palette = getChartPalette(resolved);
  const validItems = useMemo(
    () => items.filter((item) => item.factor_id.trim().length > 0),
    [items],
  );
  const maxMagnitude = useMemo(
    () => Math.max(0.01, ...validItems.map((item) => Math.abs(finiteNumber(item.excess_contribution) ?? 0))),
    [validItems],
  );
  const chartOption = useMemo<EChartsOption>(() => ({
    animation: false,
    grid: { left: 12, right: 24, top: 14, bottom: 28, containLabel: true },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: palette.tooltipBg,
      borderColor: palette.tooltipBorder,
      textStyle: { color: palette.tooltipText, fontSize: 12 },
      extraCssText: `box-shadow: ${palette.tooltipShadow};`,
      formatter: (input: unknown) => {
        const params = Array.isArray(input)
          ? input as Array<{ axisValue?: unknown; dataIndex?: unknown }>
          : [];
        const first = params[0];
        const index = typeof first?.dataIndex === 'number' ? first.dataIndex : -1;
        const item = validItems[index]
          ?? validItems.find((candidate) => candidate.factor_id === String(first?.axisValue ?? '') || factorLabel(candidate.factor_id) === String(first?.axisValue ?? ''));
        if (!item) return '';
        const displayName = factorLabel(item.factor_id);
        const header = displayName === item.factor_id
          ? `<strong>${escapeHtml(item.factor_id)}</strong>`
          : `<strong>${escapeHtml(displayName)}</strong> <span style="opacity:.72">(${escapeHtml(item.factor_id)})</span>`;
        return [
          header,
          `相对中位数超额贡献：${formatNullableNumber(item.excess_contribution, 3)}`,
          `原始值：${formatNullableNumber(item.raw_value, 4)}`,
          `截面分位：${item.percentile === null ? '—' : `${formatNullableNumber(item.percentile, 1)}%`}`,
          `绝对加权分：${formatNullableNumber(item.contribution, 3)}`,
        ].join('<br/>');
      },
    },
    xAxis: {
      type: 'value',
      min: -maxMagnitude * 1.1,
      max: maxMagnitude * 1.1,
      axisLabel: { color: palette.axisLabel, hideOverlap: true, showMinLabel: false, showMaxLabel: false },
      splitLine: { lineStyle: { color: palette.splitLine } },
    },
    yAxis: {
      type: 'category',
      data: validItems.map((item) => factorLabel(item.factor_id)),
      inverse: true,
      axisLabel: { color: palette.axisLabelStrong },
      axisLine: { lineStyle: { color: palette.axisLine } },
    },
    series: [{
      name: '相对中位数超额贡献',
      type: 'bar',
      barMaxWidth: 20,
      data: validItems.map((item) => {
        const value = finiteNumber(item.excess_contribution);
        return {
          value,
          itemStyle: {
            color: value === null ? palette.neutral : value >= 0 ? palette.rise : palette.fall,
            borderRadius: value !== null && value < 0 ? [4, 0, 0, 4] : [0, 4, 4, 0],
          },
        };
      }),
      markLine: {
        silent: true,
        symbol: 'none',
        label: { show: false },
        lineStyle: { color: palette.zeroLine, type: 'dashed' },
        data: [{ xAxis: 0 }],
      },
    }],
  }), [maxMagnitude, palette, validItems]);
  const chartRef = useECharts(validItems.length > 0 ? chartOption : null);

  if (validItems.length === 0) {
    return (
      <div className="flex min-h-48 items-center justify-center rounded-xl border border-dashed border-line bg-surface px-5 text-center text-sm text-muted" role="status">
        当前快照没有可用的因子归因数据。
      </div>
    );
  }

  return (
    <div>
      <div className="h-[300px] w-full" ref={chartRef} role="img" aria-label="相对中位数超额贡献双向条形图" />
      <p className="mt-2 text-xs text-muted">正值高于截面中位数，红色表示正贡献；负值低于中位数，绿色表示负贡献。悬停查看原始值、分位与绝对加权分。</p>
    </div>
  );
}
