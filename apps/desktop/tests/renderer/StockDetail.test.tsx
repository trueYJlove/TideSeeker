import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { EChartsOption } from 'echarts';
import type { components } from '../../src/shared/api-types';
import { StockDetailPage } from '../../src/renderer/pages/StockDetail';
import { getChartPalette } from '../../src/renderer/lib/chart-theme';
import type { StockContext } from '../../src/renderer/lib/navigation';

const chartMocks = vi.hoisted(() => {
  const chart = { setOption: vi.fn(), clear: vi.fn(), resize: vi.fn(), dispose: vi.fn(), isDisposed: vi.fn(() => false) };
  return { chart, init: vi.fn(() => chart) };
});

vi.mock('echarts/core', () => ({ init: chartMocks.init, use: vi.fn() }));
vi.mock('../../src/renderer/lib/job-store', () => ({ useJobStore: () => ({ engine: { status: 'READY', message: null }, syncBlocked: false, jobs: [] }) }));

type StockBar = components['schemas']['StockBarItem'];
type Attribution = components['schemas']['StockAttributionResponse'];
type Trade = components['schemas']['JournalTradeItem'];

const bar = (overrides: Partial<StockBar> = {}): StockBar => ({
  trade_date: '2025-06-30', open: 10, high: 10.5, low: 9.8, close: 10.2, pre_close: 9.9,
  adj_factor: 1, up_limit: 10.89, down_limit: 8.91, pct_chg: 3.03, volume: 12000, amount: 120000,
  turnover_rate: 1.2, total_mv: 1000000, circ_mv: 800000, is_st: false, is_suspended: false, confirmed_regime: 'BULL_SMALL',
  ...overrides,
});

const closedTrade: Trade = {
  id: 9, ts_code: '600001.SH', entry_date: '2025-06-15', entry_price: 9.5, entry_shares: 100,
  exit_date: '2025-06-30', exit_price: 10.1, exit_shares: 100, model_rank_at_entry: 2,
  regime_at_entry: 'BULL_SMALL', realized_return_pct: 0.063, benchmark_topk_return_pct: 0.02,
  snapshot_id: 42, note: null, created_at: null, realized_return_source: 'RAW', benchmark_source: 'AUTO', updated_at: null, is_adj_corrected: false,
};

const attribution = (overrides: Partial<Attribution> = {}): Attribution => ({
  ts_code: '600001.SH',
  profile: { ts_code: '600001.SH', name: '样本科技', exchange: 'SH', board: '主板', industry_l1: '电子', list_date: '2000-01-01' },
  latest_bar: bar(),
  snapshot_attribution: {
    snapshot_id: 42, weight_source: 'SNAPSHOT', strategy_id: 'alpha', trade_date: '2025-06-30', regime: 'BULL_SMALL', rank_no: 2, total_score: 0.72,
    factors: [
      { factor_id: 'momentum<svg>', raw_value: 0.2, percentile: 80, weight: 0.02, contribution: 0.4, excess_contribution: 0.6 },
      { factor_id: 'quality', raw_value: 4, percentile: 20, weight: 0.01, contribution: 0.04, excess_contribution: -0.3 },
    ], risk_tags: ['公告风险'], user_action: 'WATCH', user_note: '跟踪业绩',
  },
  risk_tags: [{ code: 'ANNOUNCEMENT_RISK', severity: 'HIGH', summary: '存在公告日风险事件', ann_date: '2025-06-28', event_date: '2025-06-30' }],
  recent_appearances: [{ snapshot_id: 42, trade_date: '2025-06-30', strategy_id: 'alpha', regime: 'BULL_SMALL', rank_no: 2, total_score: 0.72 }],
  related_trades: [closedTrade],
  ...overrides,
});

