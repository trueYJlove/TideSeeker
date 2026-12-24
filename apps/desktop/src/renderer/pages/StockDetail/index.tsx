import { useEffect, useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Activity, ArrowLeft, BarChart3, CalendarDays, FileClock, Plus, Search, ShieldAlert, Star, TrendingUp } from 'lucide-react';
import type { EChartsOption } from 'echarts';
import type { components } from '../../../shared/api-types';
import type { ApiError } from '../../../shared/ipc-contract';
import { changeTone, formatFixedNumber, formatFixedPercent, formatNullableNumber } from '../../../shared/formatters';
import { boardLabel, regimeLabel } from '../../../shared/labels';
import { StockPicker } from '../../components/StockPicker';
import { STOCK_CODE, stockQuery } from '../../lib/stock-search';
import { ErrorBanner } from '../../components/ErrorBanner';
import { FactorContributionChart } from '../../components/FactorContributionChart';
import { RegimeLegend } from '../../components/RegimeLegend';
import { ApiRequestError, requireApiData } from '../../lib/api-client';
import { useECharts } from '../../lib/useECharts';
import { buildRegimeSegments, escapeHtml, getChartPalette } from '../../lib/chart-theme';
import { useTheme } from '../../lib/theme';
import { useJobStore } from '../../lib/job-store';
import type { JournalDraft, StockContext } from '../../lib/navigation';

type StockBar = components['schemas']['StockBarItem'];
type StockAttribution = components['schemas']['StockAttributionResponse'];
type Appearance = components['schemas']['RecentAppearance'];
type CandidateAction = NonNullable<components['schemas']['ScreeningCandidatePatchRequest']['user_action']>;
type AdjustMode = components['schemas']['StockBarsResponse']['adjust_mode'];
type Period = 60 | 120 | 250;

const volumeTicks = new Intl.NumberFormat('zh-CN', { notation: 'compact', maximumSignificantDigits: 3 });
const ACTION_LABEL: Record<CandidateAction, string> = { WATCH: '关注', BOUGHT: '已买入', SKIPPED: '跳过' };
const WEIGHT_SOURCE_LABEL: Record<string, string> = {
  SNAPSHOT: '快照权重',
  STORED_CONTRIBUTION: '历史反推权重',
  UNKNOWN: '权重未知',
};
const PERIODS: Period[] = [60, 120, 250];
const ADJUST_MODES: Array<{ value: AdjustMode; label: string }> = [
  { value: 'qfq', label: '前复权' },
  { value: 'hfq', label: '后复权' },
  { value: 'none', label: '不复权' },
];

