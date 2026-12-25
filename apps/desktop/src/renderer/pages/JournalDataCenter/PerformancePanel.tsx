import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { BarChart3, ChartNoAxesCombined, CircleHelp, Layers3, TrendingUp } from 'lucide-react';
import type { EChartsOption } from 'echarts';
import type { components } from '../../../shared/api-types';
import { changeTone, formatFixedNumber, formatFixedPercent, formatFixedRatePercent, formatNullableNumber } from '../../../shared/formatters';
import { regimeLabel } from '../../../shared/labels';
import { ErrorBanner } from '../../components/ErrorBanner';
import { ApiRequestError, requireApiData } from '../../lib/api-client';
import { buildRegimeSegments, escapeHtml, getChartPalette, type RegimeName } from '../../lib/chart-theme';
import { useTheme } from '../../lib/theme';
import { useECharts } from '../../lib/useECharts';
import type { StockContext } from '../../lib/navigation';

type Strategy = components['schemas']['StrategyMetadata'];
type Performance = components['schemas']['JournalPerformanceResponse'];
type OpenPosition = components['schemas']['JournalOpenPosition'];
type BenchmarkCode = '000300.SH' | '000985.CSI';
type CurveMode = 'return' | 'nav' | 'equity';
type SubTab = 'trades' | 'positions' | 'monthly' | 'attribution';

const CAPITAL_STORAGE_PREFIX = 'tideseeker.strategyCapital.';

function capitalKey(strategyId: string): string {
  return `${CAPITAL_STORAGE_PREFIX}${strategyId || '__all__'}`;
}

function readRawCapital(key: string): number | null {
  if (typeof window === 'undefined') return null;
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return null;
    const parsed = Number(raw);
    return Number.isFinite(parsed) && parsed > 0 && parsed <= 1e12 ? parsed : null;
  } catch {
    return null;
  }
}

function resolveInitialCapital(
  strategyId: string,
  strategies: Strategy[],
): number | null {
  const direct = readRawCapital(capitalKey(strategyId));
  if (direct !== null) return direct;
  if (strategyId) return null;
  // In "All strategies" view, inherit capital saved on the single active strategy.
  const savedFromStrategies = strategies
    .map((s) => readRawCapital(capitalKey(s.id)))
    .filter((v): v is number => v !== null);
  return savedFromStrategies.length === 1 ? savedFromStrategies[0]! : null;
}

function writeCapital(strategyId: string, capital: number | null): void {
  if (typeof window === 'undefined') return;
  try {
    const key = capitalKey(strategyId);
    if (capital === null) {
      window.localStorage.removeItem(key);
    } else {
      window.localStorage.setItem(key, String(capital));
    }
  } catch {
    // Ignore storage failures.
  }
}

function pctDecimals(values: Array<number | null | undefined>): number {
  const finite = values.filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
  if (finite.length === 0) return 1;
  const span = Math.max(...finite) - Math.min(...finite);
  const absMax = Math.max(...finite.map((v) => Math.abs(v)));
  const ref = Math.max(span, absMax);
  if (ref < 0.5) return 2;
  return 1;
}

function formatMoney(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  const sign = value < 0 ? '-' : '';
  return `${sign}¥${Math.round(Math.abs(value)).toLocaleString()}`;
}

function formatSignedMoney(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  const sign = value > 0 ? '+' : value < 0 ? '-' : '';
  return `${sign}¥${Math.round(Math.abs(value)).toLocaleString()}`;
}

function KpiCell({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: string }) {
  return (
    <div className="kpi-cell">
      <div className="text-xs font-medium text-muted">{label}</div>
      <div className={`mt-1.5 text-lg font-semibold tracking-tight tabular-nums xl:text-xl ${tone ?? 'text-ink'}`}>{value}</div>
      {note && <div className="mt-0.5 text-xs tabular-nums text-muted">{note}</div>}
    </div>
  );
}

