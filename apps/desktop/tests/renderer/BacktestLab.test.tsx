import './dialog-test-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { components } from '../../src/shared/api-types';
import type { StockContext } from '../../src/renderer/lib/navigation';
import { ApiRequestError } from '../../src/renderer/lib/api-client';
import { BacktestLabPage } from '../../src/renderer/pages/BacktestLab';
import { buildNavChartOption, buildRegimeSegments, chartHasFiniteNav } from '../../src/renderer/pages/BacktestLab/chart-utils';

const chartMocks = vi.hoisted(() => {
  const buildChart = () => ({
    setOption: vi.fn(), clear: vi.fn(), resize: vi.fn(), convertToPixel: vi.fn((_axis: unknown, _base: unknown) => 80),
    dispose: vi.fn(), isDisposed: vi.fn(() => false),
  });
  const chart = buildChart();
  const quantileChart = buildChart();
  const resolveChart = (element: HTMLElement) => element.getAttribute('aria-label') === '分位组超额收益柱状图'
    ? quantileChart : chart;
  return { chart, quantileChart, resolveChart, init: vi.fn(resolveChart) };
});

vi.mock('echarts/core', () => ({ init: chartMocks.init, use: vi.fn() }));

vi.mock('../../src/renderer/lib/job-store', () => ({
  jobStore: { trackJob: vi.fn(), cancelJob: vi.fn() },
  useJobStore: () => ({ engine: { status: 'READY', message: null }, jobs: [] }),
}));

type NavPoint = components['schemas']['BacktestNavPoint'];
type QuantileRow = components['schemas']['BacktestQuantileRow'];

const navItem = (tradeDate: string, regime: string | null, nav: number | null, benchmarkNav: number | null): NavPoint => ({
  trade_date: tradeDate,
  signal_date: tradeDate,
  signal_regime: regime,
  cash: 0,
  market_value: 0,
  equity: 0,
  nav,
  positions: 0,
  pending_sells: 0,
  drawdown: 0,
  benchmark_nav: benchmarkNav,
});

const quantile = (scope: string, segment: string, q = 1): QuantileRow => ({
  universe: 'tradable', scope, segment, horizon: 5, quantile: q, observations: 12,
  mean_return: 0.03, mean_excess_return: 0.01, win_rate: 0.55, profit_loss_ratio: 1.2,
  monotonicity: 0.4, rank_ic: 0.08, icir: 0.5,
});

const detail: components['schemas']['BacktestDetailResponse'] = {
  run_id: 'run-001', strategy_id: 'a_share_mf_focus_v3', strategy_version: '1',
  start_date: '2025-01-01', end_date: '2025-03-31', created_at: '2025-04-01T08:30:00Z',
  audit: {
    total_return: 0.12, total_turnover: 1.4, trade_count: 32,
    total_commission: 120, total_stamp_duty: 80, estimated_slippage_cost: 45,
    active_signal_days: 40, empty_signal_days: 2,
    factor_coverage_summary: { roe_ttm: { average: 0.62, minimum: 0.4, sample_days: 40 } },
    blocked_buy_limit_up: 3,
  },
  kpis: { annualized_return: 0.42, max_drawdown: -0.15, sharpe_ratio: 1.2, win_rate: 0.53 },
  diagnostic_warnings: [{ code: 'LOW_FACTOR_COVERAGE', severity: 'warning', message: 'ROE 因子覆盖率偏低。' }],
};

const trade: components['schemas']['BacktestTrade'] = {
  trade_date: '2025-02-03', signal_date: '2025-01-24', ts_code: '600001.SH', side: 'BUY',
  reason: 'TOP_RANK', rank_no: 1, adj_shares: 100, raw_open: 10, fill_price: 10.02,
  gross_value: 1002, commission: 5, stamp_duty: 0, cash_change: -1007, name: '龙头科技',
};

function defaultApi() {
  return {
    getSystemStatus: vi.fn(async () => ({ data: {
      workspace_dir: 'workspace', schema_version: 3, tushare_configured: true,
      market_date_bounds: { start: '2024-01-02', end: '2025-03-31' }, latest_regime_date: null,
      latest_regime: null, active_jobs_count: 0,
    } })),
    listStrategies: vi.fn(async () => ({ data: { items: [{ id: 'a_share_mf_focus_v3', version: '1', is_builtin: true, is_active: true, content_hash: 'abc' }], total: 1 } })),
    listBacktests: vi.fn(async () => ({ data: { items: [{ run_id: 'run-001', strategy_id: 'a_share_mf_focus_v3', strategy_version: '1', start_date: '2025-01-01', end_date: '2025-03-31', total_return: 0.12, total_turnover: 1.4, trade_count: 32, pit_mode: null, has_delisted_data: null, created_at: '2025-04-01T08:30:00Z' }], total: 1, limit: 10, offset: 0 } })),
    getBacktestDetail: vi.fn(async (runId?: string) => ({ data: { ...detail, run_id: runId ?? detail.run_id } })),
    getBacktestNav: vi.fn(async (_runId: string, query?: { benchmark?: '000300.SH' | '000985.CSI' }) => {
      const benchmark = query?.benchmark ?? '000300.SH';
      const benchmarkNav = benchmark === '000985.CSI' ? [0.98, 1.02] : [0.99, 1.01];
      return { data: {
        run_id: _runId, total: 2, benchmark,
        items: [
          navItem('2025-01-02', 'BULL_LARGE', 1, benchmarkNav[0] ?? null),
          navItem('2025-01-03', 'BULL_LARGE', 1.01, benchmarkNav[1] ?? null),
        ],
      } };
    }),
    getBacktestQuantiles: vi.fn(async (_runId: string, query?: { scope?: string }) => ({ data: { total: 2, items: query?.scope === 'REGIME' ? [quantile('REGIME', 'BULL_LARGE'), quantile('REGIME', 'OSC_SMALL', 2)] : [quantile('ALL', 'ALL')] } })),
    listStockDirectory: vi.fn(async () => ({ data: { items: [
      { ts_code: '600001.SH', name: '龙头科技', is_delisted: false },
    ] } })),
    listBacktestTrades: vi.fn(async () => ({ data: { items: [trade], total: 1, limit: 10, offset: 0 } })),
    startBacktest: vi.fn(),
    getSystemHealth: vi.fn(), getJob: vi.fn(), cancelJob: vi.fn(), getDataCoverage: vi.fn(), startDataSync: vi.fn(),
    getLatestRegime: vi.fn(), runScreening: vi.fn(), listScreeningSnapshots: vi.fn(), getScreeningSnapshot: vi.fn(),
  };
}

function renderPage(
  api = defaultApi(),
  onOpenStock?: (context: StockContext) => void,
  backtestPreset?: { strategyId: string } | null,
  onConsumeBacktestPreset?: () => void,
) {
  Object.defineProperty(window, 'tideseeker', {
    configurable: true,
    value: { api, engine: { getLifecycleState: vi.fn(), restart: vi.fn(), onLifecycleChange: vi.fn(() => () => {}) } },
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0, staleTime: 0 } } });
  return {
    ...render(<QueryClientProvider client={client}><BacktestLabPage
      {...(onOpenStock ? { onOpenStock } : {})}
      {...(backtestPreset ? { backtestPreset } : {})}
      {...(onConsumeBacktestPreset ? { onConsumeBacktestPreset } : {})}
    /></QueryClientProvider>),
    api,
    client,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
});

