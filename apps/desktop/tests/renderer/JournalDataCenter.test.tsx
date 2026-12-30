import './dialog-test-dom';
import type { ApiMethods } from '../../src/shared/ipc-contract';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { components } from '../../src/shared/api-types';
import { JournalDataCenterPage } from '../../src/renderer/pages/JournalDataCenter';
import { jobStore } from '../../src/renderer/lib/job-store';

const jobState = vi.hoisted(() => ({ status: 'READY' as 'READY' | 'STARTING' }));

vi.mock('../../src/renderer/lib/useECharts', async () => {
  const React = await import('react');
  return { useECharts: () => React.useRef<HTMLDivElement>(null) };
});

vi.mock('../../src/renderer/lib/job-store', () => ({
  jobStore: { trackJob: vi.fn(), reportSyncConflict: vi.fn() },
  useJobStore: () => ({ engine: { status: jobState.status, message: null }, syncBlocked: false, jobs: [] }),
}));

type Trade = components['schemas']['JournalTradeItem'];

const openTrade: Trade = {
  id: 7, ts_code: '600001.SH', entry_date: '2025-06-30', entry_price: 12.5, entry_shares: 100,
  exit_date: null, exit_price: null, exit_shares: null, model_rank_at_entry: 2, regime_at_entry: 'BULL_SMALL',
  realized_return_pct: null, benchmark_topk_return_pct: null, snapshot_id: 42, note: '人工观察',
  created_at: '2025-07-01T02:00:00Z', realized_return_source: 'PENDING', benchmark_source: 'AUTO', updated_at: null, is_adj_corrected: false,
};

const tradeSummary: components['schemas']['JournalSummary'] = {
  total_trades: 1, open_trades: 1, closed_trades: 0, win_rate: null, avg_realized_return_pct: null, avg_excess_return_pct: null,
};

function coverage() {
  return {
    calendar: { start: null, end: null, trading_sessions: 0 },
    daily_bars: { start: null, end: null, valid_stock_count: 0, covered_sessions: 0, coverage_pct: 0 },
    index_daily: {}, valuation_daily: { covered_sessions: 0, coverage_pct: 0 },
    financial_pit: { covered_sessions: 0, coverage_pct: 0, pit_mode: null }, has_delisted: false, warnings: [],
  } satisfies components['schemas']['DataCoverageResponse'];
}

function systemStatus(): components['schemas']['SystemStatusResponse'] {
  return {
    workspace_dir: 'test-workspace', schema_version: 3, tushare_configured: false,
    market_date_bounds: null, latest_regime_date: null, latest_regime: null, active_jobs_count: 0,
  };
}

function defaultApi(initialTrades: Trade[] = []) {
  let trades = [...initialTrades];
  const api = {
    getStockDailyRecords: vi.fn<ApiMethods['getStockDailyRecords']>(),
    listStockDirectory: vi.fn(async () => ({ data: { items: [
      { ts_code: '000001.SZ', name: '平安银行', is_delisted: false },
      { ts_code: '600000.SH', name: '浦发银行', is_delisted: false },
    ] } })),
    getSystemStatus: vi.fn(async () => ({ data: systemStatus() })),
    getDataCoverage: vi.fn<ApiMethods['getDataCoverage']>(async () => ({ data: coverage() })),
    listJournalTrades: vi.fn(async () => ({ data: { items: trades, total: trades.length, limit: 100, offset: 0, summary: { ...tradeSummary, total_trades: trades.length, open_trades: trades.filter((item) => item.exit_date === null).length, closed_trades: trades.filter((item) => item.exit_date !== null).length } } })),
    createJournalTrade: vi.fn(async (request: components['schemas']['JournalTradeCreateRequest']) => {
      const created: Trade = {
        ...openTrade, ...request, id: 8, exit_date: request.exit_date ?? null, exit_price: request.exit_price ?? null,
        exit_shares: request.exit_shares ?? null, model_rank_at_entry: null, regime_at_entry: null,
        realized_return_pct: null, benchmark_topk_return_pct: null, snapshot_id: request.snapshot_id ?? null,
        note: request.note ?? null, is_adj_corrected: false,
      };
      trades = [...trades, created];
      return { data: { trade: created } };
    }),
    updateJournalTrade: vi.fn(async (id: number, request: components['schemas']['JournalTradePatchRequest']) => {
      const current = trades.find((item) => item.id === id) ?? openTrade;
      const updated: Trade = { ...current, ...request, exit_date: request.exit_date ?? null, exit_price: request.exit_price ?? null, exit_shares: request.exit_shares ?? null, note: request.note ?? null };
      trades = trades.map((item) => item.id === id ? updated : item);
      return { data: { trade: updated } };
    }),
    partialCloseJournalTrade: vi.fn(async (id: number, request: components['schemas']['JournalTradePartialCloseRequest']) => {
      const current = trades.find((item) => item.id === id) ?? openTrade;
      const remaining: Trade = { ...current, entry_shares: current.entry_shares - request.exit_shares };
      const closed: Trade = {
        ...current,
        id: 99,
        entry_shares: request.exit_shares,
        exit_date: request.exit_date,
        exit_price: request.exit_price,
        exit_shares: request.exit_shares,
        note: request.note ?? current.note,
      };
      trades = trades.map((item) => item.id === id ? remaining : item).concat(closed);
      return { data: { closed_trade: closed, remaining_trade: remaining } };
    }),
    deleteJournalTrade: vi.fn(async (id: number) => { trades = trades.filter((item) => item.id !== id); return { data: { deleted: true, id } }; }),
    listDataSyncRuns: vi.fn<ApiMethods['listDataSyncRuns']>(async () => ({ data: { items: [], total: 0, limit: 20, offset: 0 } })),
    deleteDataSyncRun: vi.fn<ApiMethods['deleteDataSyncRun']>(),
    getDataSyncRun: vi.fn<ApiMethods['getDataSyncRun']>(), startDataSync: vi.fn(), getSystemHealth: vi.fn(), getJob: vi.fn(), cancelJob: vi.fn(),
    getLatestRegime: vi.fn(),
    listStrategies: vi.fn(async () => ({ data: { items: [], total: 0 } })),
    listTradingAccounts: vi.fn(async () => ({ data: { items: [], unassigned_trades_count: 0, unassigned_open_trades_count: 0 } })),
    createTradingAccount: vi.fn(),
    updateTradingAccount: vi.fn(),
    deleteTradingAccount: vi.fn(),
    listAccountCashFlows: vi.fn(async () => ({ data: { items: [], total: 0 } })),
    createAccountCashFlow: vi.fn(),
    calibrateTradingAccount: vi.fn(),
    deleteAccountCashFlow: vi.fn(),
    claimUnassignedTrades: vi.fn(),
    getJournalPerformance: vi.fn(async () => ({ data: {
      has_trades: false, strategy_id: null, benchmark: '000300.SH', include_fees: true,
      start_date: null, end_date: null, capital_source: 'NONE', warnings: [],
      kpis: {
        initial_capital: 0, current_equity: 0, current_cash: 0, current_market_value: 0,
        current_exposure: 0, total_return: 0, annualized_return: null, max_drawdown: 0,
        max_drawdown_date: null, sharpe_ratio: null, total_pnl: 0, realized_pnl: 0,
        unrealized_pnl: 0, total_estimated_fees: 0, benchmark_return: null, excess_return: null,
        total_trades: 0, open_trades: 0, closed_trades: 0, win_rate: null,
        profit_loss_ratio: null, avg_holding_days: null, avg_excess_vs_topk: null,
      },
      nav_series: [], monthly_returns: [], open_positions: [], symbol_attribution: [], regime_attribution: [],
    } })),
    runScreening: vi.fn(), listScreeningSnapshots: vi.fn(), getScreeningSnapshot: vi.fn(),
    listBacktests: vi.fn(), getBacktestDetail: vi.fn(), getBacktestNav: vi.fn(), getBacktestQuantiles: vi.fn(), listBacktestTrades: vi.fn(), startBacktest: vi.fn(),
  };
  return api;
}