function EquityCurveChart({
  data,
  curveMode,
  showRegimes,
  benchmarkLabel,
}: {
  data: Performance;
  curveMode: CurveMode;
  showRegimes: boolean;
  benchmarkLabel: string;
}) {
  const { resolved } = useTheme();
  const palette = useMemo(() => getChartPalette(resolved), [resolved]);
  const series = useMemo(() => data.nav_series ?? [], [data.nav_series]);
  const option = useMemo<EChartsOption>(() => {
    const dates = series.map((p) => p.trade_date);
    const mainValues = series.map((p) =>
      curveMode === 'equity'
        ? p.equity
        : curveMode === 'nav'
          ? p.nav
          : p.cumulative_return * 100,
    );
    const benchValues = series.map((p) => {
      if (p.benchmark_nav === null || p.benchmark_nav === undefined || !Number.isFinite(p.benchmark_nav)) return null;
      return curveMode === 'equity'
        ? p.benchmark_nav * data.kpis.initial_capital
        : curveMode === 'nav'
          ? p.benchmark_nav
          : (p.benchmark_nav - 1) * 100;
    });
    const drawdownValues = series.map((p) => p.drawdown * 100);
    const exposureValues = series.map((p) => p.exposure * 100);
    const allMain = [...mainValues, ...benchValues].filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
    const minMain = allMain.length ? Math.min(...allMain) : 0;
    const maxMain = allMain.length ? Math.max(...allMain) : 1;
    const spanMain = maxMain - minMain;
    const padMain = spanMain === 0 ? Math.max(Math.abs(maxMain) * 0.05, curveMode === 'nav' ? 0.02 : 0.5) : spanMain * 0.14;
    const mainDecimals = curveMode === 'return' ? pctDecimals(allMain) : 3;
    const minDd = drawdownValues.length ? Math.min(0, ...drawdownValues) : -1;
    const padDd = Math.max(Math.abs(minDd) * 0.15, 0.2);
    const ddDecimals = pctDecimals([minDd - padDd, 0]);

    type AreaTuple = [{ xAxis: number | string; itemStyle: { color: string } }, { xAxis: number | string }];
    const areas: AreaTuple[] = showRegimes
      ? buildRegimeSegments(series.map((p) => ({ trade_date: p.trade_date, signal_regime: p.signal_regime ?? null }))).map((seg): AreaTuple => ([
        {
          xAxis: seg.startCoord,
          itemStyle: { color: palette.regimeColors[seg.regime as RegimeName] ?? 'rgba(102,119,124,0.06)' },
        },
        { xAxis: seg.endCoord },
      ]))
      : [];

    const mainName = curveMode === 'equity' ? '账户总权益' : curveMode === 'nav' ? '实盘净值' : '累计收益率';
    const formatMain = (v: number) =>
      curveMode === 'equity'
        ? `¥${Math.round(v).toLocaleString()}`
        : curveMode === 'nav'
          ? v.toFixed(3)
          : `${v > 0 ? '+' : ''}${v.toFixed(mainDecimals)}%`;

    return {
      animation: false,
      color: [palette.accent, palette.benchmark, palette.fall, palette.neutral],
      grid: [
        { left: 68, right: 54, top: 18, height: '48%' },
        { left: 68, right: 54, top: '70%', bottom: 26 },
      ],
      axisPointer: { link: [{ xAxisIndex: [0, 1] }] },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross' },
        backgroundColor: palette.tooltipBg,
        borderColor: palette.tooltipBorder,
        textStyle: { color: palette.tooltipText, fontSize: 12 },
        extraCssText: `box-shadow: ${palette.tooltipShadow};`,
        formatter: (input: unknown) => {
          const params = Array.isArray(input) ? input as Array<{ dataIndex?: number }> : [];
          const idx = typeof params[0]?.dataIndex === 'number' ? params[0].dataIndex : -1;
          const pt = series[idx];
          if (!pt) return '';
          const bench = pt.benchmark_nav;
          const benchStr = typeof bench === 'number' && Number.isFinite(bench)
            ? curveMode === 'equity'
              ? formatMoney(bench * data.kpis.initial_capital)
              : curveMode === 'nav'
                ? bench.toFixed(4)
                : `${(bench - 1) >= 0 ? '+' : ''}${((bench - 1) * 100).toFixed(2)}%`
            : '—';
          return [
            `<strong>${escapeHtml(pt.trade_date)}</strong>`,
            `市场状态：${escapeHtml(regimeLabel(pt.signal_regime))}`,
            `${mainName}：${curveMode === 'equity' ? formatMoney(pt.equity) : curveMode === 'nav' ? pt.nav.toFixed(4) : `${pt.cumulative_return >= 0 ? '+' : ''}${(pt.cumulative_return * 100).toFixed(2)}%`}`,
            `${escapeHtml(benchmarkLabel)}：${benchStr}`,
            `现金 / 持仓：${formatMoney(pt.cash)} / ${formatMoney(pt.market_value)}（${pt.positions} 只）`,
            `实际仓位：${(pt.exposure * 100).toFixed(1)}% · 回撤：${(pt.drawdown * 100).toFixed(2)}%`,
          ].join('<br/>');
        },
      },
      xAxis: [
        { type: 'category', gridIndex: 0, data: dates, boundaryGap: false, axisLabel: { show: false }, axisLine: { lineStyle: { color: palette.axisLine } } },
        { type: 'category', gridIndex: 1, data: dates, boundaryGap: false, axisLabel: { color: palette.axisLabel, hideOverlap: true }, axisLine: { lineStyle: { color: palette.axisLine } } },
      ],
      yAxis: [
        {
          type: 'value', gridIndex: 0, min: minMain - padMain, max: maxMain + padMain, scale: true,
          axisLabel: { color: palette.axisLabel, hideOverlap: true, showMinLabel: false, showMaxLabel: false, formatter: formatMain },
          splitLine: { lineStyle: { color: palette.splitLine } },
        },
        {
          type: 'value', gridIndex: 1, min: minDd - padDd, max: 0, scale: true, splitNumber: 3,
          axisLabel: { color: palette.axisLabel, hideOverlap: true, formatter: (v: number) => `${v.toFixed(ddDecimals)}%` },
          splitLine: { lineStyle: { color: palette.splitLine } },
        },
        {
          type: 'value', gridIndex: 1, position: 'right', min: 0, max: 100, splitNumber: 2,
          axisLabel: { color: palette.axisLabel, formatter: (v: number) => `${Math.round(v)}%` },
          splitLine: { show: false },
        },
      ],
      series: [
        {
          id: 'journal-main', name: mainName, type: 'line', xAxisIndex: 0, yAxisIndex: 0,
          data: mainValues, showSymbol: series.length <= 2, symbolSize: 6, lineStyle: { width: 2.3 },
          markArea: { silent: true, data: areas },
        },
        {
          id: 'journal-bench', name: benchmarkLabel, type: 'line', xAxisIndex: 0, yAxisIndex: 0,
          data: benchValues, showSymbol: false, connectNulls: false,
          lineStyle: { width: 1.5, type: 'dashed' },
        },
        {
          id: 'journal-dd', name: '动态回撤', type: 'line', xAxisIndex: 1, yAxisIndex: 1,
          data: drawdownValues, showSymbol: false, lineStyle: { width: 1.4, color: palette.fall },
          areaStyle: { color: palette.fall, opacity: 0.16 },
        },
        {
          id: 'journal-exp', name: '实际仓位', type: 'line', xAxisIndex: 1, yAxisIndex: 2,
          data: exposureValues, showSymbol: false, step: 'end',
          lineStyle: { width: 1.2, type: 'dotted', color: palette.zeroLine },
        },
      ],
    };
  }, [benchmarkLabel, curveMode, data.kpis.initial_capital, palette, series, showRegimes]);

  const ref = useECharts(option);
  return <div ref={ref} className="h-[280px] w-full" role="img" aria-label="实盘跟单净值与回撤曲线" />;
}

