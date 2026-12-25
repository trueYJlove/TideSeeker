import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, ArrowDownUp, BarChart3, ChevronDown, ChevronLeft, ChevronRight, CircleHelp, Play, RefreshCw, RotateCw, Search, Settings2, Table2, WalletCards } from 'lucide-react';
import type { components } from '../../../shared/api-types';
import type { ApiError } from '../../../shared/ipc-contract';
import { changeTone, formatDateRange, formatFixedNumber, formatFixedPercent, formatFixedRatePercent, formatNullableNumber, formatPercent, formatRatePercent } from '../../../shared/formatters';
import { blockedReasonLabel, factorLabel, formatDiagnosticWarningMessage, regimeLabel, tradeReasonLabel } from '../../../shared/labels';
import type { EChartsOption } from 'echarts';
import { ApiRequestError, requireApiData, requireDeletion } from '../../lib/api-client';
import { archiveError } from '../../lib/archive-error';
import { jobStore, useJobStore } from '../../lib/job-store';
import { useECharts } from '../../lib/useECharts';
import { escapeHtml, getChartPalette } from '../../lib/chart-theme';
import { useTheme } from '../../lib/theme';
import { DEFAULT_HISTORY_VIEW, type BacktestHistoryView, type StockContext } from '../../lib/navigation';
import { StockPicker } from '../../components/StockPicker';
import { STOCK_CODE, stockQuery } from '../../lib/stock-search';
import { ErrorBanner } from '../../components/ErrorBanner';
import { RegimeLegend } from '../../components/RegimeLegend';
import { useConfirmation } from '../../components/ConfirmationDialog';
import { detailQuery, navQuery, quantilesQuery, tradesQuery } from './report-queries';
import { ReportWorkspace } from './ReportWorkspace';
import { buildNavChartOption, chartHasFiniteNav } from './chart-utils';
import { animateNavEntry, animateQuantileEntry, QUANTILE_PLOT_LAYER } from './plot-entry';

type BacktestRequest = components['schemas']['BacktestRequest'];
type PortfolioSettings = components['schemas']['PortfolioSettingsRequest'];
type RunSummary = components['schemas']['BacktestRunSummary'];
type BacktestDetail = components['schemas']['BacktestDetailResponse'];
type ReportSnapshot = {
  detail: BacktestDetail;
  nav: components['schemas']['BacktestNavResponse'];
  summary: RunSummary | undefined;
};
type QuantileRow = components['schemas']['BacktestQuantileRow'];
type BacktestTrade = components['schemas']['BacktestTrade'];
type Audit = BacktestDetail['audit'];
type NumberSetting = 'initial_cash' | 'rebalance_period_days' | 'slippage_bps' | 'commission_rate' | 'stamp_duty_rate' | 'minimum_commission' | 'delist_haircut';
type BooleanSetting = 'rebalance_on_regime_change' | 'lot_size_100';

const NUMBER_SETTINGS: Array<{ key: NumberSetting; label: string; step?: string }> = [
  { key: 'initial_cash', label: '初始资金（元）', step: '1000' },
  { key: 'rebalance_period_days', label: '调仓间隔（日）', step: '1' },
  { key: 'slippage_bps', label: '滑点（基点）', step: '1' },
  { key: 'commission_rate', label: '佣金率', step: '0.00001' },
  { key: 'stamp_duty_rate', label: '印花税率', step: '0.00001' },
  { key: 'minimum_commission', label: '最低佣金（元）', step: '0.01' },
  { key: 'delist_haircut', label: '退市折价', step: '0.01' },
];
const BOOLEAN_SETTINGS: Array<{ key: BooleanSetting; label: string }> = [
  { key: 'rebalance_on_regime_change', label: '状态切换时调仓' },
  { key: 'lot_size_100', label: '按 100 股整手买入' },
];
const PAGE_SIZE = 10;
const MF_FOCUS_V3 = 'a_share_mf_focus_v3';
const ST_FOCUS_V2 = 'a_share_st_focus_v2';
const ETF_RP_V1 = 'cross_asset_etf_rp_v1';
const DIAGNOSTIC_LABELS: Record<string, string> = {
  FACTOR_UNAVAILABLE: '因子失效',
  FACTOR_WARMUP: '预热不足',
  EMPTY_FACTOR_UNIVERSE: '股票池为空',
};
const EMPTY_QUANTILES: QuantileRow[] = [];
const EMPTY_RUNS: RunSummary[] = [];
const EMPTY_NAV: components['schemas']['BacktestNavPoint'][] = [];

function auditNumber(audit: Audit | undefined, key: string): number | null {
  const value = audit?.[key];
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function errorFrom(value: unknown) {
  return value instanceof ApiRequestError ? value.apiError : null;
}

function reportError(error: unknown): ApiError | null {
  if (!error) return null;
  return errorFrom(error) ?? { code: 'API_ERROR', message: '无法读取回测数据，请稍后重试。', details: null };
}

function artifactMissing(value: unknown): boolean {
  return errorFrom(value)?.code === 'ARTIFACT_MISSING';
}

function runIdFromResult(value: unknown): string | null {
  if (!value || typeof value !== 'object' || !('run_id' in value)) return null;
  const runId = (value as { run_id?: unknown }).run_id;
  return typeof runId === 'string' && runId.length > 0 ? runId : null;
}

function runStrategyLabel(run: Pick<RunSummary, 'strategy_id' | 'strategy_version'>): string {
  const id = run.strategy_id ?? '未知策略';
  return run.strategy_version ? `${id} · ${run.strategy_version}` : id;
}

function displayDateTime(value: string | null): string {
  if (!value) return '—';
  const parsed = new Date(value);
  if (!Number.isFinite(parsed.getTime())) return value;
  return new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'short' }).format(parsed);
}