function renderPage(api = defaultApi(), props: { activeTab?: 'trades' | 'data'; draft?: { tsCode: string; snapshotId?: number; signalDate?: string } | null; onConsumeDraft?: () => void } = {}) {
  Object.defineProperty(window, 'tideseeker', {
    configurable: true,
    value: { api, engine: { getLifecycleState: vi.fn(), restart: vi.fn(), onLifecycleChange: vi.fn(() => () => undefined) } },
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0, staleTime: 0 } } });
  const onConsumeDraft = props.onConsumeDraft ?? vi.fn();
  const view = render(<QueryClientProvider client={client}><JournalDataCenterPage activeTab={props.activeTab ?? 'trades'} onTabChange={vi.fn()} draft={props.draft ?? null} onConsumeDraft={onConsumeDraft} onOpenStock={vi.fn()} /></QueryClientProvider>);
  return { ...view, api, client, onConsumeDraft };
}

beforeEach(() => { vi.clearAllMocks(); jobState.status = 'READY'; });
afterEach(() => cleanup());

describe('JournalDataCenter', () => {
  it('wraps keyboard focus inside the trade dialog and restores the trigger on cancel', async () => {
    renderPage();
    const trigger = await screen.findByRole('button', { name: '记录新交易' });
    trigger.focus();
    fireEvent.click(trigger);
    const dialog = screen.getByRole('dialog');
    const first = within(dialog).getAllByText('取消')[0]!;
    const last = within(dialog).getByText('保存交易');
    first.focus();
    fireEvent.keyDown(first, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(last);
    fireEvent.keyDown(last, { key: 'Tab' });
    expect(document.activeElement).toBe(first);
    fireEvent(dialog, new Event('cancel', { cancelable: true }));
    expect(document.activeElement).toBe(trigger);
  });

  it('reaches the 101st trade, resets filters, and clamps the last page after deletion', async () => {
    const api = defaultApi();
    let total = 101;
    api.listJournalTrades.mockImplementation(async (q?: { offset?: number }) => {
      const offset = q?.offset ?? 0;
      const items = offset >= total ? [] : [{ ...openTrade, note: offset ? '最早一笔' : '最新一笔' }];
      return { data: { items, total, limit: 100, offset, summary: { ...tradeSummary, total_trades: total } } };
    });
    renderPage(api);
    await screen.findByText('最新一笔');
    fireEvent.click(screen.getByRole('button', { name: '下一页交易' }));
    await screen.findByText('最早一笔');
    expect(api.listJournalTrades).toHaveBeenLastCalledWith({ limit: 100, offset: 100, status: 'ALL' });
    fireEvent.change(screen.getByLabelText('持仓状态'), { target: { value: 'OPEN' } });
    await screen.findByText('最新一笔');
    expect(api.listJournalTrades).toHaveBeenLastCalledWith({ limit: 100, offset: 0, status: 'OPEN' });
    fireEvent.click(screen.getByRole('button', { name: '下一页交易' }));
    await screen.findByText('最早一笔');
    fireEvent.click(screen.getByLabelText('删除 600001.SH 交易记录'));
    total = 100;
    fireEvent.click(within(screen.getByRole('alertdialog')).getByText('确认删除'));
    await screen.findByText('最新一笔');
    expect(api.listJournalTrades).toHaveBeenLastCalledWith({ limit: 100, offset: 0, status: 'OPEN' });
  });

  it('only offers workspace tools in the local data center, without loading snapshots on entry', async () => {
    const api = { ...defaultApi(), listMarketVersions: vi.fn() };
    const view = renderPage(api);
    await screen.findByText('还没有符合条件的交易记录');
    expect(screen.queryByRole('button', { name: '备份与恢复' })).toBeNull();
    view.unmount();
    renderPage(api, { activeTab: 'data' });
    expect(await screen.findByRole('button', { name: '行情快照' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '备份与恢复' })).toBeTruthy();
    expect(api.listMarketVersions).not.toHaveBeenCalled();
  });

  it('does not add overlapping calendar sessions or count empty indices as loaded', async () => {
    const api = defaultApi();
    const series = { start: '2025-01-02', end: '2025-01-03', covered_sessions: 2, coverage_pct: 100 };
    api.getDataCoverage.mockResolvedValue({ data: { ...coverage(), index_daily: {
      '000300.SH': series, '000852.SH': series, '000985.CSI': { start: null, end: null, covered_sessions: 0, coverage_pct: 0 },
    } } });
    renderPage(api, { activeTab: 'data' });
    expect(await screen.findByText('2 / 3 个指数有记录')).toBeTruthy();
    expect(screen.queryByText('4 个已覆盖交易日')).toBeNull();
    expect(screen.getByText(/中证全指：0 日/)).toBeTruthy();
  });

  it('never sends partial codes to the trade API and clears only the security filter', async () => {
    const { api } = renderPage();
    await screen.findByText('还没有符合条件的交易记录');
    const input = screen.getByRole('combobox', { name: '证券代码' });
    fireEvent.change(screen.getByLabelText('持仓状态'), { target: { value: 'OPEN' } });
    await waitFor(() => expect(api.listJournalTrades).toHaveBeenLastCalledWith({ limit: 100, offset: 0, status: 'OPEN' }));
    const before = api.listJournalTrades.mock.calls.length;
    fireEvent.change(input, { target: { value: '000' } });
    await screen.findByRole('listbox');
    expect(api.listJournalTrades.mock.calls.length).toBe(before);
    fireEvent.click(screen.getByRole('option', { name: /平安银行/ }));
    await waitFor(() => expect(api.listJournalTrades).toHaveBeenLastCalledWith({ limit: 100, offset: 0, status: 'OPEN', ts_code: '000001.SZ' }));
    fireEvent.change(input, { target: { value: '' } });
    await waitFor(() => expect(api.listJournalTrades).toHaveBeenLastCalledWith({ limit: 100, offset: 0, status: 'OPEN' }));
    expect(screen.queryByText(/当前显示：/)).toBeNull();
    expect(screen.queryByRole('listbox')).toBeNull();
  });

  it('preserves the source snapshot when entering the same stock again', async () => {
    const { api } = renderPage(defaultApi(), { draft: { tsCode: '600000.SH', snapshotId: 42, signalDate: '2025-06-30' } });
    const dialog = within(await screen.findByRole('dialog'));
    const input = dialog.getByLabelText('证券代码');
    fireEvent.change(input, { target: { value: '600000' } });
    fireEvent.click(await dialog.findByRole('option', { name: /浦发银行/ }));
    fireEvent.change(dialog.getByLabelText('入场价格'), { target: { value: '10' } });
    fireEvent.change(dialog.getByLabelText('入场股数'), { target: { value: '100' } });
    fireEvent.click(dialog.getByRole('button', { name: '保存交易' }));
    await waitFor(() => expect(api.createJournalTrade).toHaveBeenCalledWith(expect.objectContaining({ ts_code: '600000.SH', snapshot_id: 42 })));
  });

  it('resolves a different stock for a new trade without reusing the signal snapshot', async () => {
    const { api } = renderPage(defaultApi(), { draft: { tsCode: '600001.SH', snapshotId: 42, signalDate: '2025-06-30' } });
    const dialog = within(await screen.findByRole('dialog'));
    const input = dialog.getByLabelText('证券代码');
    fireEvent.change(input, { target: { value: 'pfyh' } });
    fireEvent.click(await dialog.findByRole('option', { name: /浦发银行/ }));
    fireEvent.change(dialog.getByLabelText('入场价格'), { target: { value: '10' } });
    fireEvent.change(dialog.getByLabelText('入场股数'), { target: { value: '100' } });
    fireEvent.click(dialog.getByRole('button', { name: '保存交易' }));
    await waitFor(() => expect(api.createJournalTrade).toHaveBeenCalledWith({ ts_code: '600000.SH', entry_date: '2025-06-30', entry_price: 10, entry_shares: 100, note: null }));
  });

  it('shows friendly trade and local data empty states in a blank workspace', async () => {
    const api = defaultApi();
    const view = renderPage(api);
    expect(await screen.findByText('还没有符合条件的交易记录')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
    view.unmount();

    renderPage(api, { activeTab: 'data' });
    expect(await screen.findByText(/本机工作区尚无行情数据/)).toBeTruthy();
    expect(await screen.findByText('还没有同步运行记录')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('opens the daily tile on demand, resolves pinyin and filters real rows separately from gaps', async () => {
    const api = defaultApi();
    const bounds = { ...coverage().daily_bars, valid_stock_count: 2, start: '2025-05-01', end: '2025-06-30' };
    api.getDataCoverage.mockResolvedValue({ data: { ...coverage(), daily_bars: bounds } });
    const bar = { open: 10, high: 11, low: 9, close: 10.22, amount: 5000, volume: 500, total_mv: null };
    api.getStockDailyRecords.mockResolvedValue({ data: {
      ts_code: '600000.SH', name: '浦发银行',
      items: [
        { date: '2025-06-30', status: 'MISSING', bar: null },
        { date: '2025-06-29', status: 'NON_TRADING', bar: null },
        { date: '2025-06-28', status: 'CALENDAR_UNKNOWN', bar: null },
        { date: '2025-06-27', status: 'SUSPENSION_FLAG', bar: { ...bar, amount: 0, volume: 0 } },
        ...Array.from({ length: 9 }, (_, i) => ({ date: '2025-06-' + (26 - i), status: 'RECORDED' as const, bar })),
      ],
    } });
    renderPage(api, { activeTab: 'data' });
    const tile = await screen.findByRole('button', { name: /日线行情.*查看明细/ });
    expect(screen.queryByRole('region', { name: '日线明细' })).toBeNull();
    fireEvent.click(tile);
    const panel = within(screen.getByRole('region', { name: '日线明细' }));
    const picker = panel.getByRole('combobox');
    fireEvent.change(picker, { target: { value: 'pfyh' } });
    const option = await panel.findByRole('option', { name: /浦发银行/ });
    expect(api.getStockDailyRecords).not.toHaveBeenCalled();
    fireEvent.click(option);
    const table = within(await panel.findByRole('table'));
    expect(api.getStockDailyRecords).toHaveBeenCalledWith('600000.SH', { start: '2025-06-01', end: '2025-06-30' });
    expect(table.getByText('非交易日')).toBeTruthy();
    expect(table.getByText('日历未确认')).toBeTruthy();
    expect(panel.getByText(/不代表当日成交/)).toBeTruthy();
    expect(table.getAllByText('10.22').length).toBeGreaterThan(0);
    fireEvent.click(panel.getByRole('button', { name: '下一页' }));
    expect(table.getByText('2025-06-18')).toBeTruthy();
    fireEvent.click(panel.getByRole('button', { name: /交易日无记录 1/ }));
    expect(table.getAllByRole('row')).toHaveLength(2);
    expect(table.getByText('2025-06-30')).toBeTruthy();
    fireEvent.click(panel.getByRole('button', { name: /停牌标记 1/ }));
    expect(table.getByText('2025-06-27')).toBeTruthy();
    expect(table.getAllByText('0')).toHaveLength(2);
    expect(table.getByText('—')).toBeTruthy();
    fireEvent.change(panel.getByLabelText('起始日期'), { target: { value: '2025-07-01' } });
    expect(panel.queryByRole('table')).toBeNull();
    fireEvent.click(panel.getByRole('button', { name: '查询日线' }));
    expect(panel.getByRole('alert').textContent).toContain('不能晚于');
    expect(api.getStockDailyRecords).toHaveBeenCalledTimes(1);
    fireEvent.click(tile);
    expect(screen.queryByRole('region', { name: '日线明细' })).toBeNull();
    expect(api.startDataSync).not.toHaveBeenCalled();
  });

  it('never keeps stale quotes after an edit and can retry a failed daily read', async () => {
    const api = defaultApi();
    api.getStockDailyRecords.mockResolvedValueOnce({ error: {
      code: 'RESOURCE_NOT_FOUND', message: 'No local security or bars', details: null,
    } }).mockResolvedValue({ data: {
      ts_code: '000001.SZ', name: null, items: [{ date: '2025-06-30', status: 'MISSING', bar: null }],
    } });
    renderPage(api, { activeTab: 'data' });
    fireEvent.click(await screen.findByRole('button', { name: /日线行情/ }));
    const panel = within(screen.getByRole('region', { name: '日线明细' }));
    for (const name of ['起始日期', '截止日期']) {
      fireEvent.change(panel.getByLabelText(name), { target: { value: '2025-06-30' } });
    }
    const picker = panel.getByRole('combobox');
    fireEvent.change(picker, { target: { value: '000001' } });
    fireEvent.keyDown(picker, { key: 'Enter' });
    expect(await panel.findByText(/未找到这只股票/)).toBeTruthy();
    fireEvent.click(panel.getByRole('button', { name: '查询日线' }));
    expect(await panel.findByRole('table')).toBeTruthy();
    expect(api.getStockDailyRecords).toHaveBeenCalledTimes(2);
    fireEvent.change(picker, { target: { value: '浦发' } });
    expect(panel.queryByRole('table')).toBeNull();
    expect(api.getStockDailyRecords).toHaveBeenCalledTimes(2);
  });

  it('displays data coverage in percentage points', async () => {
    const api = defaultApi();
    const data = coverage();
    data.valuation_daily.coverage_pct = 50;
    data.financial_pit.coverage_pct = 100;
    api.getDataCoverage.mockResolvedValue({ data });
    renderPage(api, { activeTab: 'data' });
    const section = await screen.findByRole('region', { name: '数据覆盖度' });
    expect(await within(section).findByText(/覆盖 0%$/)).toBeTruthy();
    expect(within(section).getByText(/覆盖 50%$/)).toBeTruthy();
    expect(within(section).getByText(/覆盖 100%$/)).toBeTruthy();
  });

  it('creates a trade, supports partial close splitting, and records a complete close', async () => {
    const api = defaultApi();
    renderPage(api);
    await screen.findByText('还没有符合条件的交易记录');
    fireEvent.click(screen.getByRole('button', { name: '记录第一笔交易' }));
    const dialog = screen.getByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('证券代码'), { target: { value: '600001.SH' } });
    fireEvent.change(within(dialog).getByLabelText('实际入场日'), { target: { value: '2025-06-30' } });
    fireEvent.change(within(dialog).getByLabelText('入场价格'), { target: { value: '12.5' } });
    fireEvent.change(within(dialog).getByLabelText('入场股数'), { target: { value: '100' } });
    fireEvent.click(within(dialog).getByRole('button', { name: '保存交易' }));
    await waitFor(() => expect(api.createJournalTrade).toHaveBeenCalledWith({ ts_code: '600001.SH', entry_date: '2025-06-30', entry_price: 12.5, entry_shares: 100, note: null }));

    const closeButton = await screen.findByRole('button', { name: '平仓 / 编辑' });
    fireEvent.click(closeButton);
    const editDialog = screen.getByRole('dialog');
    fireEvent.change(within(editDialog).getByLabelText('平仓日（可选）'), { target: { value: '2025-07-15' } });
    fireEvent.change(within(editDialog).getByLabelText('平仓价格（可选）'), { target: { value: '13' } });
    fireEvent.change(within(editDialog).getByLabelText('平仓股数（可选）'), { target: { value: '50' } });
    expect(await within(editDialog).findByText(/将自动拆单/)).toBeTruthy();
    fireEvent.click(within(editDialog).getByRole('button', { name: '保存更改' }));
    await waitFor(() => expect(api.partialCloseJournalTrade).toHaveBeenCalledWith(8, { exit_date: '2025-07-15', exit_price: 13, exit_shares: 50, note: null }));
    expect(api.updateJournalTrade).not.toHaveBeenCalled();

    // Close the remaining 50 shares in full.
    const remainingCloseBtn = await screen.findByRole('button', { name: '平仓 / 编辑' });
    fireEvent.click(remainingCloseBtn);
    const editDialog2 = screen.getByRole('dialog');
    fireEvent.change(within(editDialog2).getByLabelText('平仓日（可选）'), { target: { value: '2025-07-16' } });
    fireEvent.change(within(editDialog2).getByLabelText('平仓价格（可选）'), { target: { value: '13.5' } });
    fireEvent.change(within(editDialog2).getByLabelText('平仓股数（可选）'), { target: { value: '50' } });
    fireEvent.click(within(editDialog2).getByRole('button', { name: '保存更改' }));
    await waitFor(() => expect(api.updateJournalTrade).toHaveBeenCalledWith(8, { exit_date: '2025-07-16', exit_price: 13.5, exit_shares: 50, note: null }));
  });

  it('shows the adjusted-price correction badge and requires confirmation before deletion', async () => {
    const api = defaultApi([{ ...openTrade, exit_date: '2025-07-15',
      exit_shares: 100, exit_price: 13, realized_return_pct: 0.04,
      realized_return_source: 'ADJUSTED', is_adj_corrected: true }]);
    renderPage(api);
    expect(await screen.findByText('已复权修正')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '删除 600001.SH 交易记录' }));
    expect(screen.getByRole('alertdialog')).toBeTruthy();
    expect(api.deleteJournalTrade).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '确认删除' }));
    await waitFor(() => expect(api.deleteJournalTrade).toHaveBeenCalledWith(7));
  });

  it.each([
    ['RETAINED', '沿用同日旧值'],
    ['MIXED', '多种来源'],
    ['UNKNOWN', '来源未核实'],
    ['NATIVE', '数据源直接提供'],
    ['DERIVED_PE_TTM', '按 PE 推算'],
  ])('distinguishes the latest cap write from the sync provider: %s', async (mode, label) => {
    const api = defaultApi();
    api.getDataCoverage.mockResolvedValue({ data: {
      ...coverage(), latest_sync: { provider: 'baostock', status: 'DONE', pit_mode: null, st_mode: null, mv_mode: mode },
    } });
    renderPage(api, { activeTab: 'data' });
    expect((await screen.findByText(`本次市值 · ${label}`)).title).toContain('沿用值不是本次数据源提供');
    expect(screen.getByText(/最近来源 · baostock · 已完成/)).toBeTruthy();
  });

  it('confirms checkpoint loss, deletes only the selected history and keeps coverage provenance', async () => {
    const api = defaultApi();
    const run = {
      id: 'sync-partial', record_revision: 4, publication_held: false, provider: 'baostock', sync_scope: '2025-07-01:2025-08-01:baostock',
      status: 'PARTIAL', pit_mode: null, st_mode: null, mv_mode: null, has_delisted: null,
      created_at: '2025-08-01T08:00:00Z', checkpoints: { total: 3, done: 1, failed: 1, pending: 1 },
    };
    api.getDataCoverage.mockResolvedValue({ data: {
      ...coverage(), latest_sync: { provider: 'akshare', status: 'DONE', pit_mode: null, st_mode: null, mv_mode: null },
      warnings: [
        { code: 'MARKET_CAP_UNAVAILABLE', message: 'Market cap unavailable', severity: 'WARNING' },
        { code: 'FINANCIAL_DATA_SPARSE', message: 'Sparse', severity: 'WARNING' },
      ],
    } });
    api.listDataSyncRuns.mockResolvedValueOnce({ data: { items: [run], total: 1, limit: 20, offset: 0 } });
    api.deleteDataSyncRun.mockResolvedValue({ data: { deleted: true, id: run.id, cleanup_pending: true } });
    renderPage(api, { activeTab: 'data' });
    const remove = await screen.findByRole('button', { name: /删除同步记录 baostock/ });
    fireEvent.click(remove);
    const dialog = within(screen.getByRole('alertdialog'));
    expect(dialog.getByText(/无法再从这些检查点继续同步。已入库的行情和财报不受影响/)).toBeTruthy();
    fireEvent.click(dialog.getByText('取消'));
    expect(api.deleteDataSyncRun).not.toHaveBeenCalled();
    fireEvent.click(remove);
    fireEvent.click(within(screen.getByRole('alertdialog')).getByText('删除记录'));
    await screen.findByText('还没有同步运行记录');
    expect(api.deleteDataSyncRun).toHaveBeenCalledWith(run.id, { expected_revision: 4 });
    expect(screen.getByText(/部分临时文件待下次引擎启动/)).toBeTruthy();
    expect(screen.getByText(/最近来源 · akshare · 已完成/)).toBeTruthy();
    expect(screen.getByText(/当前行情缺少市值数据/)).toBeTruthy();
    expect(screen.getByText(/覆盖不足 10% 的交易日/)).toBeTruthy();
    expect(screen.getByText('MARKET_CAP_UNAVAILABLE').closest('details')?.open).toBe(false);
  });

  it('never offers removal for unknown or active runs and retreats from an emptied last page', async () => {
    const api = defaultApi();
    let runs = Array.from({ length: 21 }, (_, i) => ({
      id: String(i), record_revision: i, publication_held: false, provider: 'baostock', sync_scope: 'daily',
      status: i === 20 ? 'DONE' : i % 2 ? 'RUNNING' : 'UNKNOWN', pit_mode: null, st_mode: null,
      mv_mode: null, has_delisted: null, created_at: null, checkpoints: { total: 1, done: 1, failed: 0, pending: 0 },
    }));
    api.listDataSyncRuns.mockImplementation(async ({ offset = 0 } = {}) => ({
      data: { items: runs.slice(offset, offset + 20), total: runs.length, limit: 20, offset },
    }));
    api.deleteDataSyncRun.mockResolvedValueOnce({
      error: { code: 'CONFLICT', message: 'busy', details: { reason: 'SYNC_BUSY' } },
    }).mockImplementation(async (id) => {
      runs = runs.filter((run) => run.id !== id);
      return { data: { deleted: true, id, cleanup_pending: false } };
    });
    renderPage(api, { activeTab: 'data' });
    await screen.findByText('1–20 / 21');
    expect(screen.queryByRole('button', { name: /删除同步记录/ })).toBeNull();
    fireEvent.click(screen.getByText('下一页'));
    const remove = await screen.findByRole('button', { name: /删除同步记录/ });
    fireEvent.click(remove);
    fireEvent.click(within(screen.getByRole('alertdialog')).getByText('删除记录'));
    await screen.findByText(/同步任务正在运行或排队/);
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
    fireEvent.click(remove);
    fireEvent.click(within(screen.getByRole('alertdialog')).getByText('删除记录'));
    await screen.findByText('已删除同步记录，已入库的数据不受影响。');
    await waitFor(() => expect(api.listDataSyncRuns).toHaveBeenLastCalledWith({ limit: 20, offset: 0 }));
    expect(api.deleteDataSyncRun).toHaveBeenLastCalledWith('20', { expected_revision: 20 });
    expect(screen.queryByText('下一页')).toBeNull();
  });

  it('expands a sync run to show partition checkpoints', async () => {
    const api = defaultApi();
    api.listDataSyncRuns.mockResolvedValue({ data: { items: [{ id: 'sync-1', record_revision: 0, publication_held: false, provider: 'baostock', sync_scope: 'daily', status: 'FAILED', pit_mode: null, st_mode: null, mv_mode: null, has_delisted: null, created_at: '2025-08-01T08:00:00Z', checkpoints: { total: 1, done: 0, failed: 1, pending: 0 } }], total: 1, limit: 20, offset: 0 } });
    api.getDataSyncRun.mockImplementation(async (_id, query) => ({ data: { total: 51, limit: 50, offset: query?.offset ?? 0, id: 'sync-1', record_revision: 0, publication_held: false, provider: 'baostock', sync_scope: 'daily', status: 'FAILED', pit_mode: null, st_mode: null, mv_mode: null, has_delisted: null, created_at: '2025-08-01T08:00:00Z', checkpoints: [{ sync_scope: 'daily_bars', partition_key: query?.offset ? 'page-two' : '2025-07', status: 'FAILED', rows_fetched: 0, retry_count: 2, error_message: 'SYNC_ADJUSTMENT_DISCONTINUITY' }] } }));
    renderPage(api, { activeTab: 'data' });
    const run = (await screen.findByTitle('2025-08-01T08:00:00Z')).closest('button')!;
    fireEvent.click(run);
    expect(await screen.findByText('daily_bars · 2025-07')).toBeTruthy();
    expect(screen.getByText('SYNC_ADJUSTMENT_DISCONTINUITY（复权连续性校验未通过）')).toBeTruthy();
    expect(screen.getByText('2')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '下一页' }));
    expect(await screen.findByText('daily_bars · page-two')).toBeTruthy();
    expect(api.getDataSyncRun).toHaveBeenCalledWith('sync-1', { limit: 50, offset: 50 });
    fireEvent.click(screen.getByRole('button', { name: '上一页' }));
    expect(await screen.findByText('daily_bars · 2025-07')).toBeTruthy();
  });

  it('consumes a source signal draft once while keeping its signal date read-only', async () => {
    const draft = { tsCode: '600001.SH', snapshotId: 42, signalDate: '2025-06-30' };
    const { onConsumeDraft, rerender, client } = renderPage(defaultApi(), { draft, onConsumeDraft: vi.fn() });
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/来源信号日（只读）/)).toBeTruthy();
    expect(within(dialog).getByLabelText('实际入场日')).toHaveProperty('value', '2025-06-30');
    await waitFor(() => expect(onConsumeDraft).toHaveBeenCalledOnce());
    rerender(<QueryClientProvider client={client}><JournalDataCenterPage activeTab="trades" onTabChange={vi.fn()} draft={draft} onConsumeDraft={onConsumeDraft} onOpenStock={vi.fn()} /></QueryClientProvider>);
    expect(onConsumeDraft).toHaveBeenCalledOnce();
  });

  it.each(['PARTIAL', 'FAILED'])('resumes the selected %s run by ID, provider and date range', async (status) => {
    const api = defaultApi();
    const job = {
      id: 'job-resume-1',
      kind: 'DATA_SYNC' as const,
      status: 'RUNNING' as const,
      progress_pct: 0,
      stage_code: 'SYNC_PLAN',
      stage_message: 'Planning partitions',
      created_at: '2026-12-11T01:40:00Z',
      updated_at: '2026-12-11T01:40:00Z',
      error: null,
      result: null,
    };
    api.startDataSync.mockResolvedValue({ data: { job } });
    api.listDataSyncRuns.mockResolvedValue({
      data: {
        items: [
          {
            id: '193ac947-2e4a-4b93-8351-517493832c58',
            record_revision: 0,
            publication_held: false,
            provider: 'baostock',
            sync_scope: '2026-06-11:2026-12-10:baostock',
            status,
            pit_mode: null,
            st_mode: null,
            mv_mode: null,
            has_delisted: null,
            created_at: '2026-12-10T09:35:09Z',
            checkpoints: { total: 5244, done: 691, failed: 1, pending: 4552 },
          },
          {
            id: 'sync-tushare',
            record_revision: 0,
            publication_held: false,
            provider: 'tushare_pro',
            sync_scope: '2026-06-11:2026-12-10:tushare_pro',
            status: 'PARTIAL',
            pit_mode: null,
            st_mode: null,
            mv_mode: null,
            has_delisted: null,
            created_at: '2026-12-10T08:00:00Z',
            checkpoints: { total: 10, done: 5, failed: 1, pending: 4 },
          },
          {
            id: 'sync-done',
            record_revision: 0,
            publication_held: false,
            provider: 'baostock',
            sync_scope: '2026-05-01:2026-05-31:baostock',
            status: 'DONE',
            pit_mode: null,
            st_mode: null,
            mv_mode: null,
            has_delisted: null,
            created_at: '2026-12-09T08:00:00Z',
            checkpoints: { total: 10, done: 10, failed: 0, pending: 0 },
          },
        ],
        total: 3,
        limit: 20,
        offset: 0,
      },
    });
    renderPage(api, { activeTab: 'data' });
    const [baostockResume, tushareResume, extra] = await screen.findAllByRole('button', { name: '继续同步' });
    expect(extra).toBeUndefined();
    expect(baostockResume).toBeTruthy();
    expect(tushareResume).toHaveProperty('disabled', true);

    if (baostockResume) fireEvent.click(baostockResume);
    await waitFor(() => expect(api.startDataSync).toHaveBeenCalledWith({
      provider: 'baostock',
      run_id: '193ac947-2e4a-4b93-8351-517493832c58',
      start: '2026-06-11',
      end: '2026-12-10',
    }));
    expect(jobStore.trackJob).toHaveBeenCalledWith(job);
  });

  it('renders live performance KPIs, curve tabs, fee toggle, and compare-backtest shortcut', async () => {
    const api = defaultApi([openTrade]);
    api.listStrategies.mockResolvedValue({ data: { items: [{ id: 'a_share_mf_focus_v3', version: '3', is_builtin: true, is_active: true, content_hash: 'h' }], total: 1 } } as never);
    api.getJournalPerformance.mockResolvedValue({ data: {
      has_trades: true, strategy_id: null, benchmark: '000300.SH', include_fees: true,
      start_date: '2025-06-02', end_date: '2025-07-01', capital_source: 'USER', warnings: [],
      kpis: {
        initial_capital: 100000, current_equity: 108500, current_cash: 88500, current_market_value: 20000,
        current_exposure: 0.1843, total_return: 0.085, annualized_return: 0.42, max_drawdown: -0.032,
        max_drawdown_date: '2025-06-12', sharpe_ratio: 1.85, total_pnl: 8500, realized_pnl: 6500,
        unrealized_pnl: 2000, total_estimated_fees: 45, benchmark_return: 0.03, excess_return: 0.055,
        total_trades: 3, open_trades: 1, closed_trades: 2, win_rate: 1.0,
        profit_loss_ratio: null, avg_holding_days: 10, avg_excess_vs_topk: 0.02,
      },
      nav_series: [
        { trade_date: '2025-06-02', equity: 100000, cash: 80000, market_value: 20000, nav: 1.0, cumulative_return: 0, drawdown: 0, exposure: 0.2, positions: 1, benchmark_nav: 1.0, signal_regime: 'BULL_LARGE' },
        { trade_date: '2025-07-01', equity: 108500, cash: 88500, market_value: 20000, nav: 1.085, cumulative_return: 0.085, drawdown: 0, exposure: 0.1843, positions: 1, benchmark_nav: 1.03, signal_regime: 'OSC_SMALL' },
      ],
      monthly_returns: [
        { month: '2025-06', portfolio_return: 0.06, benchmark_return: 0.02, excess_return: 0.04, pnl: 6000, trade_count: 2 },
      ],
      open_positions: [
        { trade_id: 7, ts_code: '600001.SH', name: '浦发银行', industry_l1: '银行', strategy_id: 'a_share_mf_focus_v3', entry_date: '2025-06-30', entry_price: 10, entry_shares: 2000, current_close: 11, market_value: 22000, cost_basis: 20000, weight: 0.2, unrealized_pnl: 2000, unrealized_return_pct: 0.1, holding_trading_days: 2 },
      ],
      symbol_attribution: [
        { ts_code: '600001.SH', name: '浦发银行', trade_count: 1, closed_count: 0, open_count: 1, realized_pnl: 0, unrealized_pnl: 2000, total_pnl: 2000, win_rate: null },
      ],
      regime_attribution: [
        { regime: 'BULL_LARGE', trade_count: 2, closed_count: 2, win_rate: 1.0, avg_return_pct: 0.05, total_pnl: 6500 },
      ],
    } } as never);

    renderPage(api);
    expect(await screen.findByText('实盘跟单绩效')).toBeTruthy();
    expect(await screen.findByText('+8.50%')).toBeTruthy();

    // Default sub-tab is 全部台账; switch to 月度收益.
    fireEvent.click(screen.getByRole('tab', { name: '月度收益 (1)' }));
    expect(await screen.findByText('2025-06')).toBeTruthy();
    expect(screen.getByText(/满 2 个月后自动展开/)).toBeTruthy();

    // Toggle gross vs net fee mode.
    fireEvent.click(screen.getByRole('button', { name: '税前毛收益' }));
    await waitFor(() => expect(api.getJournalPerformance).toHaveBeenCalledWith(expect.objectContaining({ include_fees: false })));

    // Switch sub-tabs: positions and attribution.
    fireEvent.click(await screen.findByRole('tab', { name: '当前持仓 (1)' }));
    expect(await screen.findByText('浦发银行')).toBeTruthy();
    fireEvent.click(screen.getByRole('tab', { name: '盈亏归因' }));
    expect(await screen.findByText('个股盈亏贡献')).toBeTruthy();
    expect(screen.getByRole('cell', { name: '大盘趋势' })).toBeTruthy();
  });

  it('uses trading accounts as the single net-asset entry point and removes inline initial-capital input', async () => {
    const account = {
      id: 11, name: '主力多因子户', initial_capital: 100000, strategy_id: 'a_share_mf_focus_v3',
      include_fees: true, is_default: true, note: null, created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-24T00:00:00Z',
      as_of_date: '2026-12-24', net_deposits: 20000, net_capital: 120000, calibration_total: 500, last_calibration_date: '2026-12-24',
      current_equity: 120475, current_cash: 77875, current_market_value: 42600, current_exposure: 0.3536,
      total_pnl: 475, total_return: 0.003958, open_trades_count: 1, total_trades_count: 1,
    };
    const api = defaultApi([{ ...openTrade, strategy_id: 'a_share_mf_focus_v3', account_id: 11, account_name: '主力多因子户' }]);
    api.listStrategies.mockResolvedValue({ data: { items: [{ id: 'a_share_mf_focus_v3', version: '3', is_builtin: true, is_active: true, content_hash: 'h' }], total: 1 } } as never);
    api.listTradingAccounts.mockResolvedValue({ data: { items: [account], unassigned_trades_count: 0, unassigned_open_trades_count: 0 } } as never);
    api.getJournalPerformance.mockResolvedValue({ data: {
      has_trades: true, strategy_id: 'a_share_mf_focus_v3', account_id: 11, account_name: '主力多因子户',
      benchmark: '000300.SH', include_fees: true,
      start_date: '2026-12-24', end_date: '2026-12-24', capital_source: 'ACCOUNT', warnings: [],
      kpis: {
        initial_capital: 100000, net_deposits: 20000, calibration_total: 500, last_calibration_date: '2026-12-24',
        current_equity: 120475, current_cash: 77875, current_market_value: 42600,
        current_exposure: 0.3536, total_return: 0.003958, annualized_return: null, max_drawdown: 0,
        max_drawdown_date: null, sharpe_ratio: null, total_pnl: 475, realized_pnl: 0,
        unrealized_pnl: -25, total_estimated_fees: 25, benchmark_return: 0, excess_return: 0.003958,
        total_trades: 1, open_trades: 1, closed_trades: 0, win_rate: null,
        profit_loss_ratio: null, avg_holding_days: null, avg_excess_vs_topk: null,
      },
      nav_series: [
        { trade_date: '2026-12-24', equity: 120475, cash: 77875, market_value: 42600, nav: 1.003958, cumulative_return: 0.003958, drawdown: 0, exposure: 0.3536, positions: 1, benchmark_nav: 1.0, signal_regime: 'OSC_SMALL' },
      ],
      monthly_returns: [], open_positions: [], symbol_attribution: [], regime_attribution: [],
    } } as never);
    renderPage(api);
    expect(await screen.findByText('主力多因子户')).toBeTruthy();
    expect(screen.queryByLabelText('初始本金')).toBeNull();
    await waitFor(() => expect(api.getJournalPerformance).toHaveBeenCalledWith(expect.objectContaining({ account_id: 11 })));
    expect(await screen.findByText(/已记录首日建仓/)).toBeTruthy();
    expect(screen.queryByRole('img', { name: '实盘跟单净值与回撤曲线' })).toBeNull();
  });

  it('keeps previous account performance visible without flicker while switching accounts', async () => {
    const accA = {
      id: 1, name: '账户A', initial_capital: 300000, strategy_id: 'a_share_mf_focus_v3',
      include_fees: true, is_default: true, note: null, created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-24T00:00:00Z',
      as_of_date: '2026-12-24', net_deposits: 0, net_capital: 300000, calibration_total: 0, last_calibration_date: null,
      current_equity: 300110, current_cash: 257375, current_market_value: 42735, current_exposure: 0.1424,
      total_pnl: 110, total_return: 0.000367, open_trades_count: 1, total_trades_count: 1,
    };
    const accB = {
      id: 2, name: '账户B', initial_capital: 300000, strategy_id: 'a_share_st_focus_v2',
      include_fees: false, is_default: false, note: null, created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-24T00:00:00Z',
      as_of_date: '2026-12-24', net_deposits: 0, net_capital: 300000, calibration_total: 0, last_calibration_date: null,
      current_equity: 299979, current_cash: 216037, current_market_value: 83942, current_exposure: 0.2798,
      total_pnl: -21, total_return: -0.00007, open_trades_count: 1, total_trades_count: 1,
    };
    const makePerf = (acc: typeof accA, ret: number, pnl: number) => ({
      has_trades: true, strategy_id: acc.strategy_id, account_id: acc.id, account_name: acc.name,
      benchmark: '000300.SH' as const, include_fees: acc.include_fees,
      start_date: '2026-12-24', end_date: '2026-12-24', capital_source: 'ACCOUNT' as const, warnings: [],
      kpis: {
        initial_capital: acc.initial_capital, net_deposits: 0, calibration_total: 0, last_calibration_date: null,
        current_equity: acc.current_equity, current_cash: acc.current_cash, current_market_value: acc.current_market_value,
        current_exposure: acc.current_exposure, total_return: ret, annualized_return: null, max_drawdown: 0,
        max_drawdown_date: null, sharpe_ratio: null, total_pnl: pnl, realized_pnl: 0,
        unrealized_pnl: pnl, total_estimated_fees: 0, benchmark_return: 0, excess_return: ret,
        total_trades: 1, open_trades: 1, closed_trades: 0, win_rate: null,
        profit_loss_ratio: null, avg_holding_days: null, avg_excess_vs_topk: null,
      },
      nav_series: [
        { trade_date: '2026-12-24', equity: acc.current_equity, cash: acc.current_cash, market_value: acc.current_market_value, nav: 1 + ret, cumulative_return: ret, drawdown: 0, exposure: acc.current_exposure, positions: 1, benchmark_nav: 1.0, signal_regime: 'OSC_SMALL' },
      ],
      monthly_returns: [], open_positions: [], symbol_attribution: [], regime_attribution: [],
    });

    let resolveB!: (value: { data: ReturnType<typeof makePerf> }) => void;
    const api = defaultApi([openTrade]);
    api.listTradingAccounts.mockResolvedValue({ data: { items: [accA, accB], unassigned_trades_count: 0, unassigned_open_trades_count: 0 } } as never);
    api.getJournalPerformance.mockImplementation(async (params?: { account_id?: number | null }) => {
      if (params?.account_id === 2) {
        return new Promise((resolve) => { resolveB = resolve as never; }) as never;
      }
      return { data: makePerf(accA, 0.015, 4500) } as never;
    });

    renderPage(api);
    expect((await screen.findAllByText('+1.50%')).length).toBeGreaterThanOrEqual(1);

    fireEvent.click(screen.getByRole('button', { name: /账户B/ }));
    // Previous account KPIs stay mounted while account B is still fetching.
    expect(screen.queryByText('正在汇总实盘逐日净值…')).toBeNull();
    expect(screen.getAllByText('+1.50%').length).toBeGreaterThanOrEqual(1);
    await waitFor(() => expect(api.getJournalPerformance).toHaveBeenLastCalledWith({
      account_id: 2,
      benchmark: '000300.SH',
      include_fees: false,
    }));

    resolveB({ data: makePerf(accB, -0.0025, -750) });
    expect((await screen.findAllByText('-0.25%')).length).toBeGreaterThanOrEqual(1);
  });
});
