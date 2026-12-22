import './dialog-test-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { components } from '../../src/shared/api-types';
import type { NavigationGuard, StockContext } from '../../src/renderer/lib/navigation';
import { App } from '../../src/renderer/App';
import { TodayDashboardPage } from '../../src/renderer/pages/TodayDashboard';

const confirmNavigation = vi.hoisted(() => vi.fn<() => boolean>());
const jobMocks = vi.hoisted(() => ({
  store: { trackJob: vi.fn(), cancelJob: vi.fn(), pollInterval: vi.fn((value: number) => value), dismissNotice: vi.fn(), reportSyncConflict: vi.fn() },
}));

vi.mock('../../src/renderer/lib/job-store', () => ({
  jobStore: jobMocks.store,
  useJobStore: () => ({ engine: { status: 'READY', message: null }, jobs: [], syncBlocked: false, notice: null }),
}));
vi.mock('../../src/renderer/lib/useECharts', async () => {
  const React = await import('react');
  return { useECharts: () => React.useRef<HTMLDivElement>(null) };
});
vi.mock('../../src/renderer/components/JobProgressBar', () => ({ JobProgressBar: () => null }));
vi.mock('../../src/renderer/components/SyncDialog', () => ({ SyncDialog: () => null }));
vi.mock('../../src/renderer/pages/BacktestLab', async () => {
  const React = await import('react');
  return {
    BacktestLabPage: ({ selectedRunId, onSelectedRunIdChange, onOpenStock, backtestPreset, onConsumeBacktestPreset }: {
      selectedRunId?: string | null;
      onSelectedRunIdChange?: (runId: string | null) => void;
      onOpenStock?: (context: StockContext) => void;
      backtestPreset?: { strategyId: string } | null;
      onConsumeBacktestPreset?: () => void;
    }) => {
      const presetId = backtestPreset?.strategyId ?? null;
      const [strategyId, setStrategyId] = React.useState(presetId ?? 'a_share_mf_focus_v3');
      React.useEffect(() => {
        if (!presetId) return;
        setStrategyId(presetId);
        onConsumeBacktestPreset?.();
      }, [onConsumeBacktestPreset, presetId]);
      return React.createElement('section', { 'aria-label': 'Mock backtest page' },
      React.createElement('p', { 'data-testid': 'selected-run' }, selectedRunId ?? 'none'),
      React.createElement('p', { 'data-testid': 'selected-strategy' }, strategyId),
      React.createElement('button', { type: 'button', onClick: () => onSelectedRunIdChange?.('run-42') }, '选择运行'),
      React.createElement('button', { type: 'button', onClick: () => onOpenStock?.({ tsCode: '600001.SH', strategyId: 'alpha', tradeDate: '2025-06-30', source: 'backtest', returnTo: 'backtest' }) }, '回测下钻'));
    },
  };
});
vi.mock('../../src/renderer/pages/StrategyStudio', async () => {
  const React = await import('react');
  return {
    StrategyStudioPage: ({ onRegisterNavigationGuard, onGoToBacktest }: {
      onRegisterNavigationGuard?: (guard: NavigationGuard | null) => void;
      onGoToBacktest?: (strategyId: string) => void;
    }) => {
      const [dirty, setDirty] = React.useState(false);
      React.useEffect(() => {
        onRegisterNavigationGuard?.((proceed) => { if (!dirty || confirmNavigation()) proceed(); });
        return () => onRegisterNavigationGuard?.(null);
      }, [dirty, onRegisterNavigationGuard]);
      return React.createElement('section', { 'aria-label': 'Mock strategy studio' },
        React.createElement('p', { 'data-testid': 'strategy-dirty' }, dirty ? 'dirty' : 'clean'),
        React.createElement('button', { type: 'button', onClick: () => setDirty(true) }, '标记草稿'),
        React.createElement('button', { type: 'button', onClick: () => onGoToBacktest?.('custom_alpha') }, '去回测实验室验证'));
    },
  };
});
vi.mock('../../src/renderer/pages/StockDetail', async () => {
  const React = await import('react');
  return {
    StockDetailPage: ({ context, onReturn }: { context: StockContext | null; onReturn: () => void }) => React.createElement('section', { 'aria-label': 'Mock stock detail' },
      React.createElement('p', { 'data-testid': 'stock-context' }, `${context?.source ?? 'manual'}:${context?.tsCode ?? ''}:${context?.strategyId ?? ''}`),
      React.createElement('button', { type: 'button', onClick: onReturn }, '返回来源页')),
  };
});

