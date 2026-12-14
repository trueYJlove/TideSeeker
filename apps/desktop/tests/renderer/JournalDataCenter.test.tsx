import './dialog-test-dom';
import type { ApiMethods } from '../../src/shared/ipc-contract';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { components } from '../../src/shared/api-types';
import { JournalDataCenterPage } from '../../src/renderer/pages/JournalDataCenter';
import { jobStore } from '../../src/renderer/lib/job-store';

const jobState = vi.hoisted(() => ({ status: 'READY' as 'READY' | 'STARTING' }));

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
    deleteJournalTrade: vi.fn(async (id: number) => { trades = trades.filter((item) => item.id !== id); return { data: { deleted: true, id } }; }),
    listDataSyncRuns: vi.fn<ApiMethods['listDataSyncRuns']>(async () => ({ data: { items: [], total: 0, limit: 20, offset: 0 } })),
    deleteDataSyncRun: vi.fn<ApiMethods['deleteDataSyncRun']>(),
    getDataSyncRun: vi.fn<ApiMethods['getDataSyncRun']>(), startDataSync: vi.fn(), getSystemHealth: vi.fn(), getJob: vi.fn(), cancelJob: vi.fn(),
    getLatestRegime: vi.fn(), listStrategies: vi.fn(), runScreening: vi.fn(), listScreeningSnapshots: vi.fn(), getScreeningSnapshot: vi.fn(),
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

  it('creates a trade, rejects a half close, and records a complete close', async () => {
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
    fireEvent.click(within(editDialog).getByRole('button', { name: '保存更改' }));
    expect(await within(editDialog).findByText(/不支持半平仓/)).toBeTruthy();
    expect(api.updateJournalTrade).not.toHaveBeenCalled();

    fireEvent.change(within(editDialog).getByLabelText('平仓股数（可选）'), { target: { value: '100' } });
    fireEvent.click(within(editDialog).getByRole('button', { name: '保存更改' }));
    await waitFor(() => expect(api.updateJournalTrade).toHaveBeenCalledWith(8, { exit_date: '2025-07-15', exit_price: 13, exit_shares: 100, note: null }));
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

  it('confirms checkpoint loss, deletes only the selected history and keeps coverage provenance', async () => {
    const api = defaultApi();
    const run = {
      id: 'sync-partial', record_revision: 4, provider: 'baostock', sync_scope: '2025-07-01:2025-08-01:baostock',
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
      id: String(i), record_revision: i, provider: 'baostock', sync_scope: 'daily',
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
    api.listDataSyncRuns.mockResolvedValue({ data: { items: [{ id: 'sync-1', record_revision: 0, provider: 'baostock', sync_scope: 'daily', status: 'FAILED', pit_mode: null, st_mode: null, mv_mode: null, has_delisted: null, created_at: '2025-08-01T08:00:00Z', checkpoints: { total: 1, done: 0, failed: 1, pending: 0 } }], total: 1, limit: 20, offset: 0 } });
    api.getDataSyncRun.mockImplementation(async (_id, query) => ({ data: { total: 51, limit: 50, offset: query?.offset ?? 0, id: 'sync-1', record_revision: 0, provider: 'baostock', sync_scope: 'daily', status: 'FAILED', pit_mode: null, st_mode: null, mv_mode: null, has_delisted: null, created_at: '2025-08-01T08:00:00Z', checkpoints: [{ sync_scope: 'daily_bars', partition_key: query?.offset ? 'page-two' : '2025-07', status: 'FAILED', rows_fetched: 0, retry_count: 2, error_message: '临时网络错误' }] } }));
    renderPage(api, { activeTab: 'data' });
    const run = (await screen.findByTitle('2025-08-01T08:00:00Z')).closest('button')!;
    fireEvent.click(run);
    expect(await screen.findByText('daily_bars · 2025-07')).toBeTruthy();
    expect(screen.getByText('临时网络错误')).toBeTruthy();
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

  it('resumes a partial sync run directly with its original provider and date range', async () => {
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
            id: 'sync-partial',
            record_revision: 0,
            provider: 'baostock',
            sync_scope: '2026-06-11:2026-12-10:baostock',
            status: 'PARTIAL',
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
      start: '2026-06-11',
      end: '2026-12-10',
    }));
    expect(jobStore.trackJob).toHaveBeenCalledWith(job);
  });
});