function MonthlyReturnsChart({ data, benchmarkLabel }: { data: Performance; benchmarkLabel: string }) {
  const { resolved } = useTheme();
  const palette = useMemo(() => getChartPalette(resolved), [resolved]);
  const rows = useMemo(() => data.monthly_returns ?? [], [data.monthly_returns]);
  const option = useMemo<EChartsOption>(() => {
    const allPct = rows.flatMap((r) => [
      r.portfolio_return * 100,
      r.benchmark_return !== null && r.benchmark_return !== undefined ? r.benchmark_return * 100 : null,
    ]);
    const decimals = pctDecimals(allPct);
    return {
      animation: false,
      grid: { left: 58, right: 20, top: 24, bottom: 28 },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        backgroundColor: palette.tooltipBg,
        borderColor: palette.tooltipBorder,
        textStyle: { color: palette.tooltipText, fontSize: 12 },
        extraCssText: `box-shadow: ${palette.tooltipShadow};`,
        valueFormatter: (value) => {
          if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
          const sign = value > 0 ? '+' : '';
          return `${sign}${value.toFixed(2)}%`;
        },
      },
      legend: { right: 16, top: 0, textStyle: { color: palette.axisLabel, fontSize: 11 } },
      xAxis: {
        type: 'category',
        data: rows.map((r) => r.month),
        axisLabel: { color: palette.axisLabel },
        axisLine: { lineStyle: { color: palette.axisLine } },
      },
      yAxis: {
        type: 'value',
        axisLabel: { color: palette.axisLabel, formatter: (v: number) => `${v.toFixed(decimals)}%` },
        splitLine: { lineStyle: { color: palette.splitLine } },
      },
      series: [
        {
          name: '实盘月收益',
          type: 'bar',
          barMaxWidth: 28,
          data: rows.map((r) => ({
            value: Number((r.portfolio_return * 100).toFixed(2)),
            itemStyle: { color: r.portfolio_return >= 0 ? palette.rise : palette.fall, borderRadius: r.portfolio_return >= 0 ? [3, 3, 0, 0] : [0, 0, 3, 3] },
          })),
        },
        {
          name: benchmarkLabel,
          type: 'bar',
          barMaxWidth: 28,
          data: rows.map((r) => r.benchmark_return !== null && r.benchmark_return !== undefined ? Number((r.benchmark_return * 100).toFixed(2)) : null),
          itemStyle: { color: palette.benchmark, opacity: 0.7 },
        },
      ],
    };
  }, [benchmarkLabel, palette, rows]);
  const ref = useECharts(option);
  return <div ref={ref} className="h-[200px] w-full" role="img" aria-label="月度收益对比柱状图" />;
}