afterEach(() => {
  cleanup();
});

describe('BacktestLab chart diagnostics', () => {
  it('warns when financial reports are missing and preserves rebalance overrides', async () => {
    const api = defaultApi();
    api.listStrategies.mockResolvedValue({ data: {
      items: ['a_share_mf_focus_v3', 'a_share_st_focus_v2'].map((id) => ({
        id, version: id.endsWith('_v3') ? '3' : '2', is_builtin: true, is_active: true, content_hash: 'abc',
      })), total: 2,
    } });
    api.getDataCoverage.mockResolvedValue({ data: { financial_pit: { covered_sessions: 0 } } });
    api.getBacktestDetail.mockResolvedValue({ data: { ...detail, audit: {
      ...detail.audit, initial_cash: 10000,
      entry_regime_attribution: { BULL_SMALL: { closed: 12, open: 1, realized_pnl: -456.78 } },
    } } });
    renderPage(api, undefined, { strategyId: 'a_share_mf_focus_v3' });
    expect(await screen.findByText(/本地暂无生效财报/)).toBeTruthy();
    expect(screen.getByLabelText('策略')).toHaveProperty('value', 'a_share_mf_focus_v3');
    fireEvent.click(screen.getByRole('button', { name: '组合成本与约束' }));
    fireEvent.change(screen.getByPlaceholderText('默认 20 日'), { target: { value: '12' } });
    expect(screen.getByText(/定期调仓间隔为 12 个交易日/)).toBeTruthy();
    expect(await screen.findByText('2.45%')).toBeTruthy();
    expect(within(screen.getByRole('region', { name: '买入状态归因' })).getByText('-456.78')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '开始回测' }));
    expect(api.startBacktest).toHaveBeenCalledWith(expect.objectContaining({
      strategy_id: 'a_share_mf_focus_v3', settings: { rebalance_period_days: 12 },
    }));
  });

  it('shows 5-day default interval notice for short-term focus V2', async () => {
    const api = defaultApi();
    api.listStrategies.mockResolvedValue({ data: {
      items: ['a_share_mf_focus_v3', 'a_share_st_focus_v2'].map((id) => ({
        id, version: id.endsWith('_v3') ? '3' : '2', is_builtin: true, is_active: true, content_hash: 'abc',
      })), total: 2,
    } });
    api.getDataCoverage.mockResolvedValue({ data: { financial_pit: { covered_sessions: 0 } } });
    renderPage(api, undefined, { strategyId: 'a_share_st_focus_v2' });
    expect(await screen.findByText(/短线宏观自适应聚焦/)).toBeTruthy();
    expect(screen.getByText(/默认调仓间隔为 5 个交易日/)).toBeTruthy();
  });

  it('uses a directory match for bare codes and submits the reason as one exact filter', async () => {
    const { api } = renderPage();
    const trades = within(await screen.findByRole('region', { name: '成交明细' }));
    await trades.findByText('龙头科技');
    const code = trades.getByLabelText('证券代码');
    fireEvent.change(code, { target: { value: '600001' } });
    fireEvent.keyDown(code, { key: 'Enter' });
    await waitFor(() => expect(api.listBacktestTrades).toHaveBeenLastCalledWith('run-001',
      expect.objectContaining({ ts_code: '600001.SH', offset: 0 })));
    const previous = api.listBacktestTrades.mock.calls.length;
    fireEvent.change(trades.getByLabelText('成交原因'), { target: { value: 'TOP' } });
    fireEvent.change(trades.getByLabelText('成交原因'), { target: { value: 'TOP_RANK' } });
    expect(api.listBacktestTrades.mock.calls).toHaveLength(previous);
    fireEvent.click(trades.getByRole('button', { name: '筛选成交' }));
    await waitFor(() => expect(api.listBacktestTrades).toHaveBeenLastCalledWith('run-001',
      expect.objectContaining({ ts_code: '600001.SH', reason: 'TOP_RANK', offset: 0 })));
  });

  it('consumes an incoming strategy preset and selects it for a new backtest', async () => {
    const api = defaultApi();
    api.listStrategies = vi.fn(async () => ({ data: {
      items: [
        { id: 'a_share_mf_focus_v3', version: '1', is_builtin: true, is_active: true, content_hash: 'abc' },
        { id: 'custom_alpha', version: '1', is_builtin: false, is_active: true, content_hash: 'def' },
      ],
      total: 2,
    } }));
    const onConsume = vi.fn();
    renderPage(api, undefined, { strategyId: 'custom_alpha' }, onConsume);

    expect(await screen.findByLabelText('策略')).toHaveProperty('value', 'custom_alpha');
    await waitFor(() => expect(onConsume).toHaveBeenCalledOnce());
  });

  it('shows a neutral label for the first nav point without a signal date or regime', () => {
    const point = { ...navItem('2025-01-02', null, 1, null), signal_date: null };
    const option = buildNavChartOption([point]);
    const tooltip = option.tooltip as { formatter?: (input: unknown) => string };
    const text = tooltip.formatter?.([{ axisValue: '2025-01-02', seriesName: '策略净值', data: 1 }]);
    expect(text).toContain('信号日：—');
    expect(text).toContain('生效信号状态：暂无状态');
  });

  it('creates continuous regime markArea bands from the sampled sequence', () => {
    const sampled = [
      navItem('2025-01-02', 'BULL_LARGE', 1, 1),
      navItem('2025-01-10', 'BULL_LARGE', 1.1, 1.02),
      navItem('2025-01-20', 'OSC_SMALL', 1.05, 1.01),
      navItem('2025-01-31', 'OSC_SMALL', 1.08, null),
      navItem('2025-02-03', 'BEAR_RISK_OFF', 1.02, 1.03),
    ];
    expect(buildRegimeSegments(sampled)).toEqual([
      { regime: 'BULL_LARGE', startDate: '2025-01-02', endDate: '2025-01-10', startIndex: 0, endIndex: 1, startCoord: 0, endCoord: 1.5 },
      { regime: 'OSC_SMALL', startDate: '2025-01-20', endDate: '2025-01-31', startIndex: 2, endIndex: 3, startCoord: 1.5, endCoord: 3.5 },
      { regime: 'BEAR_RISK_OFF', startDate: '2025-02-03', endDate: '2025-02-03', startIndex: 4, endIndex: 4, startCoord: 3.5, endCoord: 4 },
    ]);
    expect(buildRegimeSegments(sampled, { boundaryGap: true }).map(({ startCoord, endCoord }) => [startCoord, endCoord])).toEqual([
      [-0.5, 1.5],
      [1.5, 3.5],
      [3.5, 4.5],
    ]);
    const option = buildNavChartOption(sampled);
    const chart = option as { series?: Array<{ markArea?: { data?: unknown[] } }> };
    expect(chart.series?.[0]?.markArea?.data).toHaveLength(3);
    expect(chart.series?.[1]?.markArea?.data).toBeUndefined();
    expect(chart.series?.[2]?.markArea?.data).toHaveLength(3);
  });

  it('keeps empty, one-point, and missing-benchmark series within finite axes', () => {
    const empty = buildNavChartOption([]);
    expect(chartHasFiniteNav([])).toBe(false);
    const emptyChart = empty as { yAxis?: Array<{ min?: number; max?: number }> };
    expect(emptyChart.yAxis?.[0]).toMatchObject({ min: 0, max: 1 });

    const single = [navItem('2025-02-03', 'BULL_SMALL', 1, null)];
    const option = buildNavChartOption(single);
    expect(chartHasFiniteNav(single)).toBe(true);
    const singleChart = option as {
      series?: Array<{ data?: unknown[]; showSymbol?: boolean; connectNulls?: boolean }>;
      yAxis?: Array<{ min?: number; max?: number }>;
    };
    expect(singleChart.series?.[0]).toMatchObject({ data: [1], showSymbol: true });
    expect(singleChart.series?.[1]).toMatchObject({ data: [null], connectNulls: false, showSymbol: true });
    expect(Number.isFinite(singleChart.yAxis?.[0]?.min)).toBe(true);
    expect(Number.isFinite(singleChart.yAxis?.[0]?.max)).toBe(true);
    expect((singleChart.yAxis?.[0]?.max ?? 0) > (singleChart.yAxis?.[0]?.min ?? 0)).toBe(true);
  });

  it('keeps small drawdowns distinct from zero and skips padded endpoints', () => {
    const option = buildNavChartOption([
      navItem('2025-02-03', 'BULL_SMALL', 1, null),
      { ...navItem('2025-02-04', 'BULL_SMALL', 0.99985, null), drawdown: -0.00015 },
    ]);
    const { yAxis } = option as { yAxis: Array<{ axisLabel: { formatter: (v: number) => string } }> };
    expect(yAxis[0]?.axisLabel).toMatchObject({ showMinLabel: false, showMaxLabel: false });
    expect(yAxis[0]?.axisLabel.formatter(0.99985)).toBe('0.99985');
    expect(yAxis[1]?.axisLabel.formatter(-0.00015)).toBe('-0.015%');
    expect(yAxis[1]?.axisLabel.formatter(0)).toBe('0%');
  });

  it('escapes dynamic chart tooltip text', () => {
    const option = buildNavChartOption([
      { ...navItem('<img src=x>', '<script>alert(1)</script>', 1, 1), signal_date: '<b>signal</b>' },
    ]);
    const tooltip = option.tooltip as { formatter?: (input: unknown) => string };
    const text = tooltip.formatter?.([{ axisValue: '<img src=x>', seriesName: '<svg>', data: 1 }]);
    expect(text).toContain('&lt;img src=x&gt;');
    expect(text).toContain('&lt;script&gt;alert(1)&lt;/script&gt;');
    expect(text).not.toContain('<script>');
  });

  it('uses distinct shade colors for all five regime variants', () => {
    const points = [
      navItem('2025-01-02', 'BULL_LARGE', 1, null),
      navItem('2025-01-03', 'BULL_SMALL', 1, null),
      navItem('2025-01-04', 'OSC_LARGE', 1, null),
      navItem('2025-01-05', 'OSC_SMALL', 1, null),
      navItem('2025-01-06', 'BEAR_RISK_OFF', 1, null),
    ];
    const option = buildNavChartOption(points) as { series?: Array<{ markArea?: { data?: Array<[unknown, unknown]> } }> };
    const areas = option.series?.[0]?.markArea?.data ?? [];
    const colors = areas.map((area) => (area[0] as { itemStyle: { color: string } }).itemStyle.color);
    expect(new Set(colors).size).toBe(5);
  });
});

