import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { components } from '../../src/shared/api-types';
import { TodayDashboardPage } from '../../src/renderer/pages/TodayDashboard';

const jobStoreState = vi.hoisted(() => ({ status: 'READY' as 'STARTING' | 'READY' }));

vi.mock('../../src/renderer/lib/job-store', () => ({
  useJobStore: () => ({ engine: { status: jobStoreState.status, message: null }, jobs: [] }),
}));

vi.mock('../../src/renderer/lib/useECharts', async () => {
  const React = await import('react');
  return { useECharts: () => React.useRef<HTMLDivElement>(null) };
});

type ScreeningRun = components['schemas']['ScreeningRunResponse'];
type Snapshot = components['schemas']['ScreeningSnapshotResponse'];

const candidate: components['schemas']['ScreeningSnapshotCandidate'] = {
  ts_code: '600001.SH', rank_no: 1, total_score: 73.4,
  factor_breakdown: {
    rps_20d: { raw: 0.18, percentile: 75, contribution: 22.5 },
    profit_yoy: { raw: 0.24, percentile: 90, contribution: 9 },
  },
  risk_tags: [], user_action: null, user_note: null,
  name: '合成样本甲', industry_l1: '先进制造', close: 18.52, pct_chg: 2.35,
};

const snapshot: Snapshot = {
  id: 42, trade_date: '2025-06-30', strategy_id: 'a_share_mf_focus_v3',
  auto_regime: 'OSC_SMALL', effective_regime: 'BULL_SMALL', is_manual_override: true,
  active_sub_strategy: 'bull_small', universe_size: 4, candidates: [candidate],
};

const makeRun = (status: ScreeningRun['status'], snapshotId: number | null): ScreeningRun => ({
  status, snapshot_id: snapshotId, trade_date: '2025-06-30', strategy_id: 'a_share_mf_focus_v3',
  auto_regime: null, effective_regime: status === 'cash_only' ? 'BEAR_RISK_OFF' : null,
  is_manual_override: status === 'cash_only', active_sub_strategy: null,
  universe_size: 1,
  // Intentionally include a recognizable flat-only row to assert the UI never renders it.
  candidates: [{ ts_code: 'flat-only', rank_no: 9, total_score: 1 }],
});

function defaultApi() {
  return {
    getSystemStatus: vi.fn(async () => ({ data: {
      workspace_dir: '<workspace>', schema_version: 3, tushare_configured: false,
      market_date_bounds: { start: '2025-01-02', end: '2025-06-30' }, latest_regime_date: null,
      latest_regime: null, active_jobs_count: 0,
    } })),
    getLatestRegime: vi.fn(async () => ({ data: { regime: null } })),
    listStrategies: vi.fn(async () => ({ data: { items: [{ id: 'a_share_mf_focus_v3', version: '1', is_builtin: true, is_active: true, content_hash: 'local-hash' }], total: 1 } })),
    listScreeningSnapshots: vi.fn(async () => ({ data: { items: [], total: 0, limit: 50, offset: 0 } })),
    runScreening: vi.fn(async () => ({ data: makeRun('no_regime', null) })),
    getScreeningSnapshot: vi.fn(async () => ({ data: snapshot })),
    getSystemHealth: vi.fn(), getJob: vi.fn(), cancelJob: vi.fn(), getDataCoverage: vi.fn(), startDataSync: vi.fn(),
    getLatestRegimeUnused: vi.fn(), startBacktest: vi.fn(), listBacktests: vi.fn(), getBacktestDetail: vi.fn(),
    getBacktestNav: vi.fn(), getBacktestQuantiles: vi.fn(), listBacktestTrades: vi.fn(),
    runScreeningUnused: vi.fn(),
  };
}

function renderDashboard(api = defaultApi()) {
  Object.defineProperty(window, 'tideseeker', {
    configurable: true,
    value: { api, engine: { getLifecycleState: vi.fn(), restart: vi.fn(), onLifecycleChange: vi.fn(() => () => {}) } },
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0, staleTime: 0 } } });
  return { ...render(<QueryClientProvider client={client}><TodayDashboardPage /></QueryClientProvider>), api, client };
}

async function generateScreening() {
  const button = await screen.findByRole('button', { name: '生成候选清单' });
  await waitFor(() => expect(button).toHaveProperty('disabled', false));
  fireEvent.click(button);
}

beforeEach(() => {
  vi.clearAllMocks();
  jobStoreState.status = 'READY';
  Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, value: vi.fn() });
});
afterEach(() => cleanup());