type Trade = components['schemas']['JournalTradeItem'];
type Snapshot = components['schemas']['ScreeningSnapshotResponse'];

const candidate: components['schemas']['ScreeningSnapshotCandidate'] = {
  ts_code: '600001.SH', rank_no: 1, total_score: 73.4,
  factor_breakdown: { rps_20d: { raw: 0.18, percentile: 75, contribution: 22.5 } },
  risk_tags: [], user_action: null, user_note: null, name: '合成样本甲', industry_l1: '先进制造', close: 18.52, pct_chg: 2.35,
};
const snapshot: Snapshot = {
  id: 42, trade_date: '2025-06-30', strategy_id: 'a_share_mf_focus_v3', auto_regime: 'OSC_SMALL', effective_regime: 'BULL_SMALL',
  is_manual_override: false, active_sub_strategy: 'bull_small', universe_size: 1, candidates: [candidate],
};
const trade: Trade = {
  id: 3, ts_code: '600001.SH', entry_date: '2025-06-30', entry_price: 12, entry_shares: 100,
  exit_date: null, exit_price: null, exit_shares: null, model_rank_at_entry: null, regime_at_entry: null,
  realized_return_pct: null, benchmark_topk_return_pct: null, snapshot_id: 42, note: null, created_at: null, realized_return_source: 'PENDING', benchmark_source: 'AUTO', updated_at: null, is_adj_corrected: false,
};
const emptyCoverage: components['schemas']['DataCoverageResponse'] = {
  calendar: { start: null, end: null, trading_sessions: 0 },
  daily_bars: { start: null, end: null, valid_stock_count: 0, covered_sessions: 0, coverage_pct: 0 },
  index_daily: {}, valuation_daily: { covered_sessions: 0, coverage_pct: 0 },
  financial_pit: { covered_sessions: 0, coverage_pct: 0, pit_mode: null }, has_delisted: false, warnings: [],
};

