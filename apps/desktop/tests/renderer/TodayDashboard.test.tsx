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
});