function finite(value: number | null | undefined): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function useStockChart(bars: StockBar[], adjust: AdjustMode, attribution: StockAttribution | undefined) {
  const { resolved } = useTheme();
  const palette = getChartPalette(resolved);
  const option = useMemo<EChartsOption | null>(() => {
    if (bars.length === 0) return null;
    const dates = bars.map((bar) => bar.trade_date);
    const regimeAreas = buildRegimeSegments(bars, { boundaryGap: true }).map((segment) => ([
      { xAxis: segment.startCoord, itemStyle: { color: palette.regimeColors[segment.regime as keyof typeof palette.regimeColors] ?? 'rgba(102, 119, 124, 0.06)' } },
      { xAxis: segment.endCoord },
    ]));
    const suspendedAreas = bars.flatMap((bar, index) => bar.is_suspended ? [[
      { xAxis: index - 0.5, itemStyle: { color: palette.suspendedArea }, label: { show: true, formatter: '停牌', color: palette.suspendedLabel, fontSize: 9 } },
      { xAxis: index + 0.5 },
    ]] : []);
    const latestBar = bars.at(-1);
    const tradeLines = adjust === 'none'
      ? (attribution?.related_trades ?? []).slice(0, 4).flatMap((trade) => [
        { yAxis: finite(trade.entry_price), name: '实际入场价', lineStyle: { color: palette.accent, type: 'dashed' as const } },
        ...(trade.exit_price === null ? [] : [{ yAxis: finite(trade.exit_price), name: '实际平仓价', lineStyle: { color: palette.rise, type: 'dashed' as const } }]),
      ]).filter((line) => line.yAxis !== null)
      : [];
    const limitLines = adjust === 'none' ? [
      ...(latestBar?.up_limit === null || latestBar?.up_limit === undefined ? [] : [{ yAxis: latestBar.up_limit, name: '涨停参考', lineStyle: { color: palette.rise, type: 'dotted' as const } }]),
      ...(latestBar?.down_limit === null || latestBar?.down_limit === undefined ? [] : [{ yAxis: latestBar.down_limit, name: '跌停参考', lineStyle: { color: palette.fall, type: 'dotted' as const } }]),
    ] : [];
    const markLineData = [...tradeLines, ...limitLines];
    const formatter = (input: unknown) => {
      const params = Array.isArray(input)
        ? input as Array<{ dataIndex?: unknown; seriesName?: unknown; data?: unknown }>
        : [];
      const index = typeof params[0]?.dataIndex === 'number' ? params[0].dataIndex : -1;
      const bar = bars[index];
      if (!bar) return '';
      const status = bar.is_suspended ? '停牌' : bar.is_st ? 'ST' : '正常交易';
      const lines = [
        `<strong>${escapeHtml(bar.trade_date)}</strong> · ${escapeHtml(regimeLabel(bar.confirmed_regime))}`,
        `开 ${formatNullableNumber(bar.open, 2)} / 高 ${formatNullableNumber(bar.high, 2)} / 低 ${formatNullableNumber(bar.low, 2)} / 收 ${formatNullableNumber(bar.close, 2)}`,
        `涨跌幅 ${formatFixedPercent(bar.pct_chg === null ? null : bar.pct_chg / 100)} · 成交量 ${formatNullableNumber(bar.volume, 0)}`,
        `状态：${status}`,
      ];
      return lines.join('<br/>');
    };
    return {
      animation: false,
      grid: [
        { left: 64, right: 28, top: 24, height: '58%' },
        { left: 64, right: 28, top: '73%', bottom: 30 },
      ],
      axisPointer: { link: [{ xAxisIndex: [0, 1] }] },
      tooltip: { trigger: 'axis', axisPointer: { type: 'cross' }, backgroundColor: palette.tooltipBg, borderColor: palette.tooltipBorder, textStyle: { color: palette.tooltipText, fontSize: 12 }, extraCssText: `box-shadow: ${palette.tooltipShadow};`, formatter },
      xAxis: [
        { type: 'category', data: dates, boundaryGap: true, axisLabel: { show: false }, axisLine: { lineStyle: { color: palette.axisLine } } },
        { type: 'category', gridIndex: 1, data: dates, boundaryGap: true, axisLabel: { color: palette.axisLabel, hideOverlap: true }, axisLine: { lineStyle: { color: palette.axisLine } } },
      ],
      yAxis: [
        { type: 'value', scale: true, axisLabel: { color: palette.axisLabel }, splitLine: { lineStyle: { color: palette.splitLine } } },
        {
          type: 'value', gridIndex: 1, min: 0, splitNumber: 2,
          axisLabel: { color: palette.axisLabel, hideOverlap: true, formatter: (v: number) => volumeTicks.format(v) },
          splitLine: { lineStyle: { color: palette.splitLine } },
        },
      ],
      series: [
        {
          name: '日线', type: 'candlestick', xAxisIndex: 0, yAxisIndex: 0,
          data: bars.map((bar) => {
            if (bar.is_suspended) return [null, null, null, null];
            const values = [bar.open, bar.close, bar.low, bar.high].map(finite);
            return values.every((value) => value !== null) ? values : [null, null, null, null];
          }) as never,
          itemStyle: {
            color: 'transparent',
            color0: palette.fall,
            borderColor: palette.rise,
            borderColor0: palette.fall,
            borderWidth: 1.4,
          },
          markArea: { silent: true, data: [...regimeAreas, ...suspendedAreas] as never },
          ...(markLineData.length > 0 ? { markLine: { symbol: 'none', silent: true, data: markLineData as never } } : {}),
        },
        {
          name: '成交量', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, barMaxWidth: 16,
          data: bars.map((bar) => ({
            value: bar.is_suspended ? 0 : finite(bar.volume),
            itemStyle: { color: bar.is_suspended ? palette.neutral : (finite(bar.close) ?? 0) >= (finite(bar.open) ?? 0) ? palette.rise : palette.fall },
          })),
        },
      ],
    };
  }, [adjust, attribution?.related_trades, bars, palette]);
  return { option, chartRef: useECharts(option) };
}