function defaultApi() {
  return {
    getSystemStatus: vi.fn(async () => ({ data: { workspace_dir: 'test-workspace', schema_version: 3, tushare_configured: false, market_date_bounds: { start: '2025-01-02', end: '2025-06-30' }, latest_regime_date: null, latest_regime: null, active_jobs_count: 0 } })),
    getSystemHealth: vi.fn(async () => ({ data: { status: 'ok' as const } })),
    getDataCoverage: vi.fn(async () => ({ data: emptyCoverage })),
    getLatestRegime: vi.fn(async () => ({ data: { regime: null } })),
    listStrategies: vi.fn(async () => ({ data: { items: [{ id: 'a_share_mf_focus_v3', version: '1', is_builtin: true, is_active: true, content_hash: 'hash' }], total: 1 } })),
    listScreeningSnapshots: vi.fn(async () => ({ data: { items: [{ id: 42, trade_date: '2025-06-30', strategy_id: 'a_share_mf_focus_v3', auto_regime: 'OSC_SMALL', effective_regime: 'BULL_SMALL', is_manual_override: false, active_sub_strategy: 'bull_small', universe_size: 1 }], total: 1, limit: 50, offset: 0 } })),
    runScreening: vi.fn(async () => ({ data: { status: 'ok' as const, snapshot_id: 42, trade_date: '2025-06-30', strategy_id: 'a_share_mf_focus_v3', auto_regime: null, effective_regime: 'BULL_SMALL', is_manual_override: false, active_sub_strategy: 'bull_small', universe_size: 1, candidates: [] } })),
    getScreeningSnapshot: vi.fn(async () => ({ data: snapshot })),
    updateScreeningCandidate: vi.fn(async () => ({ data: { snapshot_id: 42, ts_code: '600001.SH', rank_no: 1, total_score: 73.4, factor_breakdown: {}, risk_tags: [], user_action: 'WATCH', user_note: 'note' } })),
    listJournalTrades: vi.fn(async () => ({ data: { items: [] as Trade[], total: 0, limit: 100, offset: 0, summary: { total_trades: 0, open_trades: 0, closed_trades: 0, win_rate: null, avg_realized_return_pct: null, avg_excess_return_pct: null } } })),
    listDataSyncRuns: vi.fn(async () => ({ data: { items: [], total: 0, limit: 20, offset: 0 } })),
    getDataSyncRun: vi.fn(), createJournalTrade: vi.fn(async () => ({ data: { trade } })), updateJournalTrade: vi.fn(), deleteJournalTrade: vi.fn(), startDataSync: vi.fn(),
    getJob: vi.fn(), cancelJob: vi.fn(), listStockDirectory: vi.fn(), getStockBars: vi.fn(), getStockAttribution: vi.fn(),
    listBacktests: vi.fn(), getBacktestDetail: vi.fn(), getBacktestNav: vi.fn(), getBacktestQuantiles: vi.fn(), listBacktestTrades: vi.fn(), startBacktest: vi.fn(),
  };
}

function installApi(api = defaultApi()) {
  Object.defineProperty(window, 'tideseeker', {
    configurable: true,
    value: { api, engine: { getLifecycleState: vi.fn(), restart: vi.fn(), onLifecycleChange: vi.fn(() => () => undefined) } },
  });
  return api;
}

function renderApp(api = defaultApi()) {
  installApi(api);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0, staleTime: 0 } } });
  Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, value: vi.fn() });
  return { ...render(<QueryClientProvider client={client}><App /></QueryClientProvider>), api, client };
}