describe('TodayDashboard', () => {
  it('does not infer a cash-only instruction from a restored empty defensive snapshot', async () => {
    const api = defaultApi();
    api.getScreeningSnapshot.mockResolvedValue({ data: {
      ...snapshot, effective_regime: 'BEAR_RISK_OFF', candidates: [],
    } });
    const { rerender, client } = renderDashboard(api);
    rerender(<QueryClientProvider client={client}><TodayDashboardPage selectedSnapshotId={42} /></QueryClientProvider>);
    expect(await screen.findByText('当前策略没有排名候选')).toBeTruthy();
    expect(screen.queryByText('本次策略配置为空仓')).toBeNull();
  });

  it('guides the user when latest_regime is null', async () => {
    renderDashboard();
    expect(await screen.findByText('暂无已确认的市场状态')).toBeTruthy();
    expect(screen.getByText(/顶部栏的“增量同步”/)).toBeTruthy();
    expect(screen.getByLabelText('目标交易日')).toHaveProperty('value', '2025-06-30');
  });

  it('holds all dashboard queries until the engine becomes READY', async () => {
    const api = defaultApi();
    api.runScreening.mockResolvedValue({ data: makeRun('ok', 42) } as never);
    jobStoreState.status = 'STARTING';
    const view = renderDashboard(api);

    expect(api.getSystemStatus).not.toHaveBeenCalled();
    expect(api.getLatestRegime).not.toHaveBeenCalled();
    expect(api.listStrategies).not.toHaveBeenCalled();
    expect(api.listScreeningSnapshots).not.toHaveBeenCalled();
    expect(api.getScreeningSnapshot).not.toHaveBeenCalled();
    expect(screen.queryByText('暂无已确认的市场状态')).toBeNull();
    const screeningButton = screen.getByRole('button', { name: '生成候选清单' });
    expect(screeningButton).toHaveProperty('disabled', true);
    const screeningForm = screeningButton.closest('form');
    if (!screeningForm) throw new Error('screening form was not rendered');
    fireEvent.submit(screeningForm);
    expect(api.runScreening).not.toHaveBeenCalled();

    jobStoreState.status = 'READY';
    view.rerender(<QueryClientProvider client={view.client}><TodayDashboardPage /></QueryClientProvider>);
    await waitFor(() => {
      expect(api.getSystemStatus).toHaveBeenCalledOnce();
      expect(api.getLatestRegime).toHaveBeenCalledOnce();
      expect(api.listStrategies).toHaveBeenCalledOnce();
      expect(api.listScreeningSnapshots).toHaveBeenCalledOnce();
    });
    await generateScreening();
    await waitFor(() => expect(api.getScreeningSnapshot).toHaveBeenCalledWith(42));
  });

  it('refreshes saved snapshots after a screening request times out', async () => {
    const api = defaultApi();
    api.runScreening.mockResolvedValue({ error: { code: 'ENGINE_TIMEOUT', message: '超时', details: null } } as never);
    const view = renderDashboard(api);
    const invalidate = vi.spyOn(view.client, 'invalidateQueries');

    await generateScreening();
    expect(await screen.findByText('请求超时 · 可稍后重试')).toBeTruthy();
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['screening-snapshots', 'a_share_mf_focus_v3'] });
  });

  it('refreshes detail when a rerun reuses the snapshot ID', async () => {
    const api = defaultApi();
    api.runScreening.mockResolvedValue({ data: makeRun('ok', 42) });
    api.getScreeningSnapshot.mockResolvedValueOnce({ data: snapshot }).mockResolvedValue({
      data: { ...snapshot, candidates: [{ ...candidate, ts_code: '600002.SH', name: 'Replacement' }] },
    });
    renderDashboard(api);
    await generateScreening();
    expect(await screen.findByText(candidate.name!)).toBeTruthy();
    await generateScreening();
    expect(await screen.findByText('Replacement')).toBeTruthy();
    expect(screen.queryByText(candidate.name!)).toBeNull();
    expect(api.getScreeningSnapshot).toHaveBeenCalledTimes(2);
  });

  it('shows the no_regime boundary and offers a manual-override path', async () => {
    const api = defaultApi();
    api.runScreening.mockResolvedValue({ data: makeRun('no_regime', null) } as never);
    renderDashboard(api);
    await generateScreening();
    expect(await screen.findByText('当前日期没有有效市场状态')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '选择人工覆写视角' }));
    expect(screen.getByText('人工覆写视角 · 大盘趋势')).toBeTruthy();
    expect(api.getScreeningSnapshot).not.toHaveBeenCalled();
  });

  it.each(['BEAR_RISK_OFF', 'BULL_SMALL'] as const)('explains cash-only configuration for %s without inferring advice', async (regime) => {
    const api = defaultApi();
    api.runScreening.mockResolvedValue({ data: { ...makeRun('cash_only', 51), effective_regime: regime } });
    renderDashboard(api);
    fireEvent.change(await screen.findByLabelText('市场视角'), { target: { value: regime } });
    await generateScreening();
    expect(await screen.findByText('本次策略配置为空仓')).toBeTruthy();
    expect(api.runScreening).toHaveBeenCalledWith(expect.objectContaining({ manual_override: regime }));
    expect(api.getScreeningSnapshot).not.toHaveBeenCalled();
  });

  it('fetches the persisted snapshot after an ok run and opens factor attribution from a named candidate row', async () => {
    const api = defaultApi();
    api.runScreening.mockResolvedValue({ data: makeRun('ok', 42) } as never);
    renderDashboard(api);
    fireEvent.change(await screen.findByLabelText('市场视角'), { target: { value: 'BULL_SMALL' } });
    await generateScreening();

    expect(await screen.findByText('合成样本甲')).toBeTruthy();
    await waitFor(() => expect(api.getScreeningSnapshot).toHaveBeenCalledWith(42));
    expect(screen.getByText('先进制造')).toBeTruthy();
    expect(screen.getByText('+2.35%')).toBeTruthy();
    expect(screen.queryByText('flat-only')).toBeNull();

    const candidateRow = screen.getByRole('row', { name: /合成样本甲/ });
    fireEvent.click(candidateRow);
    const dialog = await screen.findByRole('dialog');
    expect(dialog.textContent).toContain('原始值、截面百分位与贡献');
    expect(dialog.textContent).toContain('rps_20d');
    expect(dialog.textContent).toContain('22.5');
    expect(document.activeElement).toBe(dialog.querySelector('button[aria-label="关闭因子归因抽屉"]'));
    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(document.activeElement).toBe(candidateRow);
  });

  it('renders short-term sentiment card and position guidance when available', async () => {
    const api = defaultApi();
    api.getLatestRegime.mockResolvedValue({
      data: {
        regime: {
          trade_date: '2025-06-30',
          raw_regime: 'BEAR_RISK_OFF',
          confirmed_regime: 'BEAR_RISK_OFF',
          is_circuit_breaker: false,
          days_in_regime: 4,
          cooldown_remaining: 0,
          confidence_score: null,
          breadth_ma20: 0.30,
          comp_idx_dev: -0.03,
          comp_ma20_slope: -0.01,
          style_spread_20d: 0.01,
          mkt_amt_ratio: 1.18,
          panic_drop_ratio: 0.01,
        },
        short_term_sentiment: {
          trade_date: '2025-06-30',
          short_term_state: 'ST_BEAR_REBOUND',
          is_panic_veto: false,
          is_osc_sentiment_active: true,
          is_bear_pulse_active: true,
          limit_up_count: 68,
          limit_down_count: 5,
          limit_up_ratio: 0.015,
          limit_down_ratio: 0.001,
          limit_up_down_ratio: 13.6,
          prev_limit_up_premium: 0.024,
          prev_limit_up_win_rate: 0.65,
          up_stock_ratio: 0.62,
          breadth_ma5: 0.58,
          mkt_amt_ratio: 1.18,
          panic_drop_ratio: 0.01,
          suggested_max_positions: 2,
          suggested_single_weight: 0.25,
          suggested_total_exposure: 0.5,
        },
      } as never,
    });
    renderDashboard(api);
    expect(await screen.findByText('短线情绪门控')).toBeTruthy();
    expect(screen.getByText('熊市反抽')).toBeTruthy();
    expect(screen.getByText('+2.4%')).toBeTruthy();
    expect(screen.getByText('68 / 5')).toBeTruthy();
    expect(screen.getByText(/单票 ≤/)).toBeTruthy();
    expect(screen.getByText(/总仓位 ≤/)).toBeTruthy();
  });

  it('closes the inline mark popover on Escape, outside click, close button, and after save', async () => {
    const api = {
      ...defaultApi(),
      updateScreeningCandidate: vi.fn(async () => ({ data: { ...candidate, snapshot_id: 42, user_action: 'WATCH', user_note: 'ok' } })),
    };
    api.runScreening.mockResolvedValue({ data: makeRun('ok', 42) } as never);
    renderDashboard(api);
    await generateScreening();
    const trigger = await screen.findByRole('button', { name: '行内标记' });

    fireEvent.click(trigger);
    expect(screen.getByLabelText('个人标记 600001.SH')).toBeTruthy();
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByLabelText('个人标记 600001.SH')).toBeNull();

    fireEvent.click(trigger);
    expect(screen.getByLabelText('个人标记 600001.SH')).toBeTruthy();
    fireEvent.mouseDown(document.body);
    expect(screen.queryByLabelText('个人标记 600001.SH')).toBeNull();

    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole('button', { name: '关闭行内标记' }));
    expect(screen.queryByLabelText('个人标记 600001.SH')).toBeNull();

    fireEvent.click(trigger);
    fireEvent.change(screen.getByLabelText('个人标记 600001.SH'), { target: { value: 'WATCH' } });
    fireEvent.click(screen.getByRole('button', { name: '保存标记与备注' }));
    await waitFor(() => expect(api.updateScreeningCandidate).toHaveBeenCalledOnce());
    await waitFor(() => expect(screen.queryByLabelText('个人标记 600001.SH')).toBeNull());
  });

  it('renders strategy position guidance strip and holding advisory panel', async () => {
    const onOpenJournal = vi.fn();
    const api = defaultApi();
    api.getScreeningSnapshot.mockResolvedValue({
      data: {
        ...snapshot,
        target_exposure: 0.7,
        target_positions: 5,
        max_position_weight: 0.2,
        market_vol_20d: 0.264,
        sell_rank_buffer: 25,
        rebalance_period_days: 20,
        exposure_mode: 'vol_prop',
        holding_advisories: [
          {
            trade_id: 1,
            ts_code: '600009.SH',
            name: '机场样本',
            industry_l1: '交通运输',
            entry_date: '2025-05-15',
            entry_price: 30,
            entry_shares: 100,
            holding_trading_days: 22,
            rebalance_period_days: 20,
            is_rebalance_due: true,
            current_close: 28.5,
            unrealized_return_pct: -0.05,
            current_rank: 42,
            current_score: 51.2,
            sell_rank_buffer: 25,
            action: 'SELL',
            reason_code: 'RANK_BUFFER_EXIT',
            reason_text: '已持 22 个交易日，当前排名 #42 已跌出卖出缓冲线（#25），建议次日开盘卖出换仓。',
            risk_warnings: ['LIMIT_DOWN'],
            strategy_linked: true,
          },
        ],
      },
    });
    Object.defineProperty(window, 'tideseeker', {
      configurable: true,
      value: { api, engine: { getLifecycleState: vi.fn(), restart: vi.fn(), onLifecycleChange: vi.fn(() => () => {}) } },
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0, staleTime: 0 } } });
    render(
      <QueryClientProvider client={client}>
        <TodayDashboardPage selectedSnapshotId={42} onOpenJournal={onOpenJournal} />
      </QueryClientProvider>,
    );

    expect(await screen.findByText('持仓卖出与调仓提醒')).toBeTruthy();
    expect(screen.getByText('建议卖出 1')).toBeTruthy();
    expect(screen.getByText('机场样本')).toBeTruthy();
    expect(screen.getByText('跌停')).toBeTruthy();
    expect(screen.getByText('70%')).toBeTruthy();
    expect(screen.getByText('5 只')).toBeTruthy();
    expect(screen.getByText('26.4%')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '去台账平仓' }));
    expect(onOpenJournal).toHaveBeenCalledOnce();
  });

  it('renders cash-only holding sell advisories from run response without calling getScreeningSnapshot', async () => {
    const api = defaultApi();
    api.runScreening.mockResolvedValue({
      data: {
        ...makeRun('cash_only', 51),
        effective_regime: 'BEAR_RISK_OFF',
        target_exposure: 0,
        target_positions: 0,
        holding_advisories: [
          {
            trade_id: 9,
            ts_code: '600001.SH',
            name: '合成样本甲',
            industry_l1: '先进制造',
            entry_date: '2025-06-20',
            entry_price: 18,
            entry_shares: 100,
            holding_trading_days: 5,
            rebalance_period_days: 5,
            is_rebalance_due: true,
            current_close: 17.5,
            unrealized_return_pct: -0.0278,
            current_rank: null,
            current_score: null,
            sell_rank_buffer: null,
            action: 'SELL',
            reason_code: 'CASH_ONLY',
            reason_text: '当前市场状态策略切换为空仓，建议次日开盘清仓卖出。',
            risk_warnings: [],
            strategy_linked: true,
          },
        ],
      },
    } as never);
    renderDashboard(api);
    await generateScreening();
    expect(await screen.findByText('本次策略配置为空仓')).toBeTruthy();
    expect(await screen.findByText('持仓卖出与调仓提醒')).toBeTruthy();
    expect(screen.getByText(/当前市场状态策略切换为空仓/)).toBeTruthy();
    expect(api.getScreeningSnapshot).not.toHaveBeenCalled();
  });

  it('supports arrow-key fast review in the non-modal attribution dock without trapping Tab', async () => {
    const secondCandidate: components['schemas']['ScreeningSnapshotCandidate'] = {
      ...candidate, ts_code: '600002.SH', rank_no: 2, total_score: 70.1, name: '合成样本乙',
    };
    const api = defaultApi();
    api.getScreeningSnapshot.mockResolvedValue({
      data: { ...snapshot, candidates: [candidate, secondCandidate] },
    });
    Object.defineProperty(window, 'tideseeker', {
      configurable: true,
      value: { api, engine: { getLifecycleState: vi.fn(), restart: vi.fn(), onLifecycleChange: vi.fn(() => () => {}) } },
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0, staleTime: 0 } } });
    render(
      <QueryClientProvider client={client}>
        <TodayDashboardPage selectedSnapshotId={42} />
      </QueryClientProvider>,
    );

    const row1 = await screen.findByRole('row', { name: /合成样本甲/ });
    const row2 = screen.getByRole('row', { name: /合成样本乙/ });
    fireEvent.click(row1);
    const dialog = await screen.findByRole('dialog');
    expect(dialog.textContent).toContain('合成样本甲');
    expect(dialog.getAttribute('aria-modal')).toBe('false');

    // Non-modal dock must not trap Tab inside itself.
    const tabEvent = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true });
    dialog.dispatchEvent(tabEvent);
    expect(tabEvent.defaultPrevented).toBe(false);

    // ArrowDown updates the open dock to the next candidate and returns focus there on Escape.
    fireEvent.keyDown(window, { key: 'ArrowDown' });
    await waitFor(() => expect(dialog.textContent).toContain('合成样本乙'));
    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(document.activeElement).toBe(row2);
  });

  it('starts regime and sentiment observation grids collapsed and expands on toggle', async () => {
    const api = defaultApi();
    api.getLatestRegime.mockResolvedValue({
      data: {
        regime: {
          trade_date: '2025-06-30', raw_regime: 'BULL_LARGE', confirmed_regime: 'BULL_LARGE',
          is_circuit_breaker: false, days_in_regime: 6, cooldown_remaining: 0, confidence_score: null,
          breadth_ma20: 0.62, comp_idx_dev: 0.03, comp_ma20_slope: 0.01,
          style_spread_20d: 0.02, mkt_amt_ratio: 1.2, panic_drop_ratio: 0.01,
        },
        short_term_sentiment: {
          trade_date: '2025-06-30', short_term_state: 'ST_BULL_ACTIVE', is_panic_veto: false,
          is_osc_sentiment_active: true, is_bear_pulse_active: false, limit_up_count: 55,
          limit_down_count: 3, limit_up_ratio: 0.012, limit_down_ratio: 0.001,
          limit_up_down_ratio: 18.3, prev_limit_up_premium: 0.021, prev_limit_up_win_rate: 0.68,
          up_stock_ratio: 0.67, breadth_ma5: 0.61, mkt_amt_ratio: 1.2, panic_drop_ratio: 0.01,
          suggested_max_positions: 3, suggested_single_weight: 0.3, suggested_total_exposure: 0.85,
        },
      } as never,
    });
    renderDashboard(api);
    const regimeToggle = await screen.findByRole('button', { name: '观测指标 (6)' });
    expect(regimeToggle.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByText('个股站上 20 日均线')).toBeNull();
    fireEvent.click(regimeToggle);
    expect(screen.getByText('个股站上 20 日均线')).toBeTruthy();

    const sentimentToggle = screen.getByRole('button', { name: '情绪明细 (5)' });
    expect(sentimentToggle.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByText('全市场红盘率')).toBeNull();
    fireEvent.click(sentimentToggle);
    expect(screen.getByText('全市场红盘率')).toBeTruthy();
  });
});