describe('BacktestLab workflow', () => {

  it('moves the selected run only after confirmation, repairs the last page, and restores it', async () => {
    const base = defaultApi();
    const sample = (await base.listBacktests()).data.items[0]!;
    let removed = false;
    const api = {
      ...base,
      listBacktests: vi.fn(async ({ offset = 0, archived = false }: { offset?: number; archived?: boolean } = {}) => {
        const last = { ...sample, run_id: 'last', record_revision: removed ? 1 : 0 };
        const runs = Array.from({ length: 10 }, (_, i) => ({ ...sample, run_id: `regular-${i}` }));
        const source = archived ? (removed ? [last] : []) : (removed ? runs : [...runs, last]);
        return { data: { items: source.slice(offset, offset + 10), total: source.length, limit: 10, offset } };
      }),
      setBacktestArchive: vi.fn(async (_id: string, body: { archived: boolean }) => {
        removed = body.archived;
        return { data: { record_revision: removed ? 1 : 2, archived_at: removed ? '2026-01-01' : null } };
      }),
    };
    const native = vi.spyOn(window, 'confirm');
    renderPage(api);
    const history = within(await screen.findByRole('region', { name: '历史运行' }));
    fireEvent.click(await history.findByRole('button', { name: '下一页' }));
    const remove = await history.findByRole('button', { name: '移入回收站' });
    await waitFor(() => expect(remove).toHaveProperty('disabled', false));
    remove.focus();
    fireEvent.click(remove);
    const dialog = screen.getByRole('alertdialog', { name: '将回测移入回收站？' });
    expect(dialog.textContent).toContain('last');
    expect(native).not.toHaveBeenCalled();
    const cancel = within(dialog).getByRole('button', { name: '取消' });
    const accept = within(dialog).getByRole('button', { name: '移入回收站' });
    expect(document.activeElement).toBe(cancel);
    fireEvent.keyDown(cancel, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(accept);
    fireEvent.keyDown(accept, { key: 'Tab' });
    expect(document.activeElement).toBe(cancel);
    fireEvent(dialog, new Event('cancel', { cancelable: true }));
    expect(document.activeElement).toBe(remove);
    expect(api.setBacktestArchive).not.toHaveBeenCalled();
    fireEvent.click(remove);
    fireEvent.click(within(screen.getByRole('alertdialog')).getByText('移入回收站'));
    await history.findByText('1–10 / 10');
    expect(api.setBacktestArchive).toHaveBeenCalledWith('last', { archived: true, expected_revision: 0 });
    await waitFor(() => expect(api.getBacktestDetail).toHaveBeenLastCalledWith('regular-0'));
    fireEvent.click(history.getByRole('button', { name: '回收站' }));
    const restore = await history.findByRole('button', { name: '恢复当前' });
    await waitFor(() => expect(restore).toHaveProperty('disabled', false));
    fireEvent.click(restore);
    await history.findByText('回收站中没有符合条件的记录。');
    expect(api.setBacktestArchive).toHaveBeenLastCalledWith('last', { archived: false, expected_revision: 1 });
    expect(screen.getByText('选择一条回测运行')).toBeTruthy();
  });

  it('keeps the report mounted and inert through list refresh and a slower replacement chart', async () => {
    const base = defaultApi();
    const sample = (await base.listBacktests()).data.items[0]!;
    const next = { ...sample, run_id: 'run-002' };
    let moved = false;
    let releaseList!: () => void;
    let releaseNav!: () => void;
    const pendingList = new Promise<void>((resolve) => { releaseList = resolve; });
    const pendingNav = new Promise<void>((resolve) => { releaseNav = resolve; });
    const api = {
      ...base,
      listBacktests: vi.fn(async () => {
        if (moved) await pendingList;
        const items = moved ? [next] : [sample, next];
        return { data: { items, total: items.length, limit: 10, offset: 0 } };
      }),
      setBacktestArchive: vi.fn(async () => {
        moved = true;
        return { data: { record_revision: 1, archived_at: '2026-01-01' } };
      }),
      getBacktestDetail: vi.fn(async (runId?: string) => ({ data: { ...detail, run_id: runId ?? detail.run_id } })),
      getBacktestNav: vi.fn(async (runId: string) => {
        if (runId === next.run_id) await pendingNav;
        return base.getBacktestNav(runId);
      }),
    };
    renderPage(api);
    const history = within(screen.getByRole('region', { name: '历史运行' }));
    const report = screen.getByRole('region', { name: '回测诊断与可视化工作区' });
    const chart = await screen.findByRole('img', { name: /策略净值、基准净值/ });
    fireEvent.click(history.getByText('移入回收站'));
    fireEvent.click(within(screen.getByRole('alertdialog')).getByText('移入回收站'));
    await waitFor(() => expect(report.hasAttribute('inert')).toBe(true));
    expect(report.contains(chart)).toBe(true);
    releaseList();
    await waitFor(() => expect(api.getBacktestNav).toHaveBeenCalledWith(next.run_id, expect.anything()));
    expect(report.hasAttribute('inert')).toBe(true);
    expect(report.contains(chart)).toBe(true);
    expect(within(report).getByText('run-001')).toBeTruthy();
    expect(history.queryByText('移入回收站')).toBeNull();
    releaseNav();
    await within(report).findByText('run-002');
    expect(report.contains(chart)).toBe(true);
    expect(report.hasAttribute('inert')).toBe(false);
    expect(within(report).queryByText('run-001')).toBeNull();
    expect(history.getByText('移入回收站')).toHaveProperty('disabled', false);
  });

  it('keeps the selected record and explains an in-flight rejection', async () => {
    const api = { ...defaultApi(), setBacktestArchive: vi.fn(async () => ({ error: {
      code: 'CONFLICT', message: 'Wait', details: { reason: 'BACKTEST_IN_PROGRESS' },
    } })) };
    renderPage(api);
    fireEvent.click(await screen.findByRole('button', { name: '移入回收站' }));
    fireEvent.click(within(screen.getByRole('alertdialog')).getByText('移入回收站'));
    expect(await screen.findByText(/该策略的回测正在运行或排队/)).toBeTruthy();
    expect(screen.getByRole('button', { name: /a_share_mf_focus_v3 · 1/ }).getAttribute('aria-pressed')).toBe('true');
  });

  it('never deletes an automatic preview and stops a page batch at the first conflicting revision', async () => {
    const base = defaultApi();
    const sample = (await base.listBacktests()).data.items[0]!;
    let rows = ['first', 'second', 'third'].map((run_id, i) => ({
      ...sample, run_id, archived_at: '2026-02-01', record_revision: i + 3,
    }));
    const api = {
      ...base,
      listBacktests: vi.fn(async ({ archived = false }: { archived?: boolean } = {}) => {
        const items = archived ? rows : [];
        return { data: { items, total: items.length, limit: 10, offset: 0 } };
      }),
      deleteBacktest: vi.fn(async (id: string) => {
        if (id === 'second') return { error: { code: 'CONFLICT', message: 'conflict', details: { reason: 'STALE_RECORD' } } };
        rows = rows.filter((run) => run.run_id !== id);
        return { data: { id, deleted: true } };
      }),
    };
    renderPage(api);
    expect(screen.queryByText(/永久删除/)).toBeNull();
    fireEvent.click(await screen.findByText('回收站'));
    const all = await screen.findByLabelText('全选本页');
    expect(screen.getByText('永久删除（0）')).toHaveProperty('disabled', true);
    fireEvent.click(screen.getByLabelText(/勾选回测 .*third/));
    fireEvent.click(screen.getByText('永久删除（1）'));
    const dialog = screen.getByRole('alertdialog');
    expect(dialog.textContent).toContain('third');
    expect(dialog.textContent).not.toContain('first');
    expect(dialog.textContent).toContain('无法恢复');
    fireEvent.click(within(dialog).getByText('取消'));
    expect(api.deleteBacktest).not.toHaveBeenCalled();
    fireEvent.click(all);
    fireEvent.click(screen.getByText('永久删除（3）'));
    fireEvent.click(within(screen.getByRole('alertdialog')).getByText('永久删除'));
    await screen.findByText(/确认已删除 1\/3 条.*记录已变更/);
    expect(api.deleteBacktest.mock.calls).toEqual([['first', { expected_revision: 3 }], ['second', { expected_revision: 4 }]]);
    await waitFor(() => expect(screen.queryByLabelText(/勾选回测 .*first/)).toBeNull());
    expect(screen.getByText('永久删除（0）')).toHaveProperty('disabled', true);
    fireEvent.click(screen.getByLabelText(/勾选回测 .*third/));
    fireEvent.click(screen.getByText('永久删除（1）'));
    fireEvent.click(within(screen.getByRole('alertdialog')).getByText('永久删除'));
    await screen.findByText('已永久删除 1 条回测记录。');
    expect(api.deleteBacktest).toHaveBeenLastCalledWith('third', { expected_revision: 5 });
  });

  it('does not reuse an older selection or advance after a mismatched deletion response', async () => {
    const base = defaultApi();
    const sample = (await base.listBacktests()).data.items[0]!;
    let revision = 1;
    const api = {
      ...base,
      listBacktests: vi.fn(async ({ archived = false }: { archived?: boolean } = {}) => {
        const items = archived ? ['first', 'second'].map((id) => ({
          ...sample, run_id: id, archived_at: '2026-01-01', record_revision: revision,
        })) : [];
        return { data: { items, total: items.length, limit: 10, offset: 0 } };
      }),
      deleteBacktest: vi.fn(async () => ({ data: { id: 'other', deleted: true } })),
    };
    renderPage(api);
    fireEvent.click(await screen.findByText('回收站'));
    const all = await screen.findByLabelText('全选本页');
    fireEvent.click(all);
    revision++;
    fireEvent.click(screen.getByLabelText('刷新历史回测'));
    await screen.findByText('永久删除（0）');
    fireEvent.click(all);
    fireEvent.click(screen.getByText('永久删除（2）'));
    fireEvent.click(within(screen.getByRole('alertdialog')).getByText('永久删除'));
    await screen.findByText(/确认已删除 0\/2 条.*未能确认删除结果/);
    expect(api.deleteBacktest.mock.calls).toEqual([['first', { expected_revision: 2 }]]);
  });

  it('shows the normal empty state when there are no saved runs', async () => {
    const api = defaultApi();
    api.listBacktests.mockResolvedValue({ data: { items: [], total: 0, limit: 10, offset: 0 } });
    renderPage(api);

    expect(await screen.findByText('选择一条回测运行')).toBeTruthy();
    expect(screen.queryByText('本地回测产物目录已缺失')).toBeNull();
  });

  it('initializes ECharts after the nav chart appears following its loading state', async () => {
    const api = defaultApi();
    let resolveNav!: (value: Awaited<ReturnType<typeof api.getBacktestNav>>) => void;
    api.getBacktestNav.mockImplementation(() => new Promise((resolve) => { resolveNav = resolve; }));
    renderPage(api);

    expect(await screen.findByText('读取净值序列…')).toBeTruthy();
    await waitFor(() => expect(api.getBacktestNav).toHaveBeenCalledWith('run-001', {
      benchmark: '000300.SH', downsample: 1000,
    }));
    await waitFor(() => expect(chartMocks.init).toHaveBeenCalledOnce());
    const initsBeforeNav = chartMocks.init.mock.calls.length;

    resolveNav({ data: {
      run_id: 'run-001', total: 2, benchmark: '000300.SH',
      items: [navItem('2025-01-02', 'BULL_LARGE', 1, null), navItem('2025-01-03', 'BULL_LARGE', 1.01, null)],
    } });
    await waitFor(() => expect(chartMocks.init).toHaveBeenCalledTimes(initsBeforeNav + 1));
    await waitFor(() => {
      const options = chartMocks.chart.setOption.mock.calls.map(([option]) => option as { series?: Array<{ data?: unknown[] }> });
      expect(options.some((option) => option.series?.[0]?.data?.[0] === 1
        && option.series?.[0]?.data?.[1] === 1.01)).toBe(true);
    });
  });

  it('renders the selected run chart and switches the benchmark legend to 中证全指', async () => {
    const api = defaultApi();
    renderPage(api);

    await waitFor(() => expect(api.getBacktestDetail).toHaveBeenCalledWith('run-001'));
    await waitFor(() => expect(chartMocks.init).toHaveBeenCalled());
    await waitFor(() => expect(chartMocks.chart.setOption).toHaveBeenCalled());
    await waitFor(() => {
      const options = chartMocks.chart.setOption.mock.calls.map(([option]) => option as { series?: Array<{ data?: unknown[] }> });
      expect(options.some((option) => option.series?.[0]?.data?.[0] === 1
        && option.series?.[0]?.data?.[1] === 1.01)).toBe(true);
    });

    const nav = screen.getByRole('region', { name: '策略净值、基准与市场状态' });
    const costs = screen.getByRole('region', { name: '交易摩擦与约束' });
    expect(nav.compareDocumentPosition(costs) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(nav).getByRole('button', { name: '沪深 300', pressed: true })).toBeTruthy();
    fireEvent.click(within(nav).getByRole('button', { name: '中证全指', pressed: false }));
    expect(await within(nav).findByRole('button', { name: '中证全指', pressed: true })).toBeTruthy();
    await waitFor(() => expect(api.getBacktestNav).toHaveBeenCalledWith('run-001', {
      benchmark: '000985.CSI', downsample: 1000,
    }));
    await waitFor(() => {
      const options = chartMocks.chart.setOption.mock.calls.map(([option]) => option as { series?: Array<{ data?: unknown[] }> });
      expect(options.some((option) => option.series?.[1]?.data?.[0] === 0.98
        && option.series?.[1]?.data?.[1] === 1.02)).toBe(true);
    });
    expect(screen.getAllByText('中证全指').length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText(/中证\s*1000/)).toBeNull();
  });

  it('shows API diagnostics and trade names from the real response shape', async () => {
    renderPage();
    expect(await screen.findByText('LOW_FACTOR_COVERAGE')).toBeTruthy();
    expect(screen.getByText('ROE 因子覆盖率偏低。')).toBeTruthy();
    expect(await screen.findByText('龙头科技')).toBeTruthy();
    expect(screen.getByText('估算总摩擦')).toBeTruthy();
  });

  it('keeps all diagnostics in a keyboard-scrollable list without replacing the chart', async () => {
    const api = defaultApi();
    const warnings = Array.from({ length: 20 }, (_, i) => ({
      code: 'LOW_FACTOR_COVERAGE', severity: 'warning', message: `因子 ${i} 的覆盖不足`,
    }));
    api.getBacktestDetail.mockResolvedValue({ data: { ...detail, diagnostic_warnings: warnings } });
    renderPage(api);
    const list = await screen.findByRole('list', { name: '诊断明细' });
    expect(list.tabIndex).toBe(0);
    expect(within(list).getAllByRole('listitem')).toHaveLength(warnings.length);
    expect(within(list).getByText('因子 19 的覆盖不足')).toBeTruthy();
    expect(await screen.findByRole('img', { name: /策略净值、基准净值/ })).toBeTruthy();
  });

  it('opens the linked stock attribution context from a trade code', async () => {
    const onOpenStock = vi.fn();
    renderPage(defaultApi(), onOpenStock);
    const code = await screen.findByRole('button', { name: '600001.SH' });
    fireEvent.click(code);
    expect(onOpenStock).toHaveBeenCalledWith({
      tsCode: '600001.SH', strategyId: 'a_share_mf_focus_v3', tradeDate: '2025-01-24', source: 'backtest', returnTo: 'backtest',
    });
  });

  it('shows a dedicated card when the saved artifact directory is missing', async () => {
    const api = defaultApi();
    api.getBacktestDetail.mockResolvedValue({ error: { code: 'ARTIFACT_MISSING', message: 'missing', details: null } } as never);
    renderPage(api);
    expect(await screen.findByText('本地回测产物目录已缺失')).toBeTruthy();
    expect(screen.getByRole('button', { name: '返回历史运行' })).toBeTruthy();
  });

  it('uses the run version even after the strategy is edited', async () => {
    const api = defaultApi();
    api.listStrategies.mockResolvedValue({ data: { items: [
      { id: 'a_share_mf_focus_v3', version: '2', is_builtin: true, is_active: true, content_hash: 'new' },
    ], total: 1 } });
    renderPage(api);
    expect(await screen.findByRole('heading', { name: 'a_share_mf_focus_v3 · 1' })).toBeTruthy();
    expect(screen.getByRole('button', { name: /a_share_mf_focus_v3 · 1/ })).toBeTruthy();
  });

  it('does not merge identically numbered quantiles or take the first IC across segments', async () => {
    const api = defaultApi();
    api.getBacktestQuantiles.mockImplementation(async () => ({ data: { total: 2, items: [
      { ...quantile('YEAR', '2023'), rank_ic: 0.1234 },
      { ...quantile('YEAR', '2024'), rank_ic: 0.4321 },
    ] } }));
    renderPage(api);
    fireEvent.change(await screen.findByLabelText('分层范围'), { target: { value: 'YEAR' } });
    const panel = within(await screen.findByRole('region', { name: '分层统计与风格分拆' }));
    await panel.findByRole('option', { name: '2024' });
    expect(panel.queryByText('0.1234')).toBeNull();
    expect(panel.queryByRole('img')).toBeNull();
    fireEvent.change(panel.getByLabelText('分层区段'), { target: { value: '2024' } });
    expect(panel.getByText('0.4321')).toBeTruthy();
    expect(panel.getAllByText('Q1')).toHaveLength(1);
    expect(panel.getByRole('img')).toBeTruthy();
  });

  it('derives quantile segments from the response and resets them after scope changes', async () => {
    renderPage();
    const scope = await screen.findByLabelText('分层范围');
    const segment = screen.getByLabelText('分层区段') as HTMLSelectElement;
    await waitFor(() => expect(within(segment).getByRole('option', { name: 'ALL' })).toBeTruthy());
    fireEvent.change(scope, { target: { value: 'REGIME' } });
    await waitFor(() => expect(within(segment).getByRole('option', { name: 'BULL_LARGE' })).toBeTruthy());
    fireEvent.change(segment, { target: { value: 'BULL_LARGE' } });
    expect(segment.value).toBe('BULL_LARGE');
    fireEvent.change(scope, { target: { value: 'YEAR' } });
    await waitFor(() => expect(segment.value).toBe(''));
  });

  it('keeps the report and charts mounted without flashing loading states when switching runs', async () => {
    const base = defaultApi();
    const firstRun = (await base.listBacktests()).data.items[0]!;
    const secondRun = { ...firstRun, run_id: 'run-002', strategy_id: 'smoke_test_v1', total_return: -0.0209 };
    let resolveSecondDetail!: (value: { data: components['schemas']['BacktestDetailResponse'] }) => void;
    let resolveSecondNav!: (value: { data: components['schemas']['BacktestNavResponse'] }) => void;
    const api = {
      ...base,
      listBacktests: vi.fn(async () => ({ data: { items: [firstRun, secondRun], total: 2, limit: 10, offset: 0 } })),
      getBacktestDetail: vi.fn((runId?: string) => (runId === 'run-002'
        ? new Promise<{ data: components['schemas']['BacktestDetailResponse'] }>((resolve) => { resolveSecondDetail = resolve; })
        : Promise.resolve({ data: detail }))),
      getBacktestNav: vi.fn((runId: string, query?: { benchmark?: '000300.SH' | '000985.CSI' }) => (runId === 'run-002'
        ? new Promise<{ data: components['schemas']['BacktestNavResponse'] }>((resolve) => { resolveSecondNav = resolve; })
        : base.getBacktestNav(runId, query))),
    };

    renderPage(api);
    const report = await screen.findByRole('region', { name: '回测诊断与可视化工作区' });
    const navChart = await within(report).findByRole('img', { name: /策略净值、基准净值/ });
    expect(within(report).getByText('run-001')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /smoke_test_v1 · 1/ }));
    await waitFor(() => expect(api.getBacktestDetail).toHaveBeenCalledWith('run-002'));

    // Previous report and ECharts DOM stay mounted while run-002 loads.
    expect(within(report).queryByText('读取回测诊断…')).toBeNull();
    expect(within(report).queryByText('读取净值序列…')).toBeNull();
    expect(report.contains(navChart)).toBe(true);
    expect(within(report).getByText('run-001')).toBeTruthy();

    resolveSecondDetail({ data: { ...detail, run_id: 'run-002', strategy_id: 'smoke_test_v1' } });
    resolveSecondNav({
      data: {
        run_id: 'run-002',
        total: 2,
        benchmark: '000300.SH',
        items: [
          navItem('2025-01-02', 'BULL_LARGE', 1, 1),
          navItem('2025-01-03', 'BULL_LARGE', 0.98, 1.01),
        ],
      },
    });

    await within(report).findByText('run-002');
    expect(report.contains(navChart)).toBe(true);
  });
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

describe('BacktestLab delayed responses', () => {
  it('keeps the matching benchmark label and button until the new series commits without tweening', async () => {
    const api = defaultApi();
    const response = await api.getBacktestNav('run-001', { benchmark: '000985.CSI' });
    renderPage(api);
    const nav = within(await screen.findByRole('region', { name: '策略净值、基准与市场状态' }));
    const chart = await nav.findByRole('img');
    const delayed = deferred<typeof response>();
    api.getBacktestNav.mockReturnValueOnce(delayed.promise);
    chartMocks.chart.clear.mockClear();
    fireEvent.click(nav.getByRole('button', { name: '中证全指' }));
    expect(nav.getAllByText('中证全指')).toHaveLength(1);
    expect(nav.getByRole('button', { name: '沪深 300', pressed: true })).toBeTruthy();
    expect(screen.getByRole('status').textContent).toContain('切换基准');
    expect(nav.getByRole('img')).toBe(chart);
    expect(chartMocks.chart.clear).not.toHaveBeenCalled();
    delayed.resolve(response);
    await nav.findByRole('button', { name: '中证全指', pressed: true });
    expect(nav.getByRole('img')).toBe(chart);
    expect(nav.getAllByText('中证全指')).toHaveLength(2);
    expect(chartMocks.chart.setOption).toHaveBeenCalledWith(
      expect.objectContaining({ animation: false, series: expect.arrayContaining([
        expect.objectContaining({ id: 'benchmark-nav', data: [0.98, 1.02] }),
      ]) }), { notMerge: true, lazyUpdate: false });
  });

  it.each(['detail', 'nav'])('does not mix runs if %s resolves first', async (first) => {
    const api = defaultApi();
    const run = (await api.listBacktests()).data.items[0]!;
    const next = { ...run, run_id: 'run-002', strategy_id: 'next-strategy', trade_count: 801 };
    const nextNav = await api.getBacktestNav(next.run_id);
    nextNav.data.items[1]!.nav = 0.92;
    const nextDetail = await api.getBacktestDetail(next.run_id);
    nextDetail.data.audit = { total_return: -0.08 };
    const delayedDetail = deferred<typeof nextDetail>();
    const delayedNav = deferred<typeof nextNav>();
    api.listBacktests.mockResolvedValue({ data: { items: [run, next], total: 2, limit: 10, offset: 0 } });
    api.getBacktestDetail.mockResolvedValueOnce({ data: { ...detail, audit: {} } });
    const { client } = renderPage(api);
    const report = await screen.findByRole('region', { name: '回测诊断与可视化工作区' });
    const chart = await within(report).findByRole('img', { name: /策略净值、基准净值/ });
    api.getBacktestDetail.mockReturnValueOnce(delayedDetail.promise);
    api.getBacktestNav.mockReturnValueOnce(delayedNav.promise);
    chartMocks.chart.clear.mockClear();
    fireEvent.click(screen.getByRole('button', { name: /next-strategy · 1/ }));
    if (first === 'detail') delayedDetail.resolve(nextDetail);
    else delayedNav.resolve(nextNav);
    await waitFor(() => expect(client.getQueryData(
      ['backtest', next.run_id, first, ...(first === 'nav' ? ['000300.SH'] : [])],
    )).toBeDefined());
    // Even across an independent React render, no new header / old graph or vice versa.
    fireEvent.click(screen.getByText('组合成本与约束'));
    expect(report.hasAttribute('inert')).toBe(true);
    expect(screen.getByRole('status').textContent).toContain('只读预览');
    expect(screen.getByText('移入回收站')).toHaveProperty('disabled', true);
    expect(within(report).getByText(run.run_id)).toBeTruthy();
    expect(within(report).getByText('32')).toBeTruthy(); // old summary fallback
    expect(within(report).queryByText('801')).toBeNull();
    expect(within(report).queryByText(next.run_id)).toBeNull();
    expect(within(report).getByRole('img', { name: /策略净值、基准净值/ })).toBe(chart);
    expect(chartMocks.chart.clear).not.toHaveBeenCalled();
    expect(chartMocks.chart.setOption).not.toHaveBeenCalledWith(
      expect.objectContaining({ series: expect.arrayContaining([expect.objectContaining({ data: [1, 0.92] })]) }), expect.anything());
    delayedDetail.resolve(nextDetail);
    delayedNav.resolve(nextNav);
    await within(report).findByText(next.run_id);
    expect(within(report).getByText('801')).toBeTruthy();
    expect(report.hasAttribute('inert')).toBe(false);
    expect(report.contains(chart)).toBe(true);
    expect(chartMocks.chart.clear).not.toHaveBeenCalled();
    expect(chartMocks.chart.setOption).toHaveBeenCalledWith(
      expect.objectContaining({ animation: false, series: expect.arrayContaining([expect.objectContaining({ data: [1, 0.92] })]) }),
      { notMerge: true, lazyUpdate: false });
  });

  it('does not resurrect an incomplete run after rapid A → B → C selection and late B resolution', async () => {
    const api = defaultApi();
    const sample = (await api.listBacktests()).data.items[0]!;
    const items = [sample, { ...sample, run_id: 'run-B', strategy_id: 'second' }, { ...sample, run_id: 'run-C', strategy_id: 'third' }];
    api.listBacktests.mockResolvedValue({ data: { items, total: 3, limit: 10, offset: 0 } });
    const b = await api.getBacktestNav('run-B');
    const c = await api.getBacktestDetail('run-C');
    const lateB = deferred<typeof b>();
    const lateC = deferred<typeof c>();
    const { client } = renderPage(api);
    const report = within(screen.getByRole('region', { name: '回测诊断与可视化工作区' }));
    const chart = await report.findByRole('img', { name: /策略净值、基准净值/ });
    api.getBacktestNav.mockReturnValueOnce(lateB.promise);
    fireEvent.click(screen.getByRole('button', { name: /second/ }));
    await waitFor(() => expect(client.getQueryData(['backtest', 'run-B', 'detail'])).toBeDefined());
    api.getBacktestDetail.mockReturnValueOnce(lateC.promise);
    fireEvent.click(screen.getByRole('button', { name: /third/ }));
    await waitFor(() => expect(client.getQueryData(['backtest', 'run-C', 'nav', '000300.SH'])).toBeDefined());
    expect(report.getByText('run-001')).toBeTruthy();
    lateC.resolve(c);
    await report.findByText('run-C');
    lateB.resolve(b);
    await waitFor(() => expect(client.isFetching()).toBe(0));
    expect(report.queryByText('run-B')).toBeNull();
    expect(report.getByText('run-C')).toBeTruthy();
    expect(report.getByRole('img', { name: /策略净值、基准净值/ })).toBe(chart);
  });

  it.each(['API_ERROR', 'ARTIFACT_MISSING', 'IPC_FAILURE'] as const)('retires the preview immediately on %s, even when detail is still pending', async (code) => {
    const api = defaultApi();
    const run = (await api.listBacktests()).data.items[0]!;
    const next = { ...run, run_id: 'run-002', strategy_id: 'next' };
    api.listBacktests.mockResolvedValue({ data: { items: [run, next], total: 2, limit: 10, offset: 0 } });
    renderPage(api);
    const report = screen.getByRole('region', { name: '回测诊断与可视化工作区' });
    await within(report).findByRole('img', { name: /策略净值、基准净值/ });
    api.getBacktestDetail.mockReturnValueOnce(new Promise(() => {}));
    api.getBacktestNav.mockRejectedValueOnce(code === 'IPC_FAILURE'
      ? new Error('IPC failed') : new ApiRequestError({ code, message: '净值已损坏', details: null }));
    fireEvent.click(screen.getByRole('button', { name: /next · 1/ }));
    const expected = code === 'IPC_FAILURE' ? '无法读取回测数据，请稍后重试。'
      : code === 'ARTIFACT_MISSING' ? '本地回测产物目录已缺失' : '净值已损坏';
    await within(report).findByText(expected);
    expect(report.hasAttribute('inert')).toBe(false);
    expect(within(report).queryByText('run-001')).toBeNull();
    expect(within(report).queryByRole('img', { name: /策略净值、基准净值/ })).toBeNull();
  });

  it.each([
    { reduced: false, changed: true },
    { reduced: true, changed: true },
    { reduced: false, changed: false },
  ])('uses the prototype plot entry only when the geometry changes ($reduced, $changed)', async ({ reduced, changed }) => {
    const api = defaultApi();
    const run = (await api.listBacktests()).data.items[0]!;
    const next = { ...run, run_id: 'run-002', strategy_id: 'cached' };
    api.listBacktests.mockResolvedValue({ data: { items: [run, next], total: 2, limit: 10, offset: 0 } });
    const { client } = renderPage(api);
    const report = screen.getByRole('region', { name: '回测诊断与可视化工作区' });
    const chart = await within(report).findByRole('img', { name: /策略净值、基准净值/ });
    const canvases = [1, 2].map((level) => {
      const node = document.createElement('canvas');
      node.dataset.zrDomId = `zr_${level}`;
      chart.append(node);
      return node;
    });
    const animate = vi.fn((_frames: Keyframe[], _options: KeyframeAnimationOptions) => ({ cancel: vi.fn() }));
    const original = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'animate');
    Object.defineProperty(HTMLElement.prototype, 'animate', { configurable: true, value: animate });
    vi.stubGlobal('matchMedia', (query: string) => ({ matches: reduced && query === '(prefers-reduced-motion: reduce)' }));
    try {
      const cachedDetail = (await api.getBacktestDetail(next.run_id)).data;
      const cachedNav = (await api.getBacktestNav(next.run_id)).data;
      client.setQueryData(['backtest', next.run_id, 'detail'], {
        ...cachedDetail, audit: { ...cachedDetail.audit, total_return: 0.23 },
      });
      client.setQueryData(['backtest', next.run_id, 'nav', '000300.SH'], {
        ...cachedNav, items: cachedNav.items.map((point, i) => changed && i === 0 ? { ...point, nav: 1.17 } : point),
      });
      chartMocks.chart.clear.mockClear();
      fireEvent.click(screen.getByRole('button', { name: /cached · 1/ }));
      expect(within(report).getByText(next.run_id)).toBeTruthy();
      expect(report.hasAttribute('inert')).toBe(false);
      expect(report.contains(chart)).toBe(true);
      expect(chartMocks.chart.clear).not.toHaveBeenCalled();
      expect(within(report).getByText('+23.00%')).toBeTruthy();
      if (reduced || !changed) expect(animate).not.toHaveBeenCalled();
      else {
        expect(animate.mock.contexts).toEqual(canvases);
        const [frames, timing] = animate.mock.calls[0]!;
        expect(timing.duration).toBe(220);
        expect(frames[0]).toMatchObject({ transform: 'scaleY(0)', transformOrigin: '0 80px' });
        expect(frames[16]).toMatchObject({ offset: 0.5, transform: 'scaleY(0.9375)' });
        expect(frames[32]?.transform).toBe('scaleY(1)');
        expect(chartMocks.chart.convertToPixel).toHaveBeenCalledWith({ yAxisIndex: 1 }, 0);
      }
      expect(chartMocks.chart.setOption).toHaveBeenCalledWith(expect.objectContaining({
        animation: false,
        series: expect.arrayContaining([expect.objectContaining({
          id: 'strategy-nav', data: [changed ? 1.17 : 1, 1.01],
        })]),
      }), { notMerge: true, lazyUpdate: false });
    } finally {
      if (original) Object.defineProperty(HTMLElement.prototype, 'animate', original);
      else Reflect.deleteProperty(HTMLElement.prototype, 'animate');
      vi.unstubAllGlobals();
    }
  });

  it('animates new quantile bars from zero even when the new chart mounts after the report', async () => {
    const api = defaultApi();
    const run = (await api.listBacktests()).data.items[0]!;
    const next = { ...run, run_id: 'run-002', strategy_id: 'delayed-bars' };
    api.listBacktests.mockResolvedValue({ data: { items: [run, next], total: 2, limit: 10, offset: 0 } });
    const pending = deferred<Awaited<ReturnType<typeof api.getBacktestQuantiles>>>();
    api.getBacktestQuantiles.mockImplementation((id) => id === next.run_id
      ? pending.promise : Promise.resolve({ data: { total: 1, items: [quantile('ALL', 'ALL')] } }));
    const animate = vi.fn(() => ({ cancel: vi.fn() }));
    chartMocks.init.mockImplementation((element) => {
      if (element.getAttribute('aria-label') === '分位组超额收益柱状图') {
        const canvas = document.createElement('canvas');
        canvas.dataset.zrDomId = 'zr_1';
        canvas.animate = animate as unknown as typeof canvas.animate;
        element.append(canvas);
      }
      return chartMocks.resolveChart(element);
    });
    try {
      renderPage(api);
      const oldChart = await screen.findByRole('img', { name: '分位组超额收益柱状图' });
      expect(animate).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole('button', { name: /delayed-bars · 1/ }));
      await screen.findByText('读取分层数据…');
      expect(oldChart.isConnected).toBe(false);
      expect(animate).not.toHaveBeenCalled();
      pending.resolve({ data: { total: 1, items: [{
        ...quantile('ALL', 'ALL'), mean_excess_return: -0.023,
      }] } });
      const newChart = await screen.findByRole('img', { name: '分位组超额收益柱状图' });
      expect(animate.mock.contexts).toEqual([newChart.querySelector('canvas')]);
      expect(chartMocks.quantileChart.convertToPixel).toHaveBeenCalledWith({ yAxisIndex: 0 }, 0);
    } finally {
      chartMocks.init.mockImplementation(chartMocks.resolveChart);
    }
  });

  it('drops stale trade links, summary, and quantile rows while the filters are pending', async () => {
    const api = defaultApi();
    renderPage(api, vi.fn());
    await screen.findByText('龙头科技');
    await screen.findByText('0.0800');
    const trades = deferred<Awaited<ReturnType<typeof api.listBacktestTrades>>>();
    const quantiles = deferred<Awaited<ReturnType<typeof api.getBacktestQuantiles>>>();
    api.listBacktestTrades.mockReturnValueOnce(trades.promise);
    api.getBacktestQuantiles.mockReturnValueOnce(quantiles.promise);
    fireEvent.change(screen.getByLabelText('成交方向'), { target: { value: 'SELL' } });
    fireEvent.change(screen.getByLabelText('预测周期'), { target: { value: '20' } });
    expect(screen.queryByText('龙头科技')).toBeNull();
    expect(screen.queryByText('0.08')).toBeNull();
    expect(screen.queryByText('Q1')).toBeNull();
    expect(screen.getByText('读取成交明细…')).toBeTruthy();
    expect(screen.getByText('读取分层数据…')).toBeTruthy();
    trades.resolve({ data: { items: [], total: 0, limit: 10, offset: 0 } });
    quantiles.resolve({ data: { items: [], total: 0 } });
    await screen.findByText('该筛选条件下没有分层记录');
    await waitFor(() => expect(screen.queryByText('读取成交明细…')).toBeNull());
    expect(screen.queryByText('龙头科技')).toBeNull();
  });

  it('rejects an unexpected benchmark returned for the requested run', async () => {
    const api = defaultApi();
    api.getBacktestNav.mockResolvedValue(await api.getBacktestNav('run-001', { benchmark: '000985.CSI' }));
    renderPage(api);
    await screen.findAllByText(/净值与所选回测或基准不符/);
    expect(screen.queryByRole('img', { name: /策略净值、基准净值/ })).toBeNull();
  });

  it('shows both flagship strategy notes directly below the strategy select', async () => {
    const api = defaultApi();
    api.listStrategies.mockResolvedValue({
      data: {
        items: [
          { id: 'a_share_mf_focus_v3', version: '3', is_builtin: true, is_active: true, content_hash: 'h1' },
          { id: 'a_share_st_focus_v2', version: '2', is_builtin: true, is_active: true, content_hash: 'h2' },
        ],
        total: 2,
      },
    });
    renderPage(api);
    const select = await screen.findByLabelText('策略');
    const startInput = screen.getByLabelText('开始日期');
    const mfNote = await screen.findByText(/中长线宏观自适应核心/);
    expect(select.compareDocumentPosition(mfNote) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(mfNote.compareDocumentPosition(startInput) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    await within(select).findByRole('option', { name: /a_share_st_focus_v2/ });
    fireEvent.change(select, { target: { value: 'a_share_st_focus_v2' } });
    const stNote = await screen.findByText(/短线宏观自适应聚焦/);
    expect(select.compareDocumentPosition(stNote) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(stNote.compareDocumentPosition(startInput) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '组合成本与约束' }));
    expect(screen.getByPlaceholderText('默认 5 日')).toBeTruthy();
  });

  it('formats small quantile excess returns with 2 decimals, hides zero markLine label, and rounds negative bar bottoms', async () => {
    const api = defaultApi();
    api.getBacktestQuantiles.mockResolvedValue({
      data: {
        total: 2,
        items: [
          { ...quantile('ALL', 'ALL'), quantile: 1, mean_excess_return: 0.0012 },
          { ...quantile('ALL', 'ALL'), quantile: 5, mean_excess_return: -0.0024 },
        ],
      },
    });
    renderPage(api);
    await screen.findByRole('img', { name: '分位组超额收益柱状图' });
    const latestOption = chartMocks.quantileChart.setOption.mock.calls.at(-1)?.[0] as {
      yAxis?: { axisLabel?: { formatter?: (value: number) => string } };
      series?: Array<{
        data?: Array<{ itemStyle?: { borderRadius?: number[] } }>;
        markLine?: { label?: { show?: boolean } };
      }>;
    };
    expect(latestOption.yAxis?.axisLabel?.formatter?.(0.0005)).toBe('0.05%');
    expect(latestOption.yAxis?.axisLabel?.formatter?.(0)).toBe('0%');
    expect(latestOption.series?.[0]?.markLine?.label?.show).toBe(false);
    expect(latestOption.series?.[0]?.data?.[0]?.itemStyle?.borderRadius).toEqual([4, 4, 0, 0]);
    expect(latestOption.series?.[0]?.data?.[1]?.itemStyle?.borderRadius).toEqual([0, 0, 4, 4]);
  });
});