beforeEach(() => {
  window.localStorage.clear();
  vi.clearAllMocks();
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe('App navigation', () => {
  it('keeps the strategy and second page with a selected snapshot on drilldown', async () => {
    const api = defaultApi();
    const custom = { ...snapshot, strategy_id: 'custom_alpha', active_sub_strategy: 'bull_small' };
    api.listStrategies.mockResolvedValue({ data: { items: ['a_share_mf_focus_v3', 'custom_alpha'].map((id) => ({
      id, version: '1', is_builtin: id !== 'custom_alpha', is_active: true, content_hash: 'hash',
    })), total: 2 } });
    api.listScreeningSnapshots.mockImplementation(async (q?: { offset?: number }) => ({
      data: { items: [q?.offset ? custom : { ...custom, id: 43 }], total: 51, limit: 50, offset: q?.offset ?? 0 },
    }));
    api.getScreeningSnapshot.mockResolvedValue({ data: custom });
    renderApp(api);
    fireEvent.click(screen.getByRole('button', { name: '今日决策看板' }));
    await screen.findByRole('option', { name: /custom_alpha · 1/ });
    fireEvent.change(screen.getByLabelText('策略'), { target: { value: 'custom_alpha' } });
    fireEvent.click(await screen.findByRole('button', { name: '下一页快照' }));
    await waitFor(() => expect(screen.getByLabelText('历史快照').querySelector('[value="42"]')).toBeTruthy());
    fireEvent.change(screen.getByLabelText('历史快照'), { target: { value: '42' } });
    fireEvent.click(await screen.findByRole('button', { name: '个股归因' }));
    expect(screen.getByTestId('stock-context').textContent).toBe('today:600001.SH:custom_alpha');
    fireEvent.click(screen.getByRole('button', { name: '返回来源页' }));
    await screen.findByText('合成样本甲');
    expect(screen.getByLabelText('策略')).toHaveProperty('value', 'custom_alpha');
    expect(screen.getByLabelText('历史快照')).toHaveProperty('value', '42');
    expect(api.listScreeningSnapshots).toHaveBeenLastCalledWith({ strategy_id: 'custom_alpha', offset: 50, limit: 50 });
  });

  it('does not send a late screening result into a newer dashboard after leaving', async () => {
    const api = defaultApi();
    const result = await api.runScreening();
    api.runScreening.mockClear();
    let finish!: (value: typeof result) => void;
    api.runScreening.mockImplementation(() => new Promise((resolve) => { finish = resolve; }));
    renderApp(api);
    fireEvent.click(screen.getByRole('button', { name: '今日决策看板' }));
    const generate = screen.getByRole('button', { name: '生成候选清单' });
    await waitFor(() => expect(generate).toHaveProperty('disabled', false));
    fireEvent.click(generate);
    fireEvent.click(screen.getByRole('button', { name: '风格回测实验室' }));
    fireEvent.click(screen.getByRole('button', { name: '今日决策看板' }));
    await screen.findByRole('option', { name: /2025-06-30/ });
    expect(api.runScreening).toHaveBeenCalledOnce();
    finish(result);
    await waitFor(() => expect(api.listScreeningSnapshots.mock.calls.length).toBeGreaterThan(2));
    expect(screen.getByLabelText('历史快照')).toHaveProperty('value', '');
    expect(api.getScreeningSnapshot).not.toHaveBeenCalled();
  });

  it('drills from a backtest trade into stock detail and restores the selected run on return', async () => {
    renderApp();
    fireEvent.click(screen.getByRole('button', { name: '选择运行' }));
    expect(screen.getByTestId('selected-run').textContent).toBe('run-42');
    fireEvent.click(screen.getByRole('button', { name: '回测下钻' }));
    expect(screen.getByTestId('stock-context').textContent).toBe('backtest:600001.SH:alpha');
    fireEvent.click(screen.getByRole('button', { name: '返回来源页' }));
    expect(screen.getByTestId('selected-run').textContent).toBe('run-42');
  });

  it('restores the selected snapshot after stock drilldown and return', async () => {
    const { api } = renderApp();
    fireEvent.click(screen.getByRole('button', { name: '今日决策看板' }));
    const generate = await screen.findByRole('button', { name: '生成候选清单' });
    await waitFor(() => expect(generate).toHaveProperty('disabled', false));
    fireEvent.click(generate);
    await waitFor(() => expect(api.runScreening).toHaveBeenCalledOnce(), { timeout: 5000 });
    await waitFor(() => expect(api.getScreeningSnapshot).toHaveBeenCalledWith(42), { timeout: 5000 });
    expect(await screen.findByRole('button', { name: '个股归因' }, { timeout: 5000 })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '个股归因' }));
    expect(screen.getByTestId('stock-context').textContent).toBe('today:600001.SH:a_share_mf_focus_v3');
    fireEvent.click(screen.getByRole('button', { name: '返回来源页' }));
    expect(await screen.findByText('合成样本甲')).toBeTruthy();
    expect(screen.getByLabelText('历史快照')).toHaveProperty('value', '42');
  });

  it('routes data coverage directly to the data tab and unlocks the strategy workshop', async () => {
    renderApp();
    const strategies = screen.getByRole('button', { name: '策略工坊' });
    expect(strategies).toHaveProperty('disabled', false);
    fireEvent.click(strategies);
    expect(await screen.findByRole('region', { name: 'Mock strategy studio' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '数据覆盖' }));
    expect(await screen.findByRole('tab', { name: '本地数据中心' })).toHaveProperty('ariaSelected', 'true');
    expect(await screen.findByText('数据覆盖度')).toBeTruthy();
  });

  it('guards sidebar and top-bar navigation while a strategy draft is dirty', async () => {
    const confirm = confirmNavigation.mockReturnValue(false);
    renderApp();
    fireEvent.click(screen.getByRole('button', { name: '策略工坊' }));
    fireEvent.click(await screen.findByRole('button', { name: '标记草稿' }));
    await waitFor(() => expect(screen.getByTestId('strategy-dirty').textContent).toBe('dirty'));

    fireEvent.click(screen.getByRole('button', { name: '风格回测实验室' }));
    expect(confirm).toHaveBeenCalledOnce();
    expect(screen.getByRole('region', { name: 'Mock strategy studio' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '数据覆盖' }));
    expect(confirm).toHaveBeenCalledTimes(2);
    expect(screen.getByRole('region', { name: 'Mock strategy studio' })).toBeTruthy();

    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByRole('button', { name: '数据覆盖' }));
    expect(await screen.findByRole('tab', { name: '本地数据中心' })).toHaveProperty('ariaSelected', 'true');
  });

  it('passes a strategy preset to the backtest page once and clears it after consumption', async () => {
    renderApp();
    fireEvent.click(screen.getByRole('button', { name: '策略工坊' }));
    fireEvent.click(await screen.findByRole('button', { name: '去回测实验室验证' }));
    await waitFor(() => expect(screen.getByTestId('selected-strategy').textContent).toBe('custom_alpha'));

    fireEvent.click(screen.getByRole('button', { name: '今日决策看板' }));
    fireEvent.click(screen.getByRole('button', { name: '风格回测实验室' }));
    expect(screen.getByTestId('selected-strategy').textContent).toBe('a_share_mf_focus_v3');
  });

  it('stops candidate action clicks from opening the attribution drawer', async () => {
    const api = installApi();
    const onOpenStock = vi.fn();
    const onCreateJournalDraft = vi.fn();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0, staleTime: 0 } } });
    render(<QueryClientProvider client={client}><TodayDashboardPage onOpenStock={onOpenStock} onCreateJournalDraft={onCreateJournalDraft} /></QueryClientProvider>);
    const generate = await screen.findByRole('button', { name: '生成候选清单' });
    await waitFor(() => expect(generate).toHaveProperty('disabled', false));
    fireEvent.click(generate);
    const stockButton = await screen.findByRole('button', { name: '个股归因' });
    const row = stockButton.closest('tr');
    if (!row) throw new Error('candidate row was not rendered');
    const docClick = vi.fn();
    document.addEventListener('click', docClick);
    fireEvent.click(stockButton);
    document.removeEventListener('click', docClick);
    expect(onOpenStock).toHaveBeenCalledWith({ tsCode: '600001.SH', snapshotId: 42, strategyId: 'a_share_mf_focus_v3', tradeDate: '2025-06-30', source: 'today', returnTo: 'today' });
    expect(docClick).not.toHaveBeenCalled();
    expect(screen.queryByRole('dialog')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '记一笔交易' }));
    expect(onCreateJournalDraft).toHaveBeenCalledWith({ tsCode: '600001.SH', snapshotId: 42, signalDate: '2025-06-30' });
    expect(screen.queryByRole('dialog')).toBeNull();
    client.setQueryDefaults(['stock-attribution'], { gcTime: 60_000, staleTime: 10_000 });
    client.setQueryData(['stock-attribution', '600001.SH', 42], { staleNote: 'old' });
    fireEvent.click(screen.getByText('行内标记'));
    fireEvent.change(screen.getByLabelText('个人标记 600001.SH'), { target: { value: 'WATCH' } });
    fireEvent.change(screen.getByLabelText('候选备注 600001.SH'), { target: { value: '行内跟踪' } });
    fireEvent.click(screen.getByRole('button', { name: '保存标记与备注' }));
    await waitFor(() => expect(api.updateScreeningCandidate).toHaveBeenCalledWith(42, '600001.SH', { user_action: 'WATCH', user_note: '行内跟踪' }));
    await waitFor(() => expect(client.getQueryState(['stock-attribution', '600001.SH', 42])?.isInvalidated).toBe(true));
    expect(api.getScreeningSnapshot).toHaveBeenCalledWith(42);
  });

  it('toggles the sidebar between expanded and slim rail when clicking the top-left logo', async () => {
    renderApp();
    const collapseButton = screen.getByRole('button', { name: '收起侧边栏' });
    const aside = collapseButton.closest('aside');
    expect(aside?.getAttribute('data-collapsed')).toBe('false');
    expect(collapseButton.getAttribute('aria-expanded')).toBe('true');

    fireEvent.click(collapseButton);
    const expandButton = screen.getByRole('button', { name: '展开侧边栏' });
    expect(aside?.getAttribute('data-collapsed')).toBe('true');
    expect(expandButton.getAttribute('aria-expanded')).toBe('false');
    expect(window.localStorage.getItem('tideseeker.sidebarCollapsed')).toBe('true');

    // All navigation items remain accessible in the collapsed icon rail.
    fireEvent.click(screen.getByRole('button', { name: '今日决策看板' }));
    expect(await screen.findByRole('button', { name: '生成候选清单' })).toBeTruthy();

    fireEvent.click(expandButton);
    expect(aside?.getAttribute('data-collapsed')).toBe('false');
    expect(window.localStorage.getItem('tideseeker.sidebarCollapsed')).toBe('false');
  });

  it('keeps labels and theme controls mounted through a rail reversal without losing focus or selection', () => {
    renderApp();
    const toggle = screen.getByRole('button', { name: '收起侧边栏' });
    const brand = within(toggle).getByText('TideSeeker');
    const nav = screen.getByRole('button', { name: '策略工坊' });
    const label = within(nav).getByText('策略工坊');
    const caption = screen.getByText('本机盘后研究 · 本地引擎');
    const themes = within(screen.getByRole('group', { name: '界面主题' }));
    const dark = themes.getByRole('button', { name: '深色' });
    const darkLabel = within(dark).getByText('深色');

    toggle.focus();
    for (const collapsed of [true, false, true]) {
      fireEvent.click(toggle);
      expect(document.activeElement).toBe(toggle);
      expect(toggle.getAttribute('aria-expanded')).toBe(String(!collapsed));
      expect(within(toggle).getByText('TideSeeker')).toBe(brand);
      expect(within(nav).getByText('策略工坊')).toBe(label);
      expect(screen.getByText('本机盘后研究 · 本地引擎')).toBe(caption);
      expect(caption.getAttribute('aria-hidden')).toBe(String(collapsed));
      expect(themes.getAllByRole('button')).toHaveLength(3);
      expect(themes.getByRole('button', { name: '深色' })).toBe(dark);
      expect(within(dark).getByText('深色')).toBe(darkLabel);
    }
    fireEvent.click(dark);
    expect(dark.getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(toggle);
    expect(dark.getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(themes.getByRole('button', { name: '跟随系统' }));
    expect(dark.getAttribute('aria-pressed')).toBe('false');
  });

  it('uses the trade signal date as a one-time journal draft when crossing pages', async () => {
    renderApp();
    fireEvent.click(screen.getByRole('button', { name: '今日决策看板' }));
    const generate = await screen.findByRole('button', { name: '生成候选清单' });
    await waitFor(() => expect(generate).toHaveProperty('disabled', false));
    fireEvent.click(generate);
    fireEvent.click(await screen.findByRole('button', { name: '记一笔交易' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/来源信号日（只读）/)).toBeTruthy();
    expect(within(dialog).getByLabelText('实际入场日')).toHaveProperty('value', '2025-06-30');
    fireEvent.click(screen.getByRole('button', { name: '风格回测实验室' }));
    fireEvent.click(screen.getByRole('button', { name: '交易复盘与数据中心' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});