function defaultApi(options: { bars?: StockBar[]; attribution?: Attribution | null; noneBars?: StockBar[] } = {}) {
  const bars = options.bars ?? [bar({ trade_date: '2025-06-27', is_suspended: true, open: null, high: null, low: null, close: null, volume: null }), bar()];
  const attr = options.attribution === undefined ? attribution() : options.attribution;
  const api = {
    listStockDirectory: vi.fn(async () => ({ data: { items: [
      { ts_code: '000001.SZ', name: '平安银行', is_delisted: false },
      { ts_code: '600000.SH', name: '浦发银行', is_delisted: false },
      { ts_code: '600001.SH', name: '样本科技', is_delisted: true },
    ] } })),
    getStockBars: vi.fn(async (_tsCode: string, query?: { adjust?: 'qfq' | 'hfq' | 'none'; limit?: number }) => ({ data: { ts_code: '600001.SH', adjust_mode: query?.adjust ?? 'qfq', items: query?.adjust === 'none' && options.noneBars ? options.noneBars : bars } })),
    getStockAttribution: vi.fn(async () => ({ data: attr ?? attribution({ snapshot_attribution: null }) })),
    updateScreeningCandidate: vi.fn(async () => ({ data: { snapshot_id: 42, ts_code: '600001.SH', rank_no: 2, total_score: 0.72, factor_breakdown: {}, risk_tags: [], user_action: 'BOUGHT', user_note: '新备注' } })),
    listJournalTrades: vi.fn(), getSystemStatus: vi.fn(), getDataCoverage: vi.fn(), startDataSync: vi.fn(), listDataSyncRuns: vi.fn(), getDataSyncRun: vi.fn(),
    getSystemHealth: vi.fn(), getJob: vi.fn(), cancelJob: vi.fn(), getLatestRegime: vi.fn(), listStrategies: vi.fn(), runScreening: vi.fn(), listScreeningSnapshots: vi.fn(), getScreeningSnapshot: vi.fn(),
    listBacktests: vi.fn(), getBacktestDetail: vi.fn(), getBacktestNav: vi.fn(), getBacktestQuantiles: vi.fn(), listBacktestTrades: vi.fn(), startBacktest: vi.fn(),
  };
  return api;
}

function renderPage(api = defaultApi(), context: StockContext | null = { tsCode: '600001.SH', snapshotId: 42, strategyId: 'alpha', tradeDate: '2025-06-30', source: 'today', returnTo: 'today' }) {
  Object.defineProperty(window, 'tideseeker', {
    configurable: true,
    value: { api, engine: { getLifecycleState: vi.fn(), restart: vi.fn(), onLifecycleChange: vi.fn(() => () => undefined) } },
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0, staleTime: 0 } } });
  const onContextChange = vi.fn();
  return { onContextChange, ...render(<QueryClientProvider client={client}><StockDetailPage context={context} onContextChange={onContextChange} onReturn={vi.fn()} onCreateJournalDraft={vi.fn()} onOpenStock={vi.fn()} /></QueryClientProvider>), api, client };
}

function chartOptions(): EChartsOption[] {
  return chartMocks.chart.setOption.mock.calls.map(([option]) => option as EChartsOption);
}

function stockOption() {
  return [...chartOptions()].reverse().find((option) => {
    const series = (option as { series?: Array<{ type?: string }> }).series ?? [];
    return series.some((item) => item.type === 'candlestick');
  });
}

beforeEach(() => vi.clearAllMocks());
afterEach(() => cleanup());