function fractionCoverage(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function SettingsFields({
  interval,
  groups,
  setGroups,
  numbers,
  booleans,
  setNumber,
  setBoolean,
}: {
  interval: number;
  groups: 5 | 10;
  setGroups: (value: 5 | 10) => void;
  numbers: Record<NumberSetting, string>;
  booleans: Record<BooleanSetting, '' | 'true' | 'false'>;
  setNumber: (key: NumberSetting, value: string) => void;
  setBoolean: (key: BooleanSetting, value: '' | 'true' | 'false') => void;
}) {
  return (
    <div className="mt-3 grid grid-cols-2 gap-2.5 border-t border-line pt-3">
      <label className="field-label">分层组数
        <select className="field-input" value={groups} onChange={(event) => setGroups(Number(event.target.value) as 5 | 10)}><option value={5}>5 组</option><option value={10}>10 组</option></select>
      </label>
      {NUMBER_SETTINGS.map((item) => (
        <label className="field-label" key={item.key}>
          {item.label}
          <input className="field-input" type="number" step={item.step ?? 'any'} value={numbers[item.key]} placeholder={item.key === 'rebalance_period_days' ? `默认 ${interval} 日` : undefined} onChange={(event) => setNumber(item.key, event.target.value)} />
        </label>
      ))}
      {BOOLEAN_SETTINGS.map((item) => (
        <label className="field-label" key={item.key}>
          {item.label}
          <select className="field-input" value={booleans[item.key]} onChange={(event) => setBoolean(item.key, event.target.value as '' | 'true' | 'false')}>
            <option value="">使用引擎默认值</option>
            <option value="true">开启</option>
            <option value="false">关闭</option>
          </select>
        </label>
      ))}
    </div>
  );
}

function MetricCard({ label, value, tone, prominent = false }: { label: string; value: string; tone?: string; prominent?: boolean }) {
  return (
    <div className="kpi-cell">
      <div className="text-xs font-medium text-muted">{label}</div>
      <div className={`${prominent ? 'kpi-value' : 'mt-1.5 text-lg font-semibold tracking-tight tabular-nums'} [overflow-wrap:anywhere] ${tone ?? 'text-ink'}`}>{value}</div>
    </div>
  );
}

function LoadingPanel({ label }: { label: string }) {
  return <div className="flex min-h-32 items-center justify-center rounded-xl border border-dashed border-line bg-panel text-sm text-muted">{label}</div>;
}

function EntryAttribution({ audit }: { audit: Audit }) {
  const data = audit.entry_regime_attribution;
  if (!data || typeof data !== 'object' || Array.isArray(data)) return null;
  const rows = Object.entries(data as Record<string, unknown>).flatMap(([regime, value]) => {
    if (!value || typeof value !== 'object') return [];
    const item = value as Audit;
    const pnl = auditNumber(item, 'realized_pnl');
    return pnl === null ? [] : [{ regime, pnl, closed: auditNumber(item, 'closed'), open: auditNumber(item, 'open') }];
  }).sort((a, b) => a.pnl - b.pnl);
  if (!rows.length) return null;
  return (
    <section className="border-t border-line px-5 py-4" aria-label="买入状态归因">
      <h4 className="text-sm font-semibold text-ink">按买入时的市场状态归因</h4>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full whitespace-nowrap text-right text-xs tabular-nums">
          <thead className="text-muted"><tr><th className="pb-2 text-left">市场状态</th><th>已平仓</th><th>未平仓</th><th>净盈亏（元）</th></tr></thead>
          <tbody>{rows.map(({ regime, pnl, closed, open }) => (
            <tr key={regime} className="border-t border-line/70">
              <th scope="row" className="py-2 text-left font-medium">{regimeLabel(regime)}</th>
              <td>{formatNullableNumber(closed, 0)}</td><td>{formatNullableNumber(open, 0)}</td>
              <td className={changeTone(pnl)}>{pnl > 0 ? '+' : ''}{formatNullableNumber(pnl)}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      <p className="mt-2 text-xs leading-5 text-muted">仅统计已平仓交易，已计入买卖费用和滑点。未平仓持仓的盈亏计入净值。</p>
    </section>
  );
}

function CoverageTable({ audit }: { audit: Audit }) {
  const coverage = audit.factor_coverage_summary;
  if (!coverage || typeof coverage !== 'object' || Array.isArray(coverage)) {
    return <p className="mt-3 text-xs text-muted">当前产物未提供因子覆盖率明细。</p>;
  }
  const entries = Object.entries(coverage as Record<string, unknown>);
  if (entries.length === 0) return <p className="mt-3 text-xs text-muted">当前策略没有覆盖率记录。</p>;
  return (
    <div className="mt-3 overflow-x-auto">
      <table className="w-full text-left text-xs tabular-nums">
        <thead className="text-xs font-medium text-muted"><tr><th className="pb-2">因子</th><th className="pb-2 text-right">平均覆盖率</th><th className="pb-2 text-right">最低覆盖率</th><th className="pb-2 text-right">样本日</th></tr></thead>
        <tbody>
          {entries.map(([factor, raw]) => {
            const item = raw && typeof raw === 'object' ? raw as Record<string, unknown> : {};
            const label = factorLabel(factor);
            return <tr className="border-t border-line/70" key={factor}>
              <td className="py-2">
                <div className="font-medium text-ink">{label}</div>
                {label !== factor && <div className="font-mono text-xs text-muted">{factor}</div>}
              </td>
              <td className="py-2 text-right">{formatRatePercent(fractionCoverage(item.average))}</td>
              <td className="py-2 text-right">{formatRatePercent(fractionCoverage(item.minimum))}</td>
              <td className="py-2 text-right">{formatNullableNumber(typeof item.sample_days === 'number' ? item.sample_days : null, 0)}</td>
            </tr>;
          })}
        </tbody>
      </table>
    </div>
  );
}

// Retain only the height, never a previous filter's values or clickable rows.
function usePanelHeight(loading: boolean) {
  const panel = useRef<HTMLElement>(null);
  const height = useRef(0);
  useLayoutEffect(() => {
    const node = panel.current;
    if (!node) return;
    node.style.minHeight = loading && height.current ? `${height.current}px` : '';
    if (!loading) height.current = node.offsetHeight;
  }, [loading]);
  return panel;
}

function QuantilePanel({ runId, onArtifactMissing }: { runId: string; onArtifactMissing: () => void }) {
  const { resolved } = useTheme();
  const palette = getChartPalette(resolved);
  const [universe, setUniverse] = useState<'tradable' | 'theoretical'>('tradable');
  const [scope, setScope] = useState<'ALL' | 'REGIME' | 'YEAR'>('ALL');
  const [segment, setSegment] = useState('');
  const [horizon, setHorizon] = useState<3 | 5 | 10 | 20>(5);
  const query = useQuery(quantilesQuery(runId, universe, scope, horizon));
  const panel = usePanelHeight(query.isLoading);
  useEffect(() => {
    if (artifactMissing(query.error)) onArtifactMissing();
  }, [onArtifactMissing, query.error]);
  const items = query.data?.items ?? EMPTY_QUANTILES;
  const segments = useMemo(() => [...new Set(items.map((item) => item.segment).filter(Boolean))].sort((left, right) => left.localeCompare(right, 'zh-CN')), [items]);
  // Q1 and IC from different years/regimes do not form an aggregate.
  const selectedSegment = segments.includes(segment) ? segment : '';
  const needsSegment = segments.length > 1 && !selectedSegment;
  const ordered = useMemo(() => needsSegment ? [] : items
    .filter((item) => !selectedSegment || item.segment === selectedSegment)
    .sort((left, right) => left.quantile - right.quantile), [items, needsSegment, selectedSegment]);
  const summary = ordered.find((item) => item.rank_ic !== null && item.rank_ic !== undefined) ?? ordered[0];
  const chartOption = useMemo<EChartsOption | null>(() => {
    if (ordered.length === 0) return null;
    const maxAbsExcess = Math.max(0, ...ordered.map((row) => Math.abs(row.mean_excess_return ?? 0)));
    const axisDigits = maxAbsExcess > 0 && maxAbsExcess < 0.01 ? 2 : 1;
    return {
      animation: false,
      grid: { left: 58, right: 20, top: 20, bottom: 34 },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        backgroundColor: palette.tooltipBg,
        borderColor: palette.tooltipBorder,
        textStyle: { color: palette.tooltipText, fontSize: 12 },
        extraCssText: `box-shadow: ${palette.tooltipShadow};`,
        formatter: (input: unknown) => {
          const params = Array.isArray(input) ? input as Array<{ axisValue?: unknown; value?: unknown; data?: unknown }> : [];
          const first = params[0];
          const candidate = first?.value ?? (typeof first?.data === 'object' && first.data !== null && 'value' in first.data ? (first.data as { value?: unknown }).value : first?.data);
          const raw = typeof candidate === 'number' && Number.isFinite(candidate) ? candidate : null;
          return `${escapeHtml(first?.axisValue ?? '')}<br/>超额收益：${formatPercent(raw)}`;
        },
      },
      xAxis: { type: 'category', data: ordered.map((row) => `Q${row.quantile}`), axisLine: { lineStyle: { color: palette.axisLine } }, axisLabel: { color: palette.axisLabel } },
      yAxis: {
        type: 'value',
        axisLabel: {
          color: palette.axisLabel,
          formatter: (value: number) => (value === 0 ? '0%' : `${formatFixedNumber(value * 100, axisDigits)}%`),
        },
        splitLine: { lineStyle: { color: palette.splitLine } },
      },
      series: [{
        id: 'quantile-excess',
        name: '超额收益', type: 'bar', barMaxWidth: 42, zlevel: QUANTILE_PLOT_LAYER,
        data: ordered.map((row) => {
          const val = typeof row.mean_excess_return === 'number' && Number.isFinite(row.mean_excess_return) ? row.mean_excess_return : null;
          return {
            value: val,
            itemStyle: {
              color: (val ?? 0) >= 0 ? palette.rise : palette.fall,
              borderRadius: (val ?? 0) >= 0 ? [4, 4, 0, 0] : [0, 0, 4, 4],
            },
          };
        }),
        markLine: {
          zlevel: 0,
          silent: true,
          symbol: 'none',
          label: { show: false },
          lineStyle: { color: palette.zeroLine, type: 'dashed' },
          data: [{ yAxis: 0 }],
        },
      }],
    };
  }, [ordered, palette]);
  const drawing = useMemo(() => JSON.stringify(ordered.map((row) => [
    row.quantile, row.mean_excess_return,
  ])), [ordered]);
  const chartRef = useECharts(chartOption, {
    synchronous: true,
    entry: { run: runId, drawing, animate: animateQuantileEntry },
  });

  useEffect(() => setSegment(''), [runId, scope]);

  return (
    <section ref={panel} aria-busy={query.isLoading} className="panel-surface overflow-hidden" aria-labelledby="quantile-title">
      <div className="panel-header">
        <div>
          <div className="flex items-center gap-2">
            <BarChart3 size={16} strokeWidth={1.6} className="text-muted" aria-hidden="true" />
            <h3 className="text-base font-semibold text-ink" id="quantile-title">分层统计与风格分拆</h3>
          </div>
          <p className="mt-0.5 text-xs text-muted">按回测产物展示截面分组收益与 Rank IC</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <select aria-label="分层股票池" className="field-input !min-h-9 !w-auto !py-1 text-xs" value={universe} onChange={(event) => setUniverse(event.target.value as 'tradable' | 'theoretical')}><option value="tradable">可交易股票池</option><option value="theoretical">理论股票池</option></select>
          <select aria-label="分层范围" className="field-input !min-h-9 !w-auto !py-1 text-xs" value={scope} onChange={(event) => setScope(event.target.value as 'ALL' | 'REGIME' | 'YEAR')}><option value="ALL">全区间</option><option value="REGIME">市场状态</option><option value="YEAR">按年份</option></select>
          <select aria-label="分层区段" className="field-input !min-h-9 !w-auto !py-1 text-xs" value={selectedSegment} onChange={(event) => setSegment(event.target.value)}><option value="">{segments.length > 1 ? '请选择区段' : '全部区段'}</option>{segments.map((item) => <option value={item} key={item}>{item}</option>)}</select>
          <select aria-label="预测周期" className="field-input !min-h-9 !w-auto !py-1 text-xs" value={horizon} onChange={(event) => setHorizon(Number(event.target.value) as 3 | 5 | 10 | 20)}>{[3, 5, 10, 20].map((days) => <option value={days} key={days}>{days} 日</option>)}</select>
        </div>
      </div>
      {query.isLoading ? <div className="p-5"><LoadingPanel label="读取分层数据…" /></div> : query.error ? <div className="p-5"><ErrorBanner error={errorFrom(query.error)} /></div> : ordered.length === 0 ? <div className="px-5 py-10 text-center text-sm text-muted">{needsSegment ? '请选择一个区段，查看该区段的分位组收益与 Rank IC。' : '该筛选条件下没有分层记录'}</div> : (
        <>
          <div className="grid grid-cols-3 gap-px border-b border-line bg-line">
            <MetricCard label="Rank IC" value={formatFixedNumber(summary?.rank_ic, 4)} tone={changeTone(summary?.rank_ic)} />
            <MetricCard label="ICIR" value={formatFixedNumber(summary?.icir, 3)} tone={changeTone(summary?.icir)} />
            <MetricCard label="单调性" value={formatFixedNumber(summary?.monotonicity, 3)} tone={changeTone(summary?.monotonicity)} />
          </div>
          <div className="px-5 pt-4">
            <div className="h-[clamp(190px,21vh,300px)] w-full" ref={chartRef} role="img" aria-label="分位组超额收益柱状图" />
          </div>
          <div className="mt-3 overflow-x-auto border-t border-line">
            <table className="w-full text-left text-xs tabular-nums">
              <thead className="bg-surface text-xs font-medium text-muted"><tr><th className="whitespace-nowrap px-4 py-2.5">分位组</th><th className="whitespace-nowrap px-3 py-2.5 text-right">样本数</th><th className="whitespace-nowrap px-3 py-2.5 text-right">平均收益</th><th className="whitespace-nowrap px-3 py-2.5 text-right">超额收益</th><th className="whitespace-nowrap px-3 py-2.5 text-right">胜率</th><th className="whitespace-nowrap px-4 py-2.5 text-right">盈亏比</th></tr></thead>
              <tbody>{ordered.map((row) => <QuantileTableRow key={`${row.universe}-${row.scope}-${row.segment}-${row.horizon}-${row.quantile}`} row={row} />)}</tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

function QuantileTableRow({ row }: { row: QuantileRow }) {
  return <tr className="border-t border-line/70"><td className="whitespace-nowrap px-4 py-2.5 font-semibold">Q{row.quantile}</td><td className="whitespace-nowrap px-3 py-2.5 text-right">{formatNullableNumber(row.observations, 0)}</td><td className={`whitespace-nowrap px-3 py-2.5 text-right ${changeTone(row.mean_return)}`}>{formatFixedPercent(row.mean_return)}</td><td className={`whitespace-nowrap px-3 py-2.5 text-right ${changeTone(row.mean_excess_return)}`}>{formatFixedPercent(row.mean_excess_return)}</td><td className="whitespace-nowrap px-3 py-2.5 text-right">{formatFixedRatePercent(row.win_rate)}</td><td className="whitespace-nowrap px-4 py-2.5 text-right">{formatFixedNumber(row.profit_loss_ratio, 2)}</td></tr>;
}

function TradesPanel({ runId, strategyId, onArtifactMissing, onOpenStock }: {
  runId: string;
  strategyId: string | null;
  onArtifactMissing: () => void;
  onOpenStock?: (context: StockContext) => void;
}) {
  const [codeInput, setCodeInput] = useState('');
  const [code, setCode] = useState('');
  const [side, setSide] = useState<'' | 'BUY' | 'SELL'>('');
  const [reasonInput, setReasonInput] = useState('');
  const [reason, setReason] = useState('');
  const [offset, setOffset] = useState(0);
  useEffect(() => {
    setOffset(0);
  }, [runId]);
  function changeStock(text: string) {
    setCodeInput(text);
    const next = stockQuery(text);
    if (next !== code && (!next || STOCK_CODE.test(next))) {
      setOffset(0);
      setCode(next);
    }
  }
  const query = useQuery(tradesQuery(runId, PAGE_SIZE, code, side, reason, offset));
  const panel = usePanelHeight(query.isLoading);
  useEffect(() => {
    if (artifactMissing(query.error)) onArtifactMissing();
  }, [onArtifactMissing, query.error]);
  const result = query.data;

  return (
    <section ref={panel} aria-busy={query.isLoading} className="panel-surface overflow-hidden" aria-labelledby="trades-title">
      <div className="panel-header">
        <div>
          <div className="flex items-center gap-2">
            <Table2 size={16} strokeWidth={1.6} className="text-muted" aria-hidden="true" />
            <h3 className="text-base font-semibold text-ink" id="trades-title">成交明细</h3>
          </div>
          <p className="mt-0.5 text-xs tabular-nums text-muted">共 {formatNullableNumber(result?.total, 0)} 笔 · 按回测记录顺序</p>
        </div>
        <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => {
          event.preventDefault();
          setOffset(0);
          setReason(reasonInput.trim());
        }}>
          <StockPicker mode="filter" value={codeInput} onChange={changeStock} onSelect={changeStock} disabled={false} />
          <select aria-label="成交方向" className="field-input !min-h-9 !w-auto text-xs" value={side} onChange={(event) => { setOffset(0); setSide(event.target.value as '' | 'BUY' | 'SELL'); }}><option value="">全部方向</option><option value="BUY">买入</option><option value="SELL">卖出</option></select>
          <input className="field-input !min-h-9 !w-32 text-xs" aria-label="成交原因" placeholder="成交原因" value={reasonInput} onChange={(event) => setReasonInput(event.target.value)} />
          <button className="button-secondary button-sm" type="submit" aria-label="筛选成交"><Search size={14} aria-hidden="true" /></button>
        </form>
      </div>
      {stockQuery(codeInput) !== code && (
        <p role="status" className="border-b border-line bg-surface/50 px-5 py-2 text-xs text-muted">当前显示：{code || '全部证券'}。选择候选后应用新筛选。</p>
      )}
      {reasonInput.trim() !== reason && (
        <p role="status" className="border-b border-line bg-surface/50 px-5 py-2 text-xs text-muted">当前原因：{reason || '全部'}。按回车应用新原因。</p>
      )}
      {query.isLoading ? <div className="p-5"><LoadingPanel label="读取成交明细…" /></div> : query.error ? <div className="p-5"><ErrorBanner error={errorFrom(query.error)} /></div> : (
        <>
          <div className="max-h-[clamp(420px,50vh,720px)] overflow-auto">
            <table className="min-w-[740px] w-full text-left text-xs tabular-nums">
              <thead className="sticky top-0 bg-surface text-xs font-medium text-muted"><tr>{(['成交 / 信号日', '标的', '方向 / 原因', '成交 / 开盘价', '成交金额', '交易费用', '现金变动'] as const).map((label, index) => <th className={`px-3 py-2.5 ${index >= 3 ? 'text-right' : ''}`} key={label}>{label}</th>)}</tr></thead>
              <tbody>{(result?.items ?? []).map((trade) => <TradeTableRow key={`${trade.trade_date}-${trade.ts_code}-${trade.side}-${trade.reason}`} trade={trade} strategyId={strategyId} {...(onOpenStock ? { onOpenStock } : {})} />)}</tbody>
            </table>
            {(result?.items.length ?? 0) === 0 && <div className="px-5 py-10 text-center text-sm text-muted">没有符合条件的成交记录</div>}
          </div>
          <div className="border-t border-line px-5 py-2.5">
            <Pagination total={result?.total ?? 0} offset={offset} onChange={setOffset} />
          </div>
        </>
      )}
    </section>
  );
}

function TradeTableRow({ trade, strategyId, onOpenStock }: {
  trade: BacktestTrade;
  strategyId: string | null;
  onOpenStock?: (context: StockContext) => void;
}) {
  const numeric = (value: number | null) => formatFixedNumber(value, 2);
  const totalFee = trade.commission === null && trade.stamp_duty === null
    ? null
    : (trade.commission ?? 0) + (trade.stamp_duty ?? 0);
  return (
    <tr className="border-t border-line/70 hover:bg-surface">
      <td className="whitespace-nowrap px-3 py-2.5">
        <div className="text-ink">{trade.trade_date}</div>
        <div className="mt-0.5 text-muted">信号 {trade.signal_date ?? '—'}</div>
      </td>
      <td className="whitespace-nowrap px-3 py-2.5">
        <button className="cursor-pointer rounded font-mono font-medium text-tide-ink underline-offset-2 hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-tide" type="button" onClick={() => onOpenStock?.({ tsCode: trade.ts_code, ...(strategyId ? { strategyId } : {}), ...(trade.signal_date ? { tradeDate: trade.signal_date } : {}), source: 'backtest', returnTo: 'backtest' })}>{trade.ts_code}</button>
        <div className="mt-0.5 text-ink">{trade.name ?? '—'}</div>
      </td>
      <td className="whitespace-nowrap px-3 py-2.5">
        <div className="flex items-center gap-1.5">
          <span className={`font-semibold ${trade.side === 'BUY' ? 'text-rise' : 'text-fall'}`}>{trade.side === 'BUY' ? '买入' : '卖出'}</span>
          {trade.rank_no !== null && <span className="text-muted">#{formatNullableNumber(trade.rank_no, 0)}</span>}
        </div>
        <div className="mt-0.5 text-muted" title={trade.reason}>{tradeReasonLabel(trade.reason)}</div>
      </td>
      <td className="whitespace-nowrap px-3 py-2.5 text-right">
        <div className="text-ink">{numeric(trade.fill_price)}</div>
        <div className="mt-0.5 text-muted">开 {numeric(trade.raw_open)}</div>
      </td>
      <td className="whitespace-nowrap px-3 py-2.5 text-right text-ink">{numeric(trade.gross_value)}</td>
      <td className="whitespace-nowrap px-3 py-2.5 text-right">
        <div className="text-ink">{numeric(totalFee)}</div>
        <div className="mt-0.5 text-muted">佣 {numeric(trade.commission)} · 税 {numeric(trade.stamp_duty)}</div>
      </td>
      <td className={`whitespace-nowrap px-3 py-2.5 text-right font-medium ${changeTone(trade.cash_change)}`}>{numeric(trade.cash_change)}</td>
    </tr>
  );
}

function Pagination({ total, offset, onChange }: { total: number; offset: number; onChange: (value: number) => void }) {
  const start = total === 0 ? 0 : offset + 1;
  const end = Math.min(offset + PAGE_SIZE, total);
  return <div className="flex items-center justify-between text-xs tabular-nums text-muted"><span>{formatNullableNumber(start, 0)}–{formatNullableNumber(end, 0)} / {formatNullableNumber(total, 0)}</span><div className="flex gap-1"><button className="icon-button" type="button" aria-label="上一页" disabled={offset <= 0} onClick={() => onChange(Math.max(0, offset - PAGE_SIZE))}><ChevronLeft size={16} /></button><button className="icon-button" type="button" aria-label="下一页" disabled={offset + PAGE_SIZE >= total} onClick={() => onChange(offset + PAGE_SIZE)}><ChevronRight size={16} /></button></div></div>;
}

export function BacktestLabPage({
  historyView: controlledView,
  onHistoryViewChange,
  selectedRunId: controlledSelectedRunId,
  onSelectedRunIdChange,
  onOpenStock,
  backtestPreset,
  onConsumeBacktestPreset,
}: {
  historyView?: BacktestHistoryView;
  onHistoryViewChange?: (view: BacktestHistoryView) => void;
  selectedRunId?: string | null;
  onSelectedRunIdChange?: (runId: string | null) => void;
  onOpenStock?: (context: StockContext) => void;
  backtestPreset?: { strategyId: string; startDate?: string; endDate?: string; initialCash?: number } | null;
  onConsumeBacktestPreset?: () => void;
} = {}) {
  const { engine, jobs } = useJobStore();
  const { resolved } = useTheme();
  const queryClient = useQueryClient();
  const ready = engine.status === 'READY';
  const [strategyId, setStrategyId] = useState(backtestPreset?.strategyId ?? MF_FOCUS_V3);
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [groups, setGroups] = useState<5 | 10>(5);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<ApiError | null>(null);
  const [numbers, setNumbers] = useState<Record<NumberSetting, string>>({
    initial_cash: '', rebalance_period_days: '', slippage_bps: '', commission_rate: '',
    stamp_duty_rate: '', minimum_commission: '', delist_haircut: '',
  });
  const [booleans, setBooleans] = useState<Record<BooleanSetting, '' | 'true' | 'false'>>({ rebalance_on_regime_change: '', lot_size_100: '' });
  const [localView, setLocalView] = useState(DEFAULT_HISTORY_VIEW);
  const { filter: historyStrategy, offset: historyOffset, archived } = controlledView ?? localView;
  const setHistoryView = onHistoryViewChange ?? setLocalView;
  const { confirmation, requestConfirmation } = useConfirmation();
  const [checked, setChecked] = useState<RunSummary[]>([]);
  const [moving, setMoving] = useState(false);
  const [departing, setDeparting] = useState<{ id: string; purged: boolean } | null>(null);
  const [moveError, setMoveError] = useState<ApiError | null>(null);
  const [moveStatus, setMoveStatus] = useState('');
  const [localSelectedRunId, setLocalSelectedRunId] = useState<string | null>(null);
  const selectedRunId = controlledSelectedRunId === undefined ? localSelectedRunId : controlledSelectedRunId;
  const setSelectedRunId = useCallback((runId: string | null) => {
    if (controlledSelectedRunId === undefined) setLocalSelectedRunId(runId);
    onSelectedRunIdChange?.(runId);
  }, [controlledSelectedRunId, onSelectedRunIdChange]);
  const [trackedBacktestJobId, setTrackedBacktestJobId] = useState<string | null>(null);
  const [benchmark, setBenchmark] = useState<'000300.SH' | '000985.CSI'>('000300.SH');
  const didPrefillDates = useRef(false);
  const activeJob = jobs.find((job) => job.jobId === trackedBacktestJobId) ?? null;
  const [artifactMissingRunId, setArtifactMissingRunId] = useState<string | null>(null);

  const system = useQuery({ queryKey: ['system-status'], queryFn: () => requireApiData(window.tideseeker.api.getSystemStatus()), enabled: ready, retry: false });
  const strategies = useQuery({ queryKey: ['strategies'], queryFn: () => requireApiData(window.tideseeker.api.listStrategies()), enabled: ready, retry: false });
  const strategyItems = strategies.data?.items ?? [];
  const isMfFocus = strategyId === MF_FOCUS_V3;
  const isStFocus = strategyId === ST_FOCUS_V2;
  const isEtfRp = strategyId === ETF_RP_V1;
  const coverage = useQuery({
    queryKey: ['data-coverage'],
    queryFn: () => requireApiData(window.tideseeker.api.getDataCoverage()),
    enabled: ready && (isMfFocus || isStFocus),
    staleTime: 30_000,
    retry: false,
  });
  const noReports = coverage.data?.financial_pit?.covered_sessions === 0;
  const defaultInterval = isMfFocus || isEtfRp ? 20 : 5;
  const archivedStrategies = useQuery({
    queryKey: ['strategies', 'archived'],
    queryFn: () => requireApiData(window.tideseeker.api.listStrategies({ archived: true })),
    enabled: ready,
    retry: false,
  });
  const historyStrategies = [...strategyItems, ...(archivedStrategies.data?.items ?? []).filter((item) => item.archived_at)];
  const canRun = strategyItems.some((item) => item.id === strategyId && item.is_active);

  useEffect(() => {
    if (!backtestPreset) return;
    setStrategyId(backtestPreset.strategyId);
    if (backtestPreset.startDate) {
      didPrefillDates.current = true;
      setStart(backtestPreset.startDate);
    }
    if (backtestPreset.endDate) {
      didPrefillDates.current = true;
      setEnd(backtestPreset.endDate);
    }
    if (typeof backtestPreset.initialCash === 'number' && Number.isFinite(backtestPreset.initialCash) && backtestPreset.initialCash > 0) {
      setNumbers((prev) => ({ ...prev, initial_cash: String(Math.round(backtestPreset.initialCash!)) }));
    }
    onConsumeBacktestPreset?.();
  }, [backtestPreset, onConsumeBacktestPreset]);

  useEffect(() => {
    if (didPrefillDates.current || !system.data?.market_date_bounds) return;
    didPrefillDates.current = true;
    setStart((current) => current || system.data?.market_date_bounds?.start || '');
    setEnd((current) => current || system.data?.market_date_bounds?.end || '');
  }, [system.data?.market_date_bounds]);

  const history = useQuery({
    queryKey: ['backtests', historyStrategy, historyOffset, archived],
    queryFn: () => requireApiData(window.tideseeker.api.listBacktests({ limit: PAGE_SIZE, offset: historyOffset, ...(archived ? { archived: true } : {}), ...(historyStrategy ? { strategy_id: historyStrategy } : {}) })),
    enabled: ready,
    retry: false,
  });
  const runs = history.data?.items ?? EMPTY_RUNS;
  const switching = departing?.id === selectedRunId;
  const selectedSummary = runs.find((item) => item.run_id === selectedRunId);
  // Keep the old report mounted but inert while its replacement loads. A null
  // selection or a short loading card would clamp the outer scroll container.
  const nextId = ready && switching && !moving && !history.isFetching && !history.isError
    ? runs.find((run) => run.run_id !== departing.id)?.run_id : undefined;
  const replacement = nextId ? [
    detailQuery(nextId), navQuery(nextId, benchmark),
    quantilesQuery(nextId), tradesQuery(nextId, PAGE_SIZE),
  ] : [];
  const pendingReport = useQueries({ queries: replacement }).some((query) => query.isLoading);

  // Removing an observed query immediately would make it request the deleted
  // files again. Release the cache only after the report detaches (or we leave).
  useEffect(() => () => {
    if (departing?.purged) queryClient.removeQueries({ queryKey: ['backtest', departing.id] });
  }, [departing, queryClient]);

  useEffect(() => {
    if (departing && !switching) setDeparting(null);
  }, [departing, switching]);

  // Previewing a run never implies consent to remove it, even on an auto-selected page.
  const checkable = runs.filter((run) => archived && run.archived_at);
  const checkedRuns = checkable.filter((run) => checked.some((item) =>
    item.run_id === run.run_id && item.record_revision === run.record_revision));
  const allChecked = checkable.length > 0 && checkedRuns.length === checkable.length;

  const changeHistory = (offset: number, strategy: string, showArchived: boolean) => {
    setChecked([]);
    setHistoryView({ filter: strategy, offset, archived: showArchived });
    setMoveStatus('');
    setMoveError(null);
  };

  useEffect(() => {
    if (history.isFetching || moving) return;
    if (!ready || !history.data || history.isError) {
      if (switching && (!ready || history.isError)) setSelectedRunId(null);
      return;
    }
    // A removal or a different window can eliminate the last page.
    const last = Math.max(0, Math.ceil(history.data.total / PAGE_SIZE) - 1) * PAGE_SIZE;
    if (historyOffset > last) {
      setChecked([]);
      setHistoryView({ filter: historyStrategy, offset: last, archived });
      if (!switching) setSelectedRunId(null);
    } else if (switching) {
      if (!pendingReport) setSelectedRunId(nextId ?? null);
    } else if (!selectedSummary && (selectedRunId || runs[0])) {
      setSelectedRunId(runs[0]?.run_id ?? null);
    }
  }, [ready, history.data, history.isFetching, history.isError, historyOffset, moving, switching, pendingReport, nextId, runs, selectedRunId, selectedSummary, setSelectedRunId, setHistoryView, historyStrategy, archived]);

  const moveRun = async (run: RunSummary) => {
    if (moving || !ready || history.isFetching) return;
    setMoving(true);
    setMoveError(null);
    setMoveStatus('');
    try {
      await requireApiData(window.tideseeker.api.setBacktestArchive(run.run_id, {
        archived: !archived, expected_revision: run.record_revision ?? 0,
      }));
      setChecked([]);
      setDeparting({ id: run.run_id, purged: false });
      setMoveStatus(archived ? '已恢复到历史运行。' : '已移入回收站，回测文件仍保留。');
    } catch (error) {
      setMoveError(archiveError(error));
    } finally {
      await queryClient.invalidateQueries({ queryKey: ['backtests'] });
      setMoving(false);
    }
  };

  const requestMove = (run: RunSummary) => {
    if (archived) return void moveRun(run);
    requestConfirmation({
      title: '将回测移入回收站？',
      subject: <RunSubject run={run} />,
      description: '本地回测文件将保留，可从回收站恢复。',
      confirmLabel: '移入回收站',
      onConfirm: () => moveRun(run),
    });
  };

  const purgeRuns = async (targets: RunSummary[]) => {
    if (!ready || moving || !archived || !targets.length) return;
    setMoving(true);
    setMoveError(null);
    setMoveStatus('');
    let removed = 0;
    try {
      // At most one visible page. Stop on the first conflict or unconfirmed response.
      for (const run of targets) {
        await requireDeletion(run.run_id, window.tideseeker.api.deleteBacktest(run.run_id, {
          expected_revision: run.record_revision ?? 0,
        }));
        removed++;
        if (run.run_id === selectedRunId) setDeparting({ id: run.run_id, purged: true });
        else queryClient.removeQueries({ queryKey: ['backtest', run.run_id] });
      }
      setMoveStatus(`已永久删除 ${removed} 条回测记录。`);
    } catch (error) {
      const problem = archiveError(error);
      const failed = targets[removed];
      if (failed) void queryClient.invalidateQueries({ queryKey: ['backtest', failed.run_id] });
      const progress = targets.length > 1 ? `确认已删除 ${removed}/${targets.length} 条，已停止批处理。` : '';
      const label = failed ? `${runStrategyLabel(failed)} · ${failed.run_id.slice(0, 8)}：` : '';
      setMoveError({ ...problem, message: progress + label + problem.message });
    } finally {
      setChecked([]);
      await queryClient.invalidateQueries({ queryKey: ['backtests'] });
      setMoving(false);
    }
  };

  const requestPurge = () => {
    if (!checkedRuns.length) return;
    requestConfirmation({
      title: `永久删除 ${checkedRuns.length} 条回测记录？`,
      subject: <ul className="max-h-[40vh] divide-y divide-line overflow-y-auto" tabIndex={checkedRuns.length > 1 ? 0 : undefined} aria-label="将要永久删除的回测">
        {checkedRuns.map((run) => <li className="py-1" key={run.run_id}><RunSubject run={run} /></li>)}
      </ul>,
      description: '将一并删除这些回测的本地净值、分层统计、模拟成交和审计摘要，无法恢复。策略、行情及人工交易记录不受影响。',
      destructive: true,
      confirmLabel: '永久删除',
      onConfirm: () => purgeRuns(checkedRuns),
    });
  };

  useEffect(() => {
    if (!activeJob || activeJob.status !== 'SUCCEEDED') return;
    const runId = runIdFromResult(activeJob.result);
    if (runId) {
      setChecked([]);
      setHistoryView(DEFAULT_HISTORY_VIEW);
      setSelectedRunId(runId);
      setTrackedBacktestJobId(null);
      void queryClient.invalidateQueries({ queryKey: ['backtests'] });
    }
  }, [activeJob, queryClient, setSelectedRunId, setHistoryView]);

  const showReport = ready && Boolean(selectedRunId) && !switching;
  const detailQueryResult = useQuery({ ...detailQuery(selectedRunId ?? ''), enabled: showReport });
  const navQueryResult = useQuery({ ...navQuery(selectedRunId ?? '', benchmark), enabled: showReport });
  const currentArtifactMissing = Boolean(selectedRunId)
    && (artifactMissingRunId === selectedRunId || artifactMissing(detailQueryResult.error) || artifactMissing(navQueryResult.error));

  // Two independent placeholders can combine B's KPIs with A's chart (or vice
  // versa). Only a complete, validated pair may become a future preview.
  const [lastReport, setLastReport] = useState<ReportSnapshot>();
  const usable = ready && Boolean(selectedRunId) && !currentArtifactMissing && !detailQueryResult.error && !navQueryResult.error;
  useEffect(() => {
    if (!usable) setLastReport(undefined);
    else if (!switching && detailQueryResult.data && navQueryResult.data) {
      setLastReport({ detail: detailQueryResult.data, nav: navQueryResult.data, summary: selectedSummary });
    }
  }, [usable, switching, detailQueryResult.data, navQueryResult.data, selectedSummary]);
  const preview = usable && (switching || detailQueryResult.isPending || navQueryResult.isPending) ? lastReport : undefined;
  const detail = preview?.detail ?? detailQueryResult.data;
  const nav = preview?.nav ?? navQueryResult.data;
  const displayedBenchmark = nav?.benchmark ?? benchmark;
  const previewMode = switching ? 'departing'
    : !preview ? null
    : preview.detail.run_id !== selectedRunId ? 'history'
    : displayedBenchmark !== benchmark ? 'benchmark' : 'refresh';
  const navItems = nav?.items ?? EMPTY_NAV;
  const presentRegimes = useMemo(
    () => new Set(navItems.map((point) => point.signal_regime).filter((regime): regime is string => Boolean(regime))),
    [navItems],
  );
  const navOption = useMemo(() => navItems.length ? buildNavChartOption(navItems, resolved) : null, [navItems, resolved]);
  const drawing = useMemo(() => JSON.stringify(navItems.map((point) => [
    point.trade_date, point.signal_regime, point.nav, point.benchmark_nav, point.drawdown,
  ])), [navItems]);
  const navRef = useECharts(navOption, {
    synchronous: true, ...(nav ? { entry: { run: nav.run_id, drawing, animate: animateNavEntry } } : {}),
  });
  const prefetchRun = useCallback((runId: string) => {
    if (!ready) return;
    void queryClient.prefetchQuery({ ...detailQuery(runId), staleTime: 30_000 });
    void queryClient.prefetchQuery({ ...navQuery(runId, benchmark), staleTime: 30_000 });
  }, [benchmark, queryClient, ready]);

  const displayedRunId = detail?.run_id;
  const onArtifactMissing = useCallback(() => {
    if (displayedRunId) setArtifactMissingRunId(displayedRunId);
  }, [displayedRunId]);
  const detailError = reportError(detailQueryResult.error);
  const navError = reportError(navQueryResult.error);
  const historyError = errorFrom(history.error);
  const strategyError = errorFrom(strategies.error);
  const selectedAudit = detail?.audit;
  const matchingSummary = preview ? preview.summary : selectedSummary;
  const totalReturn = auditNumber(selectedAudit, 'total_return');
  const turnover = auditNumber(selectedAudit, 'total_turnover') ?? matchingSummary?.total_turnover ?? null;
  const tradeCount = auditNumber(selectedAudit, 'trade_count') ?? matchingSummary?.trade_count ?? null;
  const commission = auditNumber(selectedAudit, 'total_commission');
  const stampDuty = auditNumber(selectedAudit, 'total_stamp_duty');
  const slippage = auditNumber(selectedAudit, 'estimated_slippage_cost');
  const friction = commission !== null && stampDuty !== null && slippage !== null ? commission + stampDuty + slippage : null;
  const initialCash = auditNumber(selectedAudit, 'initial_cash');
  const settings = selectedAudit?.portfolio_settings;
  const interval = settings && typeof settings === 'object' ? auditNumber(settings as Audit, 'rebalance_period_days') : null;
  const activeDays = auditNumber(selectedAudit, 'active_signal_days');
  const emptyDays = auditNumber(selectedAudit, 'empty_signal_days');
  const blockedEntries = selectedAudit ? Object.entries(selectedAudit).filter((entry): entry is [string, number] => entry[0].startsWith('blocked_') && typeof entry[1] === 'number' && Number.isFinite(entry[1])) : [];
  const hasDownsample = typeof nav?.total === 'number' && nav.total > navItems.length;
  const warnings = detail?.diagnostic_warnings ?? [];
  const chartIsEmpty = !navItems.length || !chartHasFiniteNav(navItems);

  const submitBacktest = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting || !ready || !canRun) return;
    setSubmitting(true);
    setFormError(null);
    try {
      const settings: PortfolioSettings = {};
      for (const item of NUMBER_SETTINGS) {
        const raw = numbers[item.key].trim();
        if (raw) {
          const value = Number(raw);
          if (!Number.isFinite(value)) throw new Error(`${item.label} 必须是有限数字。`);
          settings[item.key] = value;
        }
      }
      for (const item of BOOLEAN_SETTINGS) {
        if (booleans[item.key] !== '') settings[item.key] = booleans[item.key] === 'true';
      }
      const body: BacktestRequest = {
        strategy_id: strategyId,
        groups,
        ...(start ? { start } : {}),
        ...(end ? { end } : {}),
        ...(Object.keys(settings).length > 0 ? { settings } : {}),
      };
      const response = await requireApiData(window.tideseeker.api.startBacktest(body));
      setTrackedBacktestJobId(response.job.id);
      jobStore.trackJob(response.job);
    } catch (error) {
      setFormError(error instanceof ApiRequestError ? error.apiError : {
        code: 'INVALID_ARGUMENT', message: error instanceof Error ? error.message : '提交回测失败。', details: null,
      });
    } finally {
      setSubmitting(false);
    }
  };


  return (
    // History notices and report rows can resize independently. Neither
    // column should become the browser's scroll anchor for the other.
    <div className="[overflow-anchor:none]">
      {confirmation}
      <div className="mb-3.5 flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h1 className="page-title">风格回测实验室</h1>
        <p className="text-sm text-muted">比较策略与基准，再检查交易成本、分层表现和成交明细。</p>
      </div>

      <div className="backtest-shell">
        <div className="backtest-shell-grid">
          <aside className="backtest-aside-grid">
          <section className="panel-surface p-4" aria-labelledby="submit-title">
            <div className="flex items-center gap-2">
              <Play size={15} strokeWidth={1.6} className="text-muted" aria-hidden="true" />
              <h2 className="text-sm font-semibold text-ink" id="submit-title">新建回测</h2>
            </div>
            <form className="mt-3 space-y-2.5" onSubmit={(event) => void submitBacktest(event)}>
              <label className="field-label">策略
                <select className="field-input !min-h-9" value={strategyId} onChange={(event) => setStrategyId(event.target.value)} disabled={!ready || strategyItems.length === 0}>
                  {strategyItems.length === 0 && <option value={strategyId}>读取策略列表…</option>}
                  {strategyItems.length > 0 && !strategyItems.some((item) => item.id === strategyId) && <option value={strategyId} disabled>请选择可用策略</option>}
                  {strategyItems.map((item) => <option value={item.id} key={item.id} disabled={!item.is_active}>{item.id}{item.is_builtin ? ' · 内置' : ''} · {item.version}{item.is_active ? '' : ' · 已停用'}</option>)}
                </select>
              </label>
              {noReports && (isMfFocus || isStFocus) && (
                <div className="rounded-lg bg-warning-soft p-2.5 text-xs leading-5 text-warning-ink" role="status">
                  本地暂无生效财报，现金流质量因子（ocf_to_eps）将以中性分参与选股，建议在数据中心同步财报。
                </div>
              )}
              {isMfFocus && (
                <p
                  className="line-clamp-2 text-xs leading-5 text-muted"
                  title={`中长线宏观自适应核心（牛市全沪深 / 防御期主板，≤5 支，单行业 ≤1 支，叠加 22% 波动率控仓）。定期调仓间隔为 ${numbers.rebalance_period_days || '20'} 个交易日，可在下方修改。`}
                >
                  {`中长线宏观自适应核心（牛市全沪深 / 防御期主板，≤5 支，单行业 ≤1 支，叠加 22% 波动率控仓）。定期调仓间隔为 ${numbers.rebalance_period_days || '20'} 个交易日，可在下方修改。`}
                </p>
              )}
              {isStFocus && (
                <p
                  className="line-clamp-2 text-xs leading-5 text-muted"
                  title={`短线宏观自适应聚焦（牛市 ≤3 支全 A / 防御期 ≤2 支主板，单行业 ≤1 支，叠加 22% 波动率槽位控仓）。默认调仓间隔为 ${numbers.rebalance_period_days || '5'} 个交易日，可在下方修改。`}
                >
                  {`短线宏观自适应聚焦（牛市 ≤3 支全 A / 防御期 ≤2 支主板，单行业 ≤1 支，叠加 22% 波动率槽位控仓）。默认调仓间隔为 ${numbers.rebalance_period_days || '5'} 个交易日，可在下方修改。`}
                </p>
              )}
              {isEtfRp && (
                <p
                  className="line-clamp-2 text-xs leading-5 text-muted"
                  title={`跨资产 ETF 低相关风险平价腿（黄金 518880 / 标普500 513500 / 5年国债 511010 / 红利 510880，60日反波动率加权、单只上限 50%、5% 偏离死区、免印花税）。默认调仓间隔为 ${numbers.rebalance_period_days || '20'} 个交易日，需先同步 ETF 日线（sync-etfs）。`}
                >
                  {`跨资产 ETF 低相关风险平价腿（黄金 518880 / 标普500 513500 / 5年国债 511010 / 红利 510880，60日反波动率加权、单只上限 50%、5% 偏离死区、免印花税）。默认调仓间隔为 ${numbers.rebalance_period_days || '20'} 个交易日，需先同步 ETF 日线（sync-etfs）。`}
                </p>
              )}
              <div className="grid grid-cols-2 gap-2.5">
                <label className="field-label">开始日期<input className="field-input !min-h-9 !px-2 text-xs tabular-nums" type="date" value={start} min={system.data?.market_date_bounds?.start ?? undefined} max={system.data?.market_date_bounds?.end ?? undefined} onChange={(event) => setStart(event.target.value)} /></label>
                <label className="field-label">结束日期<input className="field-input !min-h-9 !px-2 text-xs tabular-nums" type="date" value={end} min={system.data?.market_date_bounds?.start ?? undefined} max={system.data?.market_date_bounds?.end ?? undefined} onChange={(event) => setEnd(event.target.value)} /></label>
              </div>
              <button className="flex w-full items-center justify-between rounded-lg border border-control-border px-3 py-2 text-left text-xs font-semibold text-ink transition-colors hover:bg-surface" type="button" aria-expanded={settingsOpen} onClick={() => setSettingsOpen((value) => !value)}><span className="flex items-center gap-2"><Settings2 size={14} className="text-muted" /><span>组合成本与约束</span><span className="font-normal text-muted" aria-hidden="true">· {groups} 组</span></span><ChevronDown size={14} className={`text-muted transition-transform ${settingsOpen ? 'rotate-180' : ''}`} /></button>
              {settingsOpen && <SettingsFields interval={defaultInterval} groups={groups} setGroups={setGroups} numbers={numbers} booleans={booleans} setNumber={(key, value) => setNumbers((current) => ({ ...current, [key]: value }))} setBoolean={(key, value) => setBooleans((current) => ({ ...current, [key]: value }))} />}
              {formError && <ErrorBanner error={formError} onDismiss={() => setFormError(null)} />}
              {strategyError && <ErrorBanner error={strategyError} />}
              <button className="button-primary w-full" type="submit" disabled={!ready || submitting || !canRun || Boolean(activeJob && !['SUCCEEDED', 'FAILED', 'CANCELLED'].includes(activeJob.status))}><Play size={15} fill="currentColor" aria-hidden="true" />{submitting ? '正在提交…' : activeJob && !['SUCCEEDED', 'FAILED', 'CANCELLED'].includes(activeJob.status) ? '回测任务运行中' : '开始回测'}</button>
            </form>
            {activeJob && !['SUCCEEDED', 'FAILED', 'CANCELLED'].includes(activeJob.status) && <div className="mt-4 rounded-xl bg-tide-soft p-3"><div className="flex items-center justify-between gap-2 text-xs font-semibold text-ink"><span>{activeJob.stage ?? '后台回测'}</span><span className="tabular-nums">{formatNullableNumber(activeJob.progressPct, 0)}%</span></div><p className="mt-1 text-xs text-muted">{activeJob.message ?? '回测计算中…'}</p><progress className="job-progress mt-3" max={100} value={activeJob.progressPct ?? 0} /><button className="mt-2 text-xs font-semibold text-status-danger hover:underline" type="button" disabled={activeJob.cancelling} onClick={() => void jobStore.cancelJob(activeJob.jobId)}>{activeJob.cancelling ? '正在取消…' : '取消回测'}</button></div>}
          </section>

          <section className="panel-surface overflow-hidden" aria-labelledby="history-title">
            <div className="space-y-2.5 px-3.5 pt-3.5 pb-3">
              <div className="flex items-center justify-between gap-2">
                <div className="flex min-w-0 items-center gap-1.5 whitespace-nowrap">
                  <RotateCw size={14} strokeWidth={1.6} className="shrink-0 text-muted" aria-hidden="true" />
                  <h2 className="text-sm font-semibold whitespace-nowrap text-ink" id="history-title">历史运行</h2>
                  <span className="shrink-0 text-xs tabular-nums whitespace-nowrap text-muted">{formatNullableNumber(history.data?.total, 0)} 条</span>
                </div>
                <div className="flex shrink-0 items-center gap-1">
                  <div className="segmented" role="group" aria-label="回测记录范围">
                    <button className={`segmented-btn !px-2 ${!archived ? 'segmented-btn-active' : ''}`} type="button" aria-pressed={!archived} disabled={moving} onClick={() => changeHistory(0, historyStrategy, false)}>历史</button>
                    <button className={`segmented-btn !px-2 ${archived ? 'segmented-btn-active' : ''}`} type="button" aria-pressed={archived} disabled={moving} onClick={() => changeHistory(0, historyStrategy, true)}>回收站</button>
                  </div>
                  <button className="icon-button !min-h-7 !min-w-7" type="button" aria-label="刷新历史回测" onClick={() => void history.refetch()}><RefreshCw size={13} /></button>
                </div>
              </div>

              <div className="flex items-center gap-2">
                <select aria-label="策略筛选" className="field-input !min-h-8 min-w-0 flex-1 text-xs" disabled={moving} value={historyStrategy}
                  onChange={(event) => changeHistory(0, event.target.value, archived)}>
                  <option value="">全部策略</option>
                  {historyStrategies.map((item) => <option value={item.id} key={item.id}>{item.id}{item.archived_at ? ' · 已归档' : ''}</option>)}
                </select>
                {selectedSummary && !switching && !checkedRuns.length && !history.isFetching && (
                  <button className="button-secondary button-sm shrink-0" type="button" onClick={() => requestMove(selectedSummary)}
                    disabled={!ready || moving || previewMode === 'history' || history.isError}>
                    {archived ? '恢复当前' : '移入回收站'}
                  </button>
                )}
              </div>

              {(switching || moveStatus) && <p className="text-xs leading-5 text-tide-ink" role="status">
                {switching ? '正在更新列表与报告，暂时显示上次预览…' : moveStatus}
              </p>}
              {moveError && <ErrorBanner error={moveError} onDismiss={() => setMoveError(null)} />}
            </div>
            {history.isLoading ? <div className="border-t border-line py-8 text-center text-xs text-muted">读取历史运行…</div> : history.error ? <div className="border-t border-line p-4"><ErrorBanner error={historyError} /></div> : runs.length === 0 ? <div className="border-t border-line bg-surface/50 px-4 py-8 text-center text-xs leading-5 text-muted">{archived ? '回收站中没有符合条件的记录。' : <>还没有符合条件的回测记录<br />提交一次回测后会显示在这里</>}</div> : (
              <fieldset disabled={moving} className="min-w-0 border-t border-line">
                {archived && (
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface/50 px-4 py-2">
                    <label className="flex min-h-8 cursor-pointer items-center gap-2 text-xs text-secondary">
                      <input type="checkbox" className="size-4 accent-tide" checked={allChecked}
                        disabled={history.isFetching || !checkable.length}
                        onChange={() => setChecked(allChecked ? [] : checkable)} />
                      全选本页
                    </label>
                    <button type="button" className="button-secondary button-sm !text-status-danger"
                      disabled={!ready || switching || previewMode === 'history' || history.isFetching || !checkedRuns.length} onClick={requestPurge}>
                      永久删除（{checkedRuns.length}）
                    </button>
                  </div>
                )}
                <div className="divide-y divide-line">
                  {runs.map((run) => {
                    const isSelected = selectedRunId === run.run_id;
                    return (
                      <div className={`run-row min-w-0 ${isSelected ? 'run-row-selected' : ''}`} key={run.run_id}>
                        {archived && (
                          <div className="flex shrink-0 items-center pl-3.5 pr-1">
                            <input type="checkbox" className="size-4 cursor-pointer accent-tide"
                              aria-label={`勾选回测 ${runStrategyLabel(run)} · ${displayDateTime(run.created_at)} · ${run.run_id.slice(0, 8)}`}
                              checked={checkedRuns.includes(run)} disabled={!run.archived_at || history.isFetching}
                              onChange={(event) => setChecked(event.target.checked
                                ? [...checkedRuns, run] : checkedRuns.filter((item) => item !== run))} />
                          </div>
                        )}
                        <RunListItem run={run} selected={isSelected} onPrefetch={() => prefetchRun(run.run_id)} onClick={() => setSelectedRunId(run.run_id)} />
                      </div>
                    );
                  })}
                </div>
                <div className="border-t border-line px-4 py-2.5">
                  <Pagination total={history.data?.total ?? 0} offset={historyOffset} onChange={(offset) => changeHistory(offset, historyStrategy, archived)} />
                </div>
              </fieldset>
            )}
          </section>
        </aside>

        <ReportWorkspace mode={previewMode}>
          {currentArtifactMissing ? (
            <ArtifactMissingCard runId={selectedRunId} onBack={() => setSelectedRunId(null)} />
          ) : !selectedRunId ? (
            <div className="panel-surface flex min-h-[580px] flex-col items-center justify-center px-8 text-center"><div className="flex size-14 items-center justify-center rounded-2xl bg-tide-soft text-tide-ink"><WalletCards size={24} /></div><h2 className="mt-4 text-base font-semibold">选择一条回测运行</h2><p className="mt-2 max-w-sm text-sm leading-6 text-muted">提交新回测，或从左侧历史记录中选择一条运行查看完整诊断与可视化。</p></div>
          ) : detailError || (!detail && navError) ? <ErrorBanner error={detailError ?? navError} /> : detail ? (
            <>
              {warnings.length > 0 && (
                <section className="notice-strip" aria-label="回测诊断告警" aria-live="polite">
                  <div className="mb-2 flex items-center gap-2 text-xs font-semibold text-warning-ink">
                    <AlertTriangle size={15} aria-hidden="true" />诊断提醒 · {warnings.length} 条
                  </div>
                  <ul className="grid max-h-40 gap-x-5 gap-y-1 overflow-y-auto text-xs leading-5 text-warning-ink focus-visible:outline-tide min-[1680px]:grid-cols-2" tabIndex={0} aria-label="诊断明细">
                    {warnings.map((warning, index) => (
                      <li className="flex min-w-0 items-start gap-2 [overflow-wrap:anywhere]" key={`${warning.code}-${index}`}>
                        <span className="max-w-[40%] shrink-0 font-semibold text-ink" title={warning.code}>{DIAGNOSTIC_LABELS[warning.code] ?? warning.code}</span>
                        <p className={warning.severity === 'info' ? 'text-muted' : undefined}>{formatDiagnosticWarningMessage(warning)}</p>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              <section className="space-y-3 [overflow-wrap:anywhere]">
                <div className="flex flex-wrap items-baseline justify-between gap-4 px-0.5"><div><div className="flex flex-wrap items-baseline gap-2.5"><h2 className="text-base font-semibold tracking-tight text-ink">{runStrategyLabel(detail)}</h2><span className="font-mono text-xs font-medium text-muted tabular-nums">{detail.run_id.slice(0, 12)}</span></div><p className="mt-0.5 text-xs text-muted tabular-nums">{`${formatDateRange({ start: detail.start_date, end: detail.end_date })} · ${displayDateTime(detail.created_at)}`}</p></div><span className="inline-flex items-center gap-1.5 text-xs text-muted"><CircleHelp size={13} />指标来源于本地回测产物</span></div>
                <div className="kpi-matrix grid-cols-[repeat(auto-fit,minmax(126px,1fr))]">
                  <MetricCard prominent label="总收益" value={formatFixedPercent(totalReturn)} tone={changeTone(totalReturn)} />
                  <MetricCard prominent label="年化收益" value={formatFixedPercent(detail.kpis.annualized_return)} tone={changeTone(detail.kpis.annualized_return)} />
                  <MetricCard prominent label="最大回撤" value={formatFixedPercent(detail.kpis.max_drawdown)} tone="text-fall" />
                  <MetricCard prominent label="夏普比率" value={formatFixedNumber(detail.kpis.sharpe_ratio, 2)} tone={changeTone(detail.kpis.sharpe_ratio)} />
                  <MetricCard prominent label="日胜率" value={formatFixedRatePercent(detail.kpis.win_rate)} />
                </div>
              </section>

              <section className="panel-surface p-4" aria-labelledby="nav-title" aria-busy={Boolean(preview)}>
                <div className="flex flex-wrap items-center justify-between gap-2.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <BarChart3 size={15} strokeWidth={1.6} className="text-muted" aria-hidden="true" />
                    <h3 className="text-sm font-semibold text-ink" id="nav-title">策略净值、基准与市场状态</h3>
                    {hasDownsample && (
                      <span className="border-l-2 border-warning pl-2 text-xs font-medium text-warning-ink">
                        已降采样，极短状态切换可能合并
                      </span>
                    )}
                  </div>
                  <div className="segmented" role="group" aria-label="对比基准">
                    {([['000300.SH', '沪深 300'], ['000985.CSI', '中证全指']] as const).map(([code, label]) => (
                      <button
                        key={code}
                        type="button"
                        className={`segmented-btn ${displayedBenchmark === code ? 'segmented-btn-active' : ''}`}
                        aria-pressed={displayedBenchmark === code}
                        onClick={() => setBenchmark(code)}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-line pt-2 text-xs text-muted">
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                    <span className="flex items-center gap-1.5 text-secondary"><i className="w-4 border-t-2 border-tide" aria-hidden="true" />策略净值</span>
                    <span className="flex items-center gap-1.5 text-secondary"><i className="w-4 border-t-2 border-dashed border-muted" aria-hidden="true" />{!nav ? '对比基准' : nav.benchmark === '000300.SH' ? '沪深 300' : '中证全指'}</span>
                    <span className="flex items-center gap-1.5 text-secondary"><i className="regime-swatch border-fall/60 bg-fall/20" aria-hidden="true" />策略回撤</span>
                  </div>
                  <span className="hidden h-3.5 w-px bg-line sm:inline-block" aria-hidden="true" />
                  <RegimeLegend presentRegimes={presentRegimes} />
                </div>
                {navError ? <div className="mt-4"><ErrorBanner error={navError} /></div>
                  : !nav ? <div className="mt-4"><LoadingPanel label="读取净值序列…" /></div>
                  : chartIsEmpty
                    ? <div className="mt-4 flex min-h-[350px] items-center justify-center rounded-xl bg-surface text-sm text-muted">当前回测没有可绘制的净值点</div>
                    : <div className="workspace-chart mt-2 w-full" ref={navRef} role="img" inert={Boolean(preview)}
                        aria-label="策略净值、基准净值、市场状态带与回撤图" />}
                <p className="mt-1 text-xs text-muted">净值按执行日展示，背景表示信号日收盘状态。下图为回撤；基准缺失处断线。</p>
              </section>

              <div className="backtest-report">
                <div className="backtest-report-split">
                <section className="panel-surface overflow-hidden" aria-labelledby="costs-title">
                  <div className="panel-header">
                    <div className="flex items-center gap-2">
                      <ArrowDownUp size={16} strokeWidth={1.6} className="text-muted" aria-hidden="true" />
                      <h3 className="text-base font-semibold text-ink" id="costs-title">交易摩擦与约束</h3>
                    </div>
                  </div>
                  <div className="divide-y divide-line px-5 text-xs tabular-nums">
                    <div className="flex items-center justify-between gap-3 py-3">
                      <span className="text-muted">估算总摩擦</span>
                      <span className="text-sm font-semibold text-warning-ink">{friction === null ? '—' : `¥${formatFixedNumber(friction, 2)}`}</span>
                    </div>
                    {friction !== null && initialCash !== null && initialCash > 0 && (
                      <div className="flex items-center justify-between gap-3 py-3">
                        <span className="text-muted">累计摩擦占初始资金</span>
                        <span className="font-medium text-ink">{formatRatePercent(friction / initialCash)}</span>
                      </div>
                    )}
                    {interval !== null && <div className="flex items-center justify-between gap-3 py-3">
                      <span className="text-muted">定期调仓间隔</span>
                      <span className="font-medium text-ink">{interval} 个交易日</span>
                    </div>}
                    <div className="flex items-center justify-between gap-3 py-3">
                      <span className="text-muted">佣金</span>
                      <span className="font-medium text-ink">{commission === null ? '—' : `¥${formatNullableNumber(commission, 2)}`}</span>
                    </div>
                    <div className="flex items-center justify-between gap-3 py-3">
                      <span className="text-muted">印花税</span>
                      <span className="font-medium text-ink">{stampDuty === null ? '—' : `¥${formatNullableNumber(stampDuty, 2)}`}</span>
                    </div>
                    <div className="flex items-center justify-between gap-3 py-3">
                      <span className="text-muted">估算滑点</span>
                      <span className="font-medium text-ink">{slippage === null ? '—' : `¥${formatNullableNumber(slippage, 2)}`}</span>
                    </div>
                    <div className="flex items-center justify-between gap-3 py-3">
                      <span className="text-muted">成交笔数</span>
                      <span className="font-medium text-ink">{formatNullableNumber(tradeCount, 0)}</span>
                    </div>
                    <div className="flex items-center justify-between gap-3 py-3">
                      <span className="text-muted">双边换手率</span>
                      <span className="font-medium text-ink">{formatRatePercent(turnover)}</span>
                    </div>
                    <div className="flex items-center justify-between gap-3 py-3">
                      <span className="text-muted">有效信号日</span>
                      <span className="font-medium text-ink">{formatNullableNumber(activeDays, 0)}</span>
                    </div>
                    <div className="flex items-center justify-between gap-3 py-3">
                      <span className="text-muted">空信号日</span>
                      <span className={`font-medium ${emptyDays !== null && emptyDays > 0 ? 'text-warning-ink' : 'text-ink'}`}>{formatNullableNumber(emptyDays, 0)}</span>
                    </div>
                  </div>
                  {blockedEntries.length > 0 && (
                    <div className="meta-row border-t border-line bg-surface/40 px-5 py-2.5 tabular-nums">
                      {blockedEntries.map(([key, value]) => (
                        <span key={key}>{blockedReasonLabel(key)} <strong className="font-medium text-ink">{formatNullableNumber(value, 0)}</strong></span>
                      ))}
                    </div>
                  )}
                  <EntryAttribution audit={detail.audit} />
                  <details className="border-t border-line px-5 py-3.5"><summary className="cursor-pointer text-xs font-semibold text-tide-ink">查看因子覆盖率明细</summary><CoverageTable audit={detail.audit} /></details>
                </section>

                <QuantilePanel runId={detail.run_id} onArtifactMissing={onArtifactMissing} />
                </div>
              </div>

              <TradesPanel
                runId={detail.run_id}
                strategyId={detail.strategy_id}
                onArtifactMissing={onArtifactMissing}
                {...(onOpenStock ? { onOpenStock } : {})}
              />
            </>
          ) : <LoadingPanel label={detailQueryResult.isLoading ? '读取回测诊断…' : '等待回测详情…'} />}
        </ReportWorkspace>
        </div>
      </div>
    </div>
  );
}

function RunSubject({ run }: { run: RunSummary }) {
  return (
    <div>
      <div className="font-semibold">{runStrategyLabel(run)} · {displayDateTime(run.created_at)}</div>
      <div className="text-muted">{formatDateRange({ start: run.start_date, end: run.end_date })} · {run.run_id.slice(0, 8)}</div>
    </div>
  );
}

function RunListItem({ run, selected, onClick, onPrefetch }: {
  run: RunSummary;
  selected: boolean;
  onClick: () => void;
  onPrefetch?: () => void;
}) {
  return (
    <button
      className="min-w-0 flex-1 px-3.5 py-2.5 text-left"
      type="button"
      onClick={onClick}
      onMouseEnter={onPrefetch}
      onFocus={onPrefetch}
      aria-pressed={selected}
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="truncate text-xs font-semibold text-ink">{runStrategyLabel(run)}</span>
        <span className={`shrink-0 text-xs font-semibold tabular-nums ${changeTone(run.total_return)}`}>{formatFixedPercent(run.total_return)}</span>
      </div>
      <div className="mt-1 truncate text-xs tabular-nums text-muted">
        {formatDateRange({ start: run.start_date, end: run.end_date })}
      </div>
      <div className="mt-0.5 flex items-center justify-between gap-2 text-xs tabular-nums text-muted">
        <span className="truncate whitespace-nowrap">{formatNullableNumber(run.trade_count, 0)} 笔 · 换手 {formatRatePercent(run.total_turnover)}</span>
        <span className="shrink-0 whitespace-nowrap">{displayDateTime(run.created_at ?? null)}</span>
      </div>
    </button>
  );
}

function ArtifactMissingCard({ runId, onBack }: { runId: string | null; onBack: () => void }) {
  return <div className="panel-surface flex min-h-[480px] flex-col items-center justify-center border-warning/30 px-8 text-center"><div className="flex size-14 items-center justify-center rounded-2xl bg-warning-soft text-warning"><AlertTriangle size={25} /></div><h2 className="mt-4 text-base font-semibold">本地回测产物目录已缺失</h2><p className="mt-2 max-w-lg text-sm leading-6 text-muted">该运行（{runId ?? '未知'}）在记录中仍可见，但对应的本地净值或诊断产物已不存在。请检查工作区归档与回测产物目录。</p><button className="button-secondary mt-5" type="button" onClick={onBack}><ChevronLeft size={15} />返回历史运行</button></div>;
}