function AppearanceButton({ item, onClick }: { item: Appearance; onClick: () => void }) {
  const strategyId = typeof item.strategy_id === 'string' ? item.strategy_id : '策略未知';
  return <button className="rounded-lg border border-line bg-panel px-3 py-2 text-left transition-colors hover:border-tide/40 hover:bg-tide-soft/30" type="button" onClick={onClick}><span className="block text-xs font-semibold text-ink">{item.trade_date}</span><span className="mt-1 block text-xs text-muted">{strategyId} · 快照 #{item.snapshot_id}</span></button>;
}

export function StockDetailPage({ context, onContextChange, onReturn, onCreateJournalDraft, onOpenStock }: {
  context: StockContext | null;
  onContextChange: (context: StockContext | null) => void;
  onReturn: () => void;
  onCreateJournalDraft: (draft: JournalDraft) => void;
  onOpenStock: (context: StockContext) => void;
}) {
  const { engine } = useJobStore();
  const ready = engine.status === 'READY';
  const queryClient = useQueryClient();
  const [codeInput, setCodeInput] = useState(context?.tsCode ?? '');
  const [selectedCode, setSelectedCode] = useState(context?.tsCode ?? '');
  const [adjust, setAdjust] = useState<AdjustMode>('qfq');
  const [period, setPeriod] = useState<Period>(120);
  const [userAction, setUserAction] = useState<CandidateAction | ''>('');
  const [userNote, setUserNote] = useState('');
  const [savingAction, setSavingAction] = useState(false);
  const [actionError, setActionError] = useState<ApiError | null>(null);

  useEffect(() => {
    if (!context?.tsCode) return;
    setCodeInput(context.tsCode);
    setSelectedCode(context.tsCode);
  }, [context?.tsCode]);

  const validCode = STOCK_CODE.test(selectedCode);
  const barsQuery = useQuery({
    queryKey: ['stock-bars', selectedCode, adjust, period],
    queryFn: () => requireApiData(window.tideseeker.api.getStockBars(selectedCode, { adjust, limit: period })),
    enabled: ready && validCode,
    placeholderData: (previous, previousQuery) => (previousQuery?.queryKey[1] === selectedCode ? previous : undefined),
    retry: false,
  });
  const attributionQuery = useQuery({
    queryKey: ['stock-attribution', selectedCode, context?.snapshotId, context?.strategyId, context?.tradeDate],
    queryFn: () => requireApiData(window.tideseeker.api.getStockAttribution(selectedCode, {
      ...(context?.snapshotId !== undefined ? { snapshot_id: context.snapshotId } : {}),
      ...(context?.strategyId ? { strategy_id: context.strategyId } : {}),
      ...(context?.tradeDate ? { trade_date: context.tradeDate } : {}),
    })),
    enabled: ready && validCode,
    retry: false,
  });
  const bars = useMemo(() => [...(barsQuery.data?.items ?? [])].sort((left, right) => left.trade_date.localeCompare(right.trade_date)), [barsQuery.data?.items]);
  const presentRegimes = useMemo(
    () => new Set(bars.map((bar) => bar.confirmed_regime).filter((regime): regime is string => Boolean(regime))),
    [bars],
  );
  const attribution = attributionQuery.data;
  const latest = attribution?.latest_bar ?? bars.at(-1) ?? null;
  const profile = attribution?.profile;
  const snapshot = attribution?.snapshot_attribution;
  const chart = useStockChart(bars, adjust, attribution);
  const displayError = barsQuery.error ?? attributionQuery.error;

  useEffect(() => {
    const candidateAction = snapshot?.user_action;
    setUserAction(candidateAction === 'WATCH' || candidateAction === 'BOUGHT' || candidateAction === 'SKIPPED' ? candidateAction : '');
    setUserNote(snapshot?.user_note ?? '');
    setActionError(null);
  }, [selectedCode, snapshot?.snapshot_id, snapshot?.user_action, snapshot?.user_note]);

  const selectStock = (code: string) => {
    setCodeInput(code);
    if (code === selectedCode) return; // Keep the originating snapshot and date.
    setSelectedCode(code);
    onContextChange({ tsCode: code, source: 'manual' });
  };

  const chooseAppearance = (item: Appearance) => {
    const strategyId = typeof item.strategy_id === 'string' ? item.strategy_id : undefined;
    const nextContext: StockContext = {
      tsCode: selectedCode,
      snapshotId: item.snapshot_id,
      tradeDate: item.trade_date,
      ...(strategyId ? { strategyId } : {}),
      source: 'today',
      ...(context?.returnTo ? { returnTo: context.returnTo } : {}),
    };
    onOpenStock(nextContext);
  };

  const saveCandidateMark = async () => {
    if (!ready || !snapshot || savingAction || userNote.length > 500) return;
    setSavingAction(true);
    setActionError(null);
    try {
      await requireApiData(window.tideseeker.api.updateScreeningCandidate(snapshot.snapshot_id, selectedCode, {
        user_action: userAction || null,
        user_note: userNote || null,
      }));
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['stock-attribution', selectedCode] }),
        queryClient.invalidateQueries({ queryKey: ['screening-snapshot', snapshot.snapshot_id] }),
      ]);
    } catch (error) {
      setActionError(error instanceof ApiRequestError ? error.apiError : { code: 'INTERNAL_ERROR', message: '保存候选标记失败。', details: null });
    } finally {
      setSavingAction(false);
    }
  };

  const canCreateFromContext = validCode && stockQuery(codeInput) === selectedCode;
  const markDate = context?.tradeDate ?? snapshot?.trade_date;
  const sourceLabel = context?.source === 'backtest' ? '回测成交' : context?.source === 'today' ? '今日候选' : context?.source === 'journal' ? '交易台账' : '手动查询';

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-end justify-between gap-x-5 gap-y-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <h1 className="page-title">个股归因详情</h1>
            {context?.returnTo && <button className="inline-flex items-center gap-1 text-xs font-medium text-tide-ink hover:underline" type="button" onClick={onReturn}><ArrowLeft size={13} aria-hidden="true" />返回来源页</button>}
          </div>
          <p className="mt-1 text-xs text-muted">
            查看本地日线、市场状态、风险审计与策略因子贡献
            {context && selectedCode ? ` · 来源：${sourceLabel}${markDate ? ` · 信号日 ${markDate}` : ''}` : ''}
          </p>
        </div>
        <div className="flex w-full max-w-xl flex-wrap items-end gap-2.5 sm:flex-nowrap lg:w-auto lg:min-w-[420px]">
          <StockPicker mode="detail" value={codeInput} onChange={setCodeInput} onSelect={selectStock} disabled={!ready} />
          <button className="button-secondary shrink-0" type="button" onClick={() => { if (canCreateFromContext) onCreateJournalDraft({ tsCode: selectedCode, ...(context?.snapshotId !== undefined ? { snapshotId: context.snapshotId } : {}), ...(markDate ? { signalDate: markDate } : {}) }); }} disabled={!ready || !canCreateFromContext}><Plus size={15} aria-hidden="true" />记一笔交易</button>
        </div>
      </div>

      {displayError && (
        <div className="mb-5">
          <ErrorBanner
            error={
              displayError instanceof ApiRequestError
                ? displayError.apiError
                : {
                    code: 'INTERNAL_ERROR',
                    message: displayError instanceof Error ? displayError.message : '加载个股数据失败，请重试。',
                    details: null,
                  }
            }
          />
        </div>
      )}
      {!selectedCode && <div className="panel-surface mb-5 flex min-h-48 flex-col items-center justify-center px-6 text-center" role="status"><div className="flex size-12 items-center justify-center rounded-2xl bg-tide-soft text-tide-ink"><Search size={21} aria-hidden="true" /></div><h2 className="mt-3 text-base font-semibold text-ink">搜索个股开始查看</h2><p className="mt-1 max-w-md text-xs leading-5 text-muted">输入代码、名称或拼音，例如 600000、浦发、pfyh。仅查询本地沪深京 A 股。</p></div>}

      {selectedCode && (
        <>
          <section className="panel-surface mb-5 p-5" aria-labelledby="stock-header-title">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h2 className="text-lg font-semibold text-ink" id="stock-header-title">{profile?.name ?? '本地档案暂无名称'} <span className="ml-2 font-mono text-sm font-normal text-muted">{selectedCode}</span></h2>
                <p className="mt-1 text-xs text-muted">
                  {profile?.exchange ?? 'A 股'} · {boardLabel(profile?.board)} · {profile?.industry_l1 ?? '行业未知'}
                  {profile?.list_date ? ` · 上市 ${profile.list_date}` : ''}
                  {latest?.is_st ? <span className="ml-2 font-semibold text-warning-ink">· 最新 ST</span> : null}
                  {latest?.is_suspended ? <span className="ml-2 font-semibold text-secondary">· 最新停牌</span> : null}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-6 border-t border-line pt-3 sm:border-t-0 sm:pt-0">
                <div className="text-left sm:text-right">
                  <div className="text-xs text-muted">最新收盘</div>
                  <div className="mt-1 text-lg font-semibold tabular-nums text-ink">{latest?.close === null || latest?.close === undefined ? '—' : `¥${formatFixedNumber(latest.close, 2)}`}</div>
                </div>
                <span className="hidden h-8 w-px bg-line sm:block" aria-hidden="true" />
                <div className="text-left sm:text-right">
                  <div className="text-xs text-muted">日涨跌幅</div>
                  <div className={`mt-1 text-lg font-semibold tabular-nums ${changeTone(latest?.pct_chg ?? null)}`}>{latest?.pct_chg === null || latest?.pct_chg === undefined ? '—' : `${latest.pct_chg > 0 ? '+' : ''}${formatFixedNumber(latest.pct_chg, 2)}%`}</div>
                </div>
              </div>
            </div>
          </section>

          <section className="panel-surface mb-5 p-5" aria-labelledby="stock-chart-title">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div><div className="flex items-center gap-2"><BarChart3 size={16} strokeWidth={1.6} className="text-muted" aria-hidden="true" /><h2 className="text-base font-semibold text-ink" id="stock-chart-title">量价与市场状态</h2></div><p className="mt-0.5 text-xs tabular-nums text-muted">{bars.length ? `${bars[0]?.trade_date} 至 ${bars.at(-1)?.trade_date}` : '暂无本地日线'} · {ADJUST_MODES.find((item) => item.value === adjust)?.label}</p></div>
              <div className="flex flex-wrap gap-3">
                <div className="segmented" aria-label="复权口径">{ADJUST_MODES.map((item) => <button className={`segmented-btn ${adjust === item.value ? 'segmented-btn-active' : ''}`} type="button" aria-pressed={adjust === item.value} key={item.value} onClick={() => setAdjust(item.value)}>{item.label}</button>)}</div>
                <div className="segmented" aria-label="行情区间">{PERIODS.map((value) => <button className={`segmented-btn ${period === value ? 'segmented-btn-active' : ''}`} type="button" aria-pressed={period === value} key={value} onClick={() => setPeriod(value)}>{value} 日</button>)}</div>
              </div>
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line pt-2.5 text-xs text-muted"><span className="flex items-center gap-1.5 text-secondary"><i className="regime-swatch border-rise bg-transparent" aria-hidden="true" />上涨</span><span className="flex items-center gap-1.5 text-secondary"><i className="regime-swatch border-fall/70 bg-fall/25" aria-hidden="true" />下跌</span><span className="flex items-center gap-1.5"><i className="regime-swatch border-muted/50 bg-muted/20" aria-hidden="true" />停牌日</span><span className="hidden h-3.5 w-px bg-line sm:inline-block" aria-hidden="true" /><RegimeLegend presentRegimes={presentRegimes} /></div>
            {barsQuery.isLoading && ready && <div className="mt-3 text-xs text-muted" role="status">读取日线行情…</div>}
            <div className={`relative mt-2 transition-opacity duration-150 ${barsQuery.isPlaceholderData ? 'opacity-80' : 'opacity-100'}`}>
              <div className={`workspace-chart w-full ${bars.length === 0 ? 'invisible' : ''}`} ref={chart.chartRef} role="img" aria-label={`${selectedCode} 日线 K 线、成交量与五态图`} />
              {!barsQuery.isLoading && bars.length === 0 && <div className="panel-surface absolute inset-0 flex flex-col items-center justify-center bg-surface px-5 text-center" role="status"><CalendarDays size={20} className="text-muted" aria-hidden="true" /><h3 className="mt-2 text-sm font-semibold">暂无本地行情</h3><p className="mt-1 text-xs text-muted">可在数据中心发起增量同步后返回查看。</p></div>}
            </div>
            {adjust === 'none' && <p className="mt-1.5 text-xs text-muted">不复权模式会叠加本地成交记录价格与最新涨跌停参考线。</p>}
          </section>

          <section className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.15fr)_minmax(320px,.85fr)]">
            <div className="space-y-5">
              <section className="panel-surface p-5" aria-labelledby="attribution-title">
                <div className="mb-4 flex flex-wrap items-baseline justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2"><TrendingUp size={16} strokeWidth={1.6} className="text-muted" aria-hidden="true" /><h2 className="text-base font-semibold text-ink" id="attribution-title">因子归因</h2></div>
                    <p className="mt-0.5 text-xs text-muted">相对当日截面中位数的加权超额贡献。</p>
                  </div>
                  {snapshot && <span className="font-mono text-xs tabular-nums text-tide-ink">{snapshot.trade_date} · {snapshot.strategy_id}</span>}
                </div>
                {attributionQuery.isLoading && ready ? <div className="flex min-h-32 items-center justify-center text-sm text-muted">读取个股归因…</div> : snapshot ? <FactorContributionChart items={snapshot.factors} /> : context?.source === 'backtest' ? <div className="rounded-xl bg-surface p-5 text-sm leading-6 text-muted" role="status">历史回测不生成盘后快照，仅展示当时量价与风险审计。</div> : <div className="rounded-xl border border-dashed border-line bg-surface p-5 text-sm text-muted" role="status">当前代码与查询上下文没有匹配的选股快照。</div>}
                {snapshot && (
                  <div className="meta-row mt-4 border-t border-line pt-3 tabular-nums">
                    <span>排名 <strong className="font-semibold text-ink">#{snapshot.rank_no}</strong></span>
                    <span className="h-3.5 w-px bg-line" aria-hidden="true" />
                    <span>{regimeLabel(snapshot.regime)}</span>
                    <span className="h-3.5 w-px bg-line" aria-hidden="true" />
                    <span>总分 <strong className="font-semibold text-ink">{formatFixedNumber(snapshot.total_score, 3)}</strong></span>
                    {snapshot.strategy_version && (
                      <>
                        <span className="h-3.5 w-px bg-line" aria-hidden="true" />
                        <span className="font-mono">版本 {snapshot.strategy_version}</span>
                      </>
                    )}
                    <span className="h-3.5 w-px bg-line" aria-hidden="true" />
                    <span>{WEIGHT_SOURCE_LABEL[snapshot.weight_source] ?? snapshot.weight_source}</span>
                  </div>
                )}
              </section>

              <section className="panel-surface p-5" aria-labelledby="candidate-mark-title">
                <div className="flex items-center gap-2"><Star size={16} strokeWidth={1.6} className="text-muted" aria-hidden="true" /><h2 className="text-base font-semibold text-ink" id="candidate-mark-title">候选标记与备注</h2></div>
                {snapshot ? <div className="mt-4 grid gap-3 sm:grid-cols-[180px_1fr_auto] sm:items-end">
                  <label className="field-label">个人标记<select className="field-input" value={userAction} onChange={(event) => setUserAction(event.target.value as CandidateAction | '')}><option value="">无标记</option><option value="WATCH">关注</option><option value="BOUGHT">已买入</option><option value="SKIPPED">跳过</option></select></label>
                  <label className="field-label">候选备注<textarea className="field-input min-h-11 resize-y py-2" value={userNote} maxLength={500} onChange={(event) => setUserNote(event.target.value)} placeholder="最多 500 字" /></label>
                  <button className="button-secondary" type="button" disabled={!ready || savingAction || userNote.length > 500} onClick={() => void saveCandidateMark()}>{savingAction ? '正在保存…' : '保存标记'}</button>
                  {actionError && <div className="sm:col-span-3"><ErrorBanner error={actionError} /></div>}
                  <p className="text-xs tabular-nums text-muted sm:col-span-3">{ACTION_LABEL[userAction as CandidateAction] ?? '无标记'} · {userNote.length}/500 字</p>
                </div> : <p className="mt-3 rounded-lg bg-surface px-3 py-3 text-xs text-muted">存在匹配快照时，可保存关注状态与个人备注。</p>}
              </section>
            </div>

            <div className="space-y-5">
              <section className="panel-surface p-5" aria-labelledby="risk-title">
                <div className="flex items-center gap-2"><ShieldAlert size={16} strokeWidth={1.6} className="text-muted" aria-hidden="true" /><h2 className="text-base font-semibold text-ink" id="risk-title">风险审计</h2><span className="ml-auto text-xs text-muted">按公告日 PIT 查询</span></div>
                {attributionQuery.isLoading && ready ? <div className="mt-4 text-xs text-muted">读取风险事件…</div> : attribution?.risk_tags.length ? <ul className="mt-4 space-y-2">{attribution.risk_tags.map((tag, index) => <li className="notice-strip" key={`${tag.code}-${tag.ann_date}-${index}`}><div className="flex items-center justify-between gap-2"><strong className="font-mono text-xs text-ink">{tag.code}</strong><span className="text-xs font-semibold text-warning-ink">{tag.severity}</span></div><p className="mt-1 text-xs leading-5 text-ink">{tag.summary}</p><p className="mt-1 text-xs tabular-nums text-muted">公告 {tag.ann_date ?? '—'} · 事件 {tag.event_date ?? '—'}</p></li>)}</ul> : <p className="mt-4 rounded-lg bg-surface px-3 py-3 text-xs text-muted" role="status">当前本地 PIT 风险事件为空。</p>}
              </section>

              <section className="panel-surface p-5" aria-labelledby="appearances-title">
                <div className="flex items-center gap-2"><FileClock size={16} strokeWidth={1.6} className="text-muted" aria-hidden="true" /><h2 className="text-base font-semibold text-ink" id="appearances-title">最近入选快照</h2></div>
                {attribution?.recent_appearances.length ? <div className="mt-3 grid gap-2 sm:grid-cols-2">{attribution.recent_appearances.slice(0, 10).map((item) => <AppearanceButton item={item} key={`${item.snapshot_id}-${item.trade_date}`} onClick={() => chooseAppearance(item)} />)}</div> : <p className="mt-3 rounded-lg bg-surface px-3 py-3 text-xs text-muted" role="status">暂无该证券的历史入选记录。</p>}
              </section>

              <section className="panel-surface p-5" aria-labelledby="related-trades-title">
                <div className="flex items-center justify-between gap-3"><div className="flex items-center gap-2"><Activity size={16} strokeWidth={1.6} className="text-muted" aria-hidden="true" /><h2 className="text-base font-semibold text-ink" id="related-trades-title">个人交易记录</h2></div><button className="text-xs font-semibold text-tide-ink hover:underline" type="button" onClick={() => onCreateJournalDraft({ tsCode: selectedCode, ...(context?.snapshotId !== undefined ? { snapshotId: context.snapshotId } : {}), ...(markDate ? { signalDate: markDate } : {}) })} disabled={!ready}>记一笔</button></div>
                {attribution?.related_trades.length ? <ul className="mt-3 divide-y divide-line">{attribution.related_trades.map((trade) => <li className="flex items-center justify-between gap-3 py-2.5 text-xs tabular-nums" key={trade.id}><span>{trade.entry_date} · {trade.exit_date ? '已平仓' : '持仓中'} · {formatNullableNumber(trade.entry_shares, 0)} 股</span><span className={`font-semibold ${changeTone(trade.realized_return_pct)}`}>{formatFixedPercent(trade.realized_return_pct)}</span></li>)}</ul> : <p className="mt-3 rounded-lg bg-surface px-3 py-3 text-xs text-muted" role="status">暂无该证券的人工交易记录。</p>}
              </section>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