const COMPACT_SELECT = 'field-input field-input-compact';

export function PerformancePanel({
  ready,
  strategyId,
  onStrategyChange,
  strategies,
  tradesTotal,
  tradesTabContent,
  onOpenStock,
  onClosePosition,
  onCompareBacktest,
}: {
  ready: boolean;
  strategyId: string;
  onStrategyChange: (value: string) => void;
  strategies: Strategy[];
  tradesTotal: number;
  tradesTabContent: ReactNode;
  onOpenStock: (context: StockContext) => void;
  onClosePosition: (position: OpenPosition) => void;
  onCompareBacktest?: (preset: { strategyId: string; startDate?: string; endDate?: string; initialCash?: number }) => void;
}) {
  const [benchmark, setBenchmark] = useState<BenchmarkCode>('000300.SH');
  const [includeFees, setIncludeFees] = useState(true);
  const [curveMode, setCurveMode] = useState<CurveMode>('return');
  const [showRegimes, setShowRegimes] = useState(true);
  const [subTab, setSubTab] = useState<SubTab>('trades');
  const [initialCapital, setInitialCapital] = useState<number | null>(() => resolveInitialCapital(strategyId, strategies));
  const [capitalDraft, setCapitalDraft] = useState(() => {
    const saved = resolveInitialCapital(strategyId, strategies);
    return saved !== null ? String(saved) : '';
  });
  const clearedStrategiesRef = useRef<Set<string>>(new Set());
  const prevStrategyRef = useRef<string>(strategyId);
  const strategiesKey = strategies.map((s) => s.id).join(',');

  useEffect(() => {
    if (prevStrategyRef.current !== strategyId) {
      prevStrategyRef.current = strategyId;
      clearedStrategiesRef.current.delete(strategyId);
    }
    if (clearedStrategiesRef.current.has(strategyId)) return;
    const saved = resolveInitialCapital(strategyId, strategies);
    setInitialCapital(saved);
    setCapitalDraft(saved !== null ? String(saved) : '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [strategyId, strategiesKey]);

  const applyCapital = () => {
    const trimmed = capitalDraft.trim();
    if (!trimmed) {
      clearedStrategiesRef.current.add(strategyId);
      setInitialCapital(null);
      writeCapital(strategyId, null);
      return;
    }
    const parsed = Number(trimmed);
    if (Number.isFinite(parsed) && parsed > 0 && parsed <= 1e12) {
      clearedStrategiesRef.current.delete(strategyId);
      setInitialCapital(parsed);
      writeCapital(strategyId, parsed);
    } else {
      setCapitalDraft(initialCapital !== null ? String(initialCapital) : '');
    }
  };

  const queryParams = {
    benchmark,
    include_fees: includeFees,
    ...(strategyId ? { strategy_id: strategyId } : {}),
    ...(initialCapital !== null ? { initial_capital: initialCapital } : {}),
  };

  const perfQuery = useQuery({
    queryKey: ['journal-performance', strategyId, initialCapital, benchmark, includeFees],
    queryFn: () => requireApiData(window.tideseeker.api.getJournalPerformance(queryParams)),
    enabled: ready && typeof window.tideseeker?.api?.getJournalPerformance === 'function',
    retry: false,
  });

  const data = perfQuery.data;
  const kpis = data?.kpis;
  const navSeries = data?.nav_series ?? [];
  const monthlyReturns = data?.monthly_returns ?? [];
  const openPositions = data?.open_positions ?? [];
  const symbolAttribution = data?.symbol_attribution ?? [];
  const regimeAttribution = data?.regime_attribution ?? [];
  const benchmarkLabel = benchmark === '000300.SH' ? '沪深 300' : '中证全指';
  const perfError = perfQuery.error instanceof ApiRequestError ? perfQuery.error.apiError : null;
  const canCompare = Boolean(onCompareBacktest && strategyId && data?.has_trades && data.start_date && data.end_date);

  return (
    <div className="space-y-4">
      <section className="panel-surface overflow-hidden" aria-labelledby="journal-perf-title">
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-line px-5 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <TrendingUp size={16} strokeWidth={1.6} className="text-tide-ink" aria-hidden="true" />
            <h2 className="text-base font-semibold text-ink" id="journal-perf-title">实盘跟单绩效</h2>
            {data?.has_trades && data.start_date && data.end_date && (
              <span className="text-xs tabular-nums text-muted">
                {data.start_date === data.end_date ? `${data.start_date}（首日建仓）` : `${data.start_date} → ${data.end_date}`}
              </span>
            )}
            <span
              className="text-muted"
              title="净收益默认按双边万 2.5 佣金（最低 5 元）与股票卖出千 0.5 印花税估算，ETF 免印花税；未平仓记录支持部分减仓自动拆单。"
            >
              <CircleHelp size={14} aria-hidden="true" />
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="绩效筛选策略"
              className={`${COMPACT_SELECT} max-w-[190px]`}
              value={strategyId}
              onChange={(e) => onStrategyChange(e.target.value)}
              disabled={!ready}
            >
              <option value="">全部策略</option>
              {strategies.map((s) => (
                <option key={s.id} value={s.id}>{s.id}{s.is_builtin ? ' · 内置' : ''}</option>
              ))}
            </select>

            <div className="flex items-center gap-1">
              <input
                type="number"
                min="1000"
                step="1000"
                placeholder="初始本金(元)"
                aria-label="初始本金"
                value={capitalDraft}
                onChange={(e) => setCapitalDraft(e.target.value)}
                onBlur={applyCapital}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    applyCapital();
                  }
                }}
                className="field-input field-input-compact !w-28 tabular-nums"
              />
              <button type="button" className="button-secondary button-sm !h-8 !px-2" onClick={applyCapital}>应用</button>
              {initialCapital !== null && (
                <button
                  type="button"
                  className="button-secondary button-sm !h-8 !px-2 text-muted"
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => {
                    clearedStrategiesRef.current.add(strategyId);
                    setCapitalDraft('');
                    setInitialCapital(null);
                    writeCapital(strategyId, null);
                  }}
                >
                  清空
                </button>
              )}
            </div>

            <select
              aria-label="对比基准"
              className={COMPACT_SELECT}
              value={benchmark}
              onChange={(e) => setBenchmark(e.target.value as BenchmarkCode)}
              disabled={!ready}
            >
              <option value="000300.SH">基准：沪深 300</option>
              <option value="000985.CSI">基准：中证全指</option>
            </select>

            <div className="segmented" role="group" aria-label="费用口径">
              <button type="button" className={`segmented-btn ${includeFees ? 'segmented-btn-active' : ''}`} aria-pressed={includeFees} onClick={() => setIncludeFees(true)}>扣估算费用</button>
              <button type="button" className={`segmented-btn ${!includeFees ? 'segmented-btn-active' : ''}`} aria-pressed={!includeFees} onClick={() => setIncludeFees(false)}>税前毛收益</button>
            </div>

            {canCompare && data?.start_date && data?.end_date && (
              <button
                type="button"
                className="button-secondary button-sm !h-8"
                onClick={() => onCompareBacktest?.({
                  strategyId,
                  startDate: data.start_date!,
                  endDate: data.end_date!,
                  ...(data.kpis.initial_capital > 0 ? { initialCash: Math.round(data.kpis.initial_capital) } : {}),
                })}
              >
                <ChartNoAxesCombined size={13} aria-hidden="true" />
                回测对照
              </button>
            )}
          </div>
        </div>

        {perfError && <div className="p-4"><ErrorBanner error={perfError} /></div>}

        {data?.warnings?.length ? (
          <div className="space-y-1 border-b border-line bg-surface/40 px-5 py-2 text-xs">
            {data.warnings.map((w, idx) => (
              <div key={`${w.code}-${idx}`} className={w.severity === 'warning' ? 'font-medium text-warning-ink' : 'text-secondary'}>
                {w.message}
              </div>
            ))}
          </div>
        ) : null}

        {!ready ? (
          <div className="p-5 text-center text-sm text-muted">引擎就绪后计算实盘绩效…</div>
        ) : perfQuery.isLoading ? (
          <div className="p-5 text-center text-sm text-muted">正在汇总实盘逐日净值…</div>
        ) : !data || !data.has_trades || !kpis ? (
          <div className="flex min-h-28 flex-col items-center justify-center px-6 py-6 text-center">
            <p className="text-sm font-semibold text-ink">还没有可绘制曲线的交易记录</p>
            <p className="mt-1 max-w-md text-xs leading-5 text-muted">
              在「今日决策看板」登记买入，或点击下方「记录新交易」录入后，这里会自动按交易日盯市生成实盘净值曲线与归因。
            </p>
          </div>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-px border-b border-line bg-line md:grid-cols-3 xl:grid-cols-6">
              <KpiCell
                label={includeFees ? '累计净收益' : '累计毛收益'}
                value={formatFixedPercent(kpis.total_return)}
                note={`总盈亏 ${formatSignedMoney(kpis.total_pnl)}`}
                tone={changeTone(kpis.total_return)}
              />
              <KpiCell
                label={`相对${benchmarkLabel}`}
                value={formatFixedPercent(kpis.excess_return)}
                note={`基准 ${formatFixedPercent(kpis.benchmark_return)}`}
                tone={changeTone(kpis.excess_return)}
              />
              <KpiCell
                label="当前总权益"
                value={formatMoney(kpis.current_equity)}
                note={`本金 ${formatMoney(kpis.initial_capital)} · 仓位 ${(kpis.current_exposure * 100).toFixed(1)}%`}
              />
              <KpiCell
                label="已实现 / 浮盈"
                value={formatSignedMoney(kpis.realized_pnl)}
                note={`浮盈 ${formatSignedMoney(kpis.unrealized_pnl)} · 费 ${formatMoney(kpis.total_estimated_fees)}`}
                tone={changeTone(kpis.realized_pnl)}
              />
              <KpiCell
                label="最大回撤"
                value={formatFixedPercent(kpis.max_drawdown)}
                note={kpis.annualized_return !== null
                  ? `年化 ${formatFixedPercent(kpis.annualized_return)} · 夏普 ${formatNullableNumber(kpis.sharpe_ratio, 2)}`
                  : '满 5 个交易日后计算年化与夏普'}
                tone={kpis.max_drawdown < 0 ? 'text-fall' : 'text-ink'}
              />
              <KpiCell
                label={kpis.closed_trades > 0 ? '胜率 / 盈亏比' : '持仓 / 总笔数'}
                value={kpis.closed_trades > 0
                  ? formatFixedRatePercent(kpis.win_rate)
                  : `${kpis.open_trades} / ${kpis.total_trades}`}
                note={kpis.closed_trades > 0
                  ? `盈亏比 ${formatNullableNumber(kpis.profit_loss_ratio, 2)} · 均持 ${formatNullableNumber(kpis.avg_holding_days, 1)} 日${kpis.avg_excess_vs_topk !== null ? ` · 超Top-K ${formatFixedPercent(kpis.avg_excess_vs_topk)}` : ''}`
                  : `现金 ${formatMoney(kpis.current_cash)}`}
              />
            </div>

            {navSeries.length < 2 ? (
              <div className="flex flex-wrap items-center justify-between gap-3 bg-surface/35 px-5 py-3.5 text-xs">
                <div className="flex items-center gap-2 text-secondary">
                  <BarChart3 size={15} className="shrink-0 text-tide-ink" aria-hidden="true" />
                  <span>
                    已记录首日建仓（<strong className="tabular-nums text-ink">{data.start_date}</strong>），待下一交易日行情同步后自动展开逐日净值与回撤曲线。
                  </span>
                </div>
                <div className="flex flex-wrap items-center gap-3 tabular-nums text-muted">
                  <span>持仓市值 <strong className="text-ink">{formatMoney(kpis.current_market_value)}</strong></span>
                  <span className="h-3 w-px bg-line" aria-hidden="true" />
                  <span>剩余现金 <strong className="text-ink">{formatMoney(kpis.current_cash)}</strong></span>
                  <span className="h-3 w-px bg-line" aria-hidden="true" />
                  <span>当前持仓 <strong className="text-ink">{kpis.open_trades}</strong> 笔</span>
                </div>
              </div>
            ) : (
              <div className="p-4">
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <div className="segmented" role="group" aria-label="曲线口径">
                    <button type="button" className={`segmented-btn ${curveMode === 'return' ? 'segmented-btn-active' : ''}`} onClick={() => setCurveMode('return')}>累计收益率</button>
                    <button type="button" className={`segmented-btn ${curveMode === 'nav' ? 'segmented-btn-active' : ''}`} onClick={() => setCurveMode('nav')}>净值倍数</button>
                    <button type="button" className={`segmented-btn ${curveMode === 'equity' ? 'segmented-btn-active' : ''}`} onClick={() => setCurveMode('equity')}>账户总权益</button>
                  </div>
                  <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-secondary">
                    <input type="checkbox" checked={showRegimes} onChange={(e) => setShowRegimes(e.target.checked)} className="rounded border-line" />
                    叠加市场状态色带
                  </label>
                </div>
                <EquityCurveChart data={data} curveMode={curveMode} showRegimes={showRegimes} benchmarkLabel={benchmarkLabel} />
              </div>
            )}
          </>
        )}
      </section>

      <section className="panel-surface overflow-hidden" aria-labelledby="journal-table-title">
        <h2 className="sr-only" id="journal-table-title">人工交易台账</h2>
        <div className="flex flex-wrap items-center gap-5 border-b border-line bg-surface/40 px-5" role="tablist" aria-label="复盘明细视图">
          {([
            ['trades', `全部台账 (${tradesTotal})`],
            ['positions', `当前持仓 (${openPositions.length})`],
            ['monthly', `月度收益 (${monthlyReturns.length})`],
            ['attribution', '盈亏归因'],
          ] as const).map(([key, label]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={subTab === key}
              onClick={() => setSubTab(key)}
              className={`border-b-2 py-2.5 text-xs font-semibold transition-colors ${
                subTab === key ? 'border-tide text-tide-ink' : 'border-transparent text-muted hover:text-ink'
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {subTab === 'trades' && tradesTabContent}

        {subTab === 'positions' && (
          <div className="overflow-x-auto">
            {openPositions.length === 0 ? (
              <div className="p-6 text-center text-xs text-muted">当前无未平仓持仓，全部资金为现金状态。</div>
            ) : (
              <table className="w-full text-left text-xs tabular-nums">
                <thead className="bg-surface text-muted">
                  <tr>
                    <th className="px-4 py-2.5">标的</th>
                    <th className="px-3 py-2.5">策略</th>
                    <th className="px-3 py-2.5 text-right">持有天数</th>
                    <th className="px-3 py-2.5 text-right">成本 / 现价</th>
                    <th className="px-3 py-2.5 text-right">股数 / 市值</th>
                    <th className="px-3 py-2.5 text-right">占比</th>
                    <th className="px-3 py-2.5 text-right">浮盈</th>
                    <th className="px-4 py-2.5">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {openPositions.map((pos) => (
                    <tr key={pos.trade_id} className="border-t border-line/70 hover:bg-surface/60">
                      <td className="whitespace-nowrap px-4 py-2.5">
                        <button
                          type="button"
                          className="font-semibold text-tide-ink underline-offset-2 hover:underline"
                          onClick={() => onOpenStock({ tsCode: pos.ts_code, tradeDate: pos.entry_date, source: 'journal', returnTo: 'journal' })}
                        >
                          {pos.name ?? pos.ts_code}
                        </button>
                        <div className="font-mono text-xs text-muted">{pos.ts_code} · {pos.entry_date}</div>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-muted">{pos.strategy_id ?? '未关联'}</td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-right text-ink">{pos.holding_trading_days} 日</td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-right text-ink">{formatFixedNumber(pos.entry_price, 2)} / {formatFixedNumber(pos.current_close, 2)}</td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-right text-ink">{formatNullableNumber(pos.entry_shares, 0)} 股 · {formatMoney(pos.market_value)}</td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-right text-ink">{typeof pos.weight === 'number' && Number.isFinite(pos.weight) ? `${(pos.weight * 100).toFixed(1)}%` : '—'}</td>
                      <td className={`whitespace-nowrap px-3 py-2.5 text-right font-semibold ${changeTone(pos.unrealized_pnl)}`}>
                        {formatSignedMoney(pos.unrealized_pnl)} ({formatFixedPercent(pos.unrealized_return_pct)})
                      </td>
                      <td className="whitespace-nowrap px-4 py-2.5">
                        <button type="button" className="button-secondary button-sm" onClick={() => onClosePosition(pos)}>平仓 / 减仓</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {subTab === 'monthly' && (
          <div className="space-y-3 p-4">
            {monthlyReturns.length === 0 ? (
              <div className="p-4 text-center text-xs text-muted">暂无月度收益记录。</div>
            ) : (
              <>
                {monthlyReturns.length >= 2 && data ? (
                  <MonthlyReturnsChart data={data} benchmarkLabel={benchmarkLabel} />
                ) : (
                  <p className="text-xs text-muted">当前仅有 1 个月份数据，累计满 2 个月后自动展开月度对比柱状图。</p>
                )}
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs tabular-nums">
                    <thead className="bg-surface text-muted">
                      <tr>
                        <th className="px-3 py-2">月份</th>
                        <th className="px-3 py-2 text-right">实盘收益</th>
                        <th className="px-3 py-2 text-right">{benchmarkLabel}</th>
                        <th className="px-3 py-2 text-right">超额收益</th>
                        <th className="px-3 py-2 text-right">月度盈亏</th>
                        <th className="px-3 py-2 text-right">新开仓数</th>
                      </tr>
                    </thead>
                    <tbody>
                      {monthlyReturns.map((m) => (
                        <tr key={m.month} className="border-t border-line/70">
                          <td className="px-3 py-2 font-mono text-ink">{m.month}</td>
                          <td className={`px-3 py-2 text-right font-semibold ${changeTone(m.portfolio_return)}`}>{formatFixedPercent(m.portfolio_return)}</td>
                          <td className={`px-3 py-2 text-right ${changeTone(m.benchmark_return)}`}>{formatFixedPercent(m.benchmark_return)}</td>
                          <td className={`px-3 py-2 text-right font-semibold ${changeTone(m.excess_return)}`}>{formatFixedPercent(m.excess_return)}</td>
                          <td className={`px-3 py-2 text-right ${changeTone(m.pnl)}`}>{formatSignedMoney(m.pnl)}</td>
                          <td className="px-3 py-2 text-right text-muted">{m.trade_count}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>
        )}

        {subTab === 'attribution' && (
          <div className="grid gap-4 p-4 lg:grid-cols-2">
            <div className="overflow-hidden rounded-lg border border-line">
              <div className="flex items-center gap-1.5 border-b border-line bg-surface/60 px-3 py-2 text-xs font-semibold text-ink">
                <Layers3 size={13} aria-hidden="true" />个股盈亏贡献
              </div>
              {symbolAttribution.length === 0 ? (
                <div className="p-4 text-center text-xs text-muted">暂无个股归因数据。</div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs tabular-nums">
                    <thead className="bg-surface text-muted">
                      <tr>
                        <th className="px-3 py-2">标的</th>
                        <th className="px-3 py-2 text-right">笔数</th>
                        <th className="px-3 py-2 text-right">胜率</th>
                        <th className="px-3 py-2 text-right">总盈亏</th>
                      </tr>
                    </thead>
                    <tbody>
                      {symbolAttribution.map((s) => (
                        <tr key={s.ts_code} className="border-t border-line/70">
                          <td className="whitespace-nowrap px-3 py-2">
                            <span className="font-medium text-ink">{s.name ?? s.ts_code}</span>
                            {s.name && <span className="ml-1.5 font-mono text-muted">{s.ts_code}</span>}
                          </td>
                          <td className="px-3 py-2 text-right text-muted">{s.trade_count}</td>
                          <td className="px-3 py-2 text-right text-ink">{formatFixedRatePercent(s.win_rate)}</td>
                          <td className={`px-3 py-2 text-right font-semibold ${changeTone(s.total_pnl)}`}>{formatSignedMoney(s.total_pnl)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
            <div className="overflow-hidden rounded-lg border border-line">
              <div className="flex items-center gap-1.5 border-b border-line bg-surface/60 px-3 py-2 text-xs font-semibold text-ink">
                <BarChart3 size={13} aria-hidden="true" />入场市场状态表现
              </div>
              {regimeAttribution.length === 0 ? (
                <div className="p-4 text-center text-xs text-muted">暂无市场状态归因数据。</div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs tabular-nums">
                    <thead className="bg-surface text-muted">
                      <tr>
                        <th className="px-3 py-2">入场状态</th>
                        <th className="px-3 py-2 text-right">笔数</th>
                        <th className="px-3 py-2 text-right">胜率</th>
                        <th className="px-3 py-2 text-right">均收益</th>
                        <th className="px-3 py-2 text-right">总盈亏</th>
                      </tr>
                    </thead>
                    <tbody>
                      {regimeAttribution.map((r) => (
                        <tr key={r.regime} className="border-t border-line/70">
                          <td className="whitespace-nowrap px-3 py-2 text-ink">{r.regime === 'UNKNOWN' ? '手动录入/未知' : regimeLabel(r.regime)}</td>
                          <td className="px-3 py-2 text-right text-muted">{r.trade_count}</td>
                          <td className="px-3 py-2 text-right text-ink">{formatFixedRatePercent(r.win_rate)}</td>
                          <td className={`px-3 py-2 text-right ${changeTone(r.avg_return_pct)}`}>{formatFixedPercent(r.avg_return_pct)}</td>
                          <td className={`px-3 py-2 text-right font-semibold ${changeTone(r.total_pnl)}`}>{formatSignedMoney(r.total_pnl)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