describe('StockDetail', () => {
  it.each(['600000', '浦发', 'pFyH', ' pu fa yin hang '])('resolves %s explicitly, including a fast Enter on a cold cache', async (query) => {
    const { api, onContextChange } = renderPage(defaultApi(), null);
    const input = screen.getByRole('combobox', { name: '搜索个股' });
    fireEvent.change(input, { target: { value: query } });
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => expect(onContextChange).toHaveBeenCalledWith({ tsCode: '600000.SH', source: 'manual' }));
    expect(api.getStockBars).toHaveBeenCalledWith('600000.SH', { adjust: 'qfq', limit: 120 });
    expect(api.listStockDirectory).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('listbox')).toBeNull();
  });

  it('keeps historical context on a matching re-selection and supports direct codes with no directory', async () => {
    const { api, onContextChange } = renderPage();
    const input = screen.getByRole('combobox', { name: '搜索个股' });
    fireEvent.change(input, { target: { value: ' 600001.sh ' } });
    fireEvent.click(screen.getByRole('button', { name: '查询个股' }));
    expect(api.listStockDirectory).not.toHaveBeenCalled();
    expect(onContextChange).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: 'sz000001' } });
    fireEvent.click(screen.getByRole('button', { name: '查询个股' }));
    expect(onContextChange).toHaveBeenCalledWith({ tsCode: '000001.SZ', source: 'manual' });
  });

  it('handles IME, multiple results, Escape, keyboard navigation and cache reuse', async () => {
    const { api, onContextChange } = renderPage(defaultApi(), null);
    const input = screen.getByRole('combobox', { name: '搜索个股' });
    fireEvent.compositionStart(input);
    fireEvent.change(input, { target: { value: '银行' } });
    fireEvent.keyDown(input, { key: 'Enter', isComposing: true });
    expect(api.listStockDirectory).not.toHaveBeenCalled();
    fireEvent.compositionEnd(input);
    await screen.findByRole('listbox');
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onContextChange).not.toHaveBeenCalled();
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(screen.queryByRole('listbox')).toBeNull();
    fireEvent.change(input, { target: { value: '600' } });
    await screen.findByText('已退市');
    fireEvent.keyDown(input, { key: 'ArrowUp' });
    expect(input.getAttribute('aria-activedescendant')).toBe(screen.getByRole('option', { selected: true }).id);
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onContextChange).toHaveBeenCalledWith({ tsCode: '600001.SH', source: 'manual' });
    expect(api.listStockDirectory).toHaveBeenCalledTimes(1);
  });

  it('does not commit a stale lookup when input changes during loading', async () => {
    const api = defaultApi();
    let finish!: (value: Awaited<ReturnType<typeof api.listStockDirectory>>) => void;
    api.listStockDirectory.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
    const { onContextChange } = renderPage(api, null);
    const input = screen.getByRole('combobox', { name: '搜索个股' });
    fireEvent.change(input, { target: { value: '600000' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    fireEvent.change(input, { target: { value: '不存在' } });
    finish({ data: { items: [{ ts_code: '600000.SH', name: '浦发银行', is_delisted: false }] } });
    await screen.findByText(/本地目录未找到/);
    expect(onContextChange).not.toHaveBeenCalled();
    expect(api.getStockBars).not.toHaveBeenCalled();
  });

  it('allows a retry after a failed directory read and does not select on ambiguous input', async () => {
    const api = defaultApi();
    api.listStockDirectory.mockRejectedValueOnce(new Error('read failed'));
    const { onContextChange } = renderPage(api, null);
    const input = screen.getByRole('combobox', { name: '搜索个股' });
    fireEvent.change(input, { target: { value: '银行' } });
    await screen.findByText(/目录读取失败/);
    fireEvent.keyDown(input, { key: 'Enter' });
    await screen.findByRole('listbox');
    expect(onContextChange).not.toHaveBeenCalled();
    expect(api.listStockDirectory).toHaveBeenCalledTimes(2);
  });

  it('distinguishes an empty local master and never synthesizes a suffix', async () => {
    const api = defaultApi();
    api.listStockDirectory.mockResolvedValueOnce({ data: { items: [] } });
    renderPage(api, null);
    const input = screen.getByRole('combobox', { name: '搜索个股' });
    fireEvent.change(input, { target: { value: '600000' } });
    fireEvent.click(screen.getByRole('button', { name: '查询个股' }));
    await screen.findByText(/暂无证券目录/);
    expect(api.getStockBars).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: '600000.SH' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(api.getStockBars).toHaveBeenCalledWith('600000.SH', { adjust: 'qfq', limit: 120 });
  });

  it('shows an input guide and does not query with an empty code', () => {
    const api = defaultApi();
    renderPage(api, null);
    expect(screen.getByText('搜索个股开始查看')).toBeTruthy();
    expect(api.getStockBars).not.toHaveBeenCalled();
    expect(api.getStockAttribution).not.toHaveBeenCalled();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('anchors volume bars to zero with compact ticks and keeps the full value in the tooltip', async () => {
    renderPage(defaultApi({ bars: [bar({ volume: 1_500_000 })] }));
    await waitFor(() => expect(stockOption()).toBeTruthy());
    const chart = stockOption() as {
      yAxis: Array<{ axisLabel: { formatter: (value: number) => string } }>;
      tooltip: { formatter: (input: unknown) => string };
    };
    expect(chart.yAxis[1]).toMatchObject({ min: 0, axisLabel: { hideOverlap: true } });
    expect(chart.yAxis[1]?.axisLabel.formatter(1_500_000)).toBe('150万');
    expect(chart.tooltip.formatter([{ dataIndex: 0 }])).toContain('成交量 1,500,000');
  });

  it('renders suspended bars as gaps, supports adjustment modes, and only overlays execution references in raw mode', async () => {
    const api = defaultApi({ bars: [bar({ trade_date: '<img src=x>', confirmed_regime: '<script>bad</script>', is_suspended: true, open: null, high: null, low: null, close: null, volume: null }), bar()] });
    renderPage(api);
    expect(await screen.findByText('样本科技')).toBeTruthy();
    const chartSection = screen.getByRole('region', { name: '量价与市场状态' });
    for (const label of ['大盘趋势', '小盘趋势', '大盘震荡', '小盘震荡', '风险防御']) {
      expect(within(chartSection).getByText(label)).toBeTruthy();
    }
    expect(within(chartSection).queryByText('五态背景')).toBeNull();
    await waitFor(() => expect(stockOption()).toBeTruthy());
    expect(api.getStockBars).toHaveBeenCalledWith('600001.SH', { adjust: 'qfq', limit: 120 });
    let option = stockOption();
    let series = (option as { series: Array<{ type: string; data?: unknown[]; markArea?: { data?: unknown[] }; markLine?: { data?: unknown[] } }> }).series;
    let candle = series.find((item) => item.type === 'candlestick');
    const volume = series.find((item) => item.type === 'bar');
    expect(candle?.data?.[0]).toEqual([null, null, null, null]);
    expect((volume?.data?.[0] as { value?: number }).value).toBe(0);
    expect(JSON.stringify(candle?.markArea?.data)).toContain('停牌');
    expect(candle?.markLine).toBeUndefined();
    const tooltip = (option as { tooltip: { formatter: (input: unknown) => string } }).tooltip;
    const tooltipText = tooltip.formatter([{ dataIndex: 0 }]);
    expect(tooltipText).toContain('&lt;img src=x&gt;');
    expect(tooltipText).toContain('&lt;script&gt;bad&lt;/script&gt;');
    expect(tooltipText).not.toContain('<script>');

    fireEvent.click(screen.getByRole('button', { name: '后复权' }));
    await waitFor(() => expect(api.getStockBars).toHaveBeenCalledWith('600001.SH', { adjust: 'hfq', limit: 120 }));
    await waitFor(() => expect(stockOption()).toBeTruthy());
    option = stockOption();
    series = (option as { series: Array<{ type: string; markLine?: { data?: unknown[] } }> }).series;
    candle = series.find((item) => item.type === 'candlestick');
    expect(candle?.markLine).toBeUndefined();

    fireEvent.click(screen.getByRole('button', { name: '不复权' }));
    await waitFor(() => expect(api.getStockBars).toHaveBeenCalledWith('600001.SH', { adjust: 'none', limit: 120 }));
    await waitFor(() => expect(stockOption()).toBeTruthy());
    option = stockOption();
    series = (option as { series: Array<{ type: string; markLine?: { data?: unknown[] } }> }).series;
    candle = series.find((item) => item.type === 'candlestick');
    expect(candle?.markLine?.data).toHaveLength(4);
  });

  it('shows bidirectional factor contributions, escaped tooltip text, PIT risk tags, and saves candidate marks', async () => {
    const api = defaultApi();
    const { client } = renderPage(api);
    client.setQueryDefaults(['screening-snapshot'], { gcTime: 60_000, staleTime: 10_000 });
    client.setQueryData(['screening-snapshot', 42], { id: 42, staleNote: 'old' });
    expect(await screen.findByText('存在公告日风险事件')).toBeTruthy();
    await waitFor(() => expect(chartOptions().length).toBeGreaterThan(0));
    const option = chartOptions().find((item) => (item as { series?: Array<{ name?: string }> }).series?.some((series) => series.name === '相对中位数超额贡献'));
    expect(option).toBeTruthy();
    const series = (option as { series: Array<{ data?: Array<{ value: number; itemStyle: { color: string } }> }> }).series[0];
    expect(series?.data?.map((item) => item.value)).toEqual([0.6, -0.3]);
    const lightPalette = getChartPalette('light');
    expect(series?.data?.[0]?.itemStyle.color).toBe(lightPalette.rise);
    expect(series?.data?.[1]?.itemStyle.color).toBe(lightPalette.fall);
    const klineSeries = (stockOption() as { series: Array<{ type: string; itemStyle?: { color: string; color0: string; borderColor: string; borderColor0: string } }> }).series.find((item) => item.type === 'candlestick');
    expect(klineSeries?.itemStyle).toMatchObject({
      color: 'transparent',
      borderColor: lightPalette.rise,
      color0: lightPalette.fall,
      borderColor0: lightPalette.fall,
    });
    const tooltip = (option as { tooltip: { formatter: (input: unknown) => string } }).tooltip;
    const tooltipText = tooltip.formatter([{ dataIndex: 0 }]);
    expect(tooltipText).toContain('momentum&lt;svg&gt;');
    expect(tooltipText).not.toContain('<svg>');
    expect(tooltipText).toContain('原始值：0.2');
    expect(tooltipText).toContain('截面分位：80%');
    expect(tooltipText).toContain('绝对加权分：0.4');

    fireEvent.change(screen.getByLabelText('个人标记'), { target: { value: 'BOUGHT' } });
    fireEvent.change(screen.getByLabelText('候选备注'), { target: { value: '新备注' } });
    fireEvent.click(screen.getByRole('button', { name: '保存标记' }));
    await waitFor(() => expect(api.updateScreeningCandidate).toHaveBeenCalledWith(42, '600001.SH', { user_action: 'BOUGHT', user_note: '新备注' }));
    await waitFor(() => expect(client.getQueryState(['screening-snapshot', 42])?.isInvalidated).toBe(true));
  });

  it('shows the no-snapshot backtest explanation and clears the real chart when bars become empty', async () => {
    const api = defaultApi({ attribution: attribution({ snapshot_attribution: null }), noneBars: [] });
    renderPage(api, { tsCode: '600001.SH', strategyId: 'alpha', tradeDate: '2025-06-30', source: 'backtest', returnTo: 'backtest' });
    expect(await screen.findByText(/历史回测不生成盘后快照/)).toBeTruthy();
    await waitFor(() => expect(stockOption()).toBeTruthy());
    const clearCallsBefore = chartMocks.chart.clear.mock.calls.length;
    fireEvent.click(screen.getByRole('button', { name: '不复权' }));
    await waitFor(() => expect(api.getStockBars).toHaveBeenCalledWith('600001.SH', { adjust: 'none', limit: 120 }));
    expect(await screen.findByText('暂无本地行情')).toBeTruthy();
    await waitFor(() => expect(chartMocks.chart.clear.mock.calls.length).toBeGreaterThan(clearCallsBefore));
    expect(chartMocks.init).toHaveBeenCalled();
  });
});
