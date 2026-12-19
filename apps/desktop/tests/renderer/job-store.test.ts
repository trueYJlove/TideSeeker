import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ApiMethods, DesktopBridge, JobResponse } from '../../src/shared/ipc-contract';
import { GlobalJobStore } from '../../src/renderer/lib/job-store';
import { queryClient } from '../../src/renderer/lib/query-client';

const runningJob: JobResponse = {
  id: 'job-runtime-1', job_type: 'BACKTEST', status: 'RUNNING', progress_pct: 25,
  stage: 'backtest', message: 'running', params: {}, result: null, error_message: null,
  created_at: '2025-01-01T00:00:00Z', started_at: '2025-01-01T00:00:01Z', finished_at: null,
};

function setDesktopBridge(api: Partial<ApiMethods>) {
  const engine = {
    getLifecycleState: vi.fn(async () => ({ status: 'READY' as const, message: null })),
    restart: vi.fn(async () => ({ status: 'READY' as const, message: null })),
    onLifecycleChange: vi.fn(() => () => undefined),
  };
  Object.defineProperty(window, 'tideseeker', {
    configurable: true,
    value: { api, engine } as unknown as DesktopBridge,
  });
  return engine;
}

afterEach(() => {
  queryClient.clear();
  delete (window as Partial<Window>).tideseeker;
  vi.restoreAllMocks();
});

describe('GlobalJobStore transient request handling', () => {
  it('explains a backtest without any local quotes instead of suggesting a flat result', () => {
    const store = new GlobalJobStore();
    try {
      store.trackJob({ ...runningJob, status: 'FAILED',
        error_message: 'No daily bars in the requested backtest period. Sync data or adjust the dates.' });
      expect(store.getSnapshot().notice?.message).toBe('指定回测区间内没有本地日线行情，请先同步数据或调整日期。');
    } finally {
      store.dispose();
    }
  });

  it('never resurrects a cancelled sync when an older poll arrives afterwards', async () => {
    const sync: JobResponse = { ...runningJob, id: 'cancel-wins', job_type: 'SYNC' };
    let resolvePoll!: (data: { data: JobResponse }) => void;
    const getJob = vi.fn(() => new Promise<{ data: JobResponse }>((resolve) => { resolvePoll = resolve; }));
    setDesktopBridge({ getJob, cancelJob: async () => ({ data: { ...sync, status: 'CANCELLED' } }) });
    const store = new GlobalJobStore();
    try {
      await new Promise((resolve) => setImmediate(resolve));
      store.trackJob(sync);
      await store.cancelJob(sync.id);
      resolvePoll({ data: sync });
      await new Promise((resolve) => setImmediate(resolve));
      expect(store.getSnapshot().jobs[0]?.status).toBe('CANCELLED');
      expect(store.getSnapshot().syncBlocked).toBe(false);
    } finally {
      store.dispose();
      sessionStorage.clear();
    }
  });

  it('keeps a completed job terminal even if the pending cancel fails', async () => {
    let rejectCancel!: (error: Error) => void;
    const cancelJob = vi.fn(() => new Promise<never>((_, reject) => { rejectCancel = reject; }));
    setDesktopBridge({ getJob: async () => ({ data: { ...runningJob, status: 'SUCCEEDED' } }), cancelJob });
    const store = new GlobalJobStore();
    try {
      await new Promise((resolve) => setImmediate(resolve));
      store.trackJob(runningJob);
      const pending = store.cancelJob(runningJob.id);
      await vi.waitFor(() => expect(store.getSnapshot().jobs[0]?.status).toBe('SUCCEEDED'));
      rejectCancel(new Error('late error'));
      await pending;
      expect(store.getSnapshot().jobs[0]?.status).toBe('SUCCEEDED');
    } finally {
      store.dispose();
      sessionStorage.clear();
    }
  });

  it('reconciles rejected publication cancellation without claiming it is cancelling', async () => {
    const sync: JobResponse = { ...runningJob, id: 'publishing', job_type: 'SYNC' };
    const getJob = vi.fn().mockResolvedValueOnce({ data: sync }).mockResolvedValueOnce({ data: sync })
      .mockResolvedValue({ data: { ...sync, status: 'SUCCEEDED' } });
    setDesktopBridge({
      getJob, cancelJob: async () => ({ error: {
        code: 'CONFLICT', details: { reason: 'SYNC_PUBLISHING' }, message: 'too late',
      } }),
    });
    const store = new GlobalJobStore();
    try {
      await new Promise((resolve) => setImmediate(resolve));
      store.trackJob(sync);
      await new Promise((resolve) => setImmediate(resolve));
      await store.cancelJob(sync.id);
      await new Promise((resolve) => setImmediate(resolve));
      expect(store.getSnapshot().jobs[0]).toMatchObject({ status: 'RUNNING', cancelling: false });
      expect(store.getSnapshot().syncBlocked).toBe(true);
      expect(store.getSnapshot().notice?.message).toContain('发布');
      await vi.waitFor(() => expect(store.getSnapshot().syncBlocked).toBe(false), { timeout: 2200 });
    } finally {
      store.dispose();
      sessionStorage.clear();
    }
  });

  it('treats partial results as unpublished, without exposing arbitrary provider text', () => {
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries').mockResolvedValue();
    const store = new GlobalJobStore();
    try {
      const sync: JobResponse = { ...runningJob, job_type: 'SYNC', status: 'SUCCEEDED', result: {
        status: 'PARTIAL', failures: [{ key: 'private-key', message: 'raw provider detail' }],
      } };
      store.trackJob(sync);
      const issue = store.getSnapshot().syncIssue;
      expect(issue).toContain('本次未更新本地行情');
      expect(issue).not.toMatch(/private-key|raw provider detail/);
      expect(store.getSnapshot().syncBlocked).toBe(false);
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ['data-sync-runs'] });
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ['data-sync-run'] });
      expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ['stock-bars'] });
      store.trackJob({ ...sync, result: { status: 'DONE' } });
      store.trackJob({ ...runningJob, id: 'unrelated', status: 'SUCCEEDED' });
      expect(store.getSnapshot().syncIssue).toBe(issue);
      store.trackJob({ ...sync, id: 'retry', result: { status: 'DONE' } });
      expect(store.getSnapshot().syncIssue).toBeNull();
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ['stock-bars'] });
    } finally {
      store.dispose();
    }
  });

  it('advises retrying transient failures and handles a missing failure list', () => {
    const store = new GlobalJobStore();
    try {
      const sync: JobResponse = { ...runningJob, job_type: 'SYNC', status: 'SUCCEEDED' };
      store.trackJob({ ...sync, result: { status: 'PARTIAL', failures: [{ message: 'SYNC_DISCONNECTED' }] } });
      expect(store.getSnapshot().syncIssue).toMatch(/数据源连接中断.*稍后.*继续同步/);
      store.trackJob({ ...sync, id: 'retry', result: { status: 'FAILED' } });
      expect(store.getSnapshot().syncIssue).toMatch(/同步失败.*展开同步运行历史/);
    } finally {
      store.dispose();
    }
  });

  it('invalidates the open checkpoint and dependent quotes even for an already finished sync', async () => {
    setDesktopBridge({});
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries').mockResolvedValue();
    const store = new GlobalJobStore();
    try {
      store.trackJob({ ...runningJob, job_type: 'SYNC', status: 'SUCCEEDED' });
      for (const key of ['data-sync-run', 'data-sync-runs', 'stock-bars', 'screening-snapshot']) {
        expect(invalidate).toHaveBeenCalledWith({ queryKey: [key] });
      }
    } finally {
      store.dispose();
    }
  });

  it('keeps a timed-out cancellation in CANCELLING and reconciles it by polling', async () => {
    const getJob = vi.fn()
      .mockResolvedValueOnce({ error: { code: 'ENGINE_TIMEOUT' as const, message: 'timeout', details: null } })
      .mockResolvedValue({ data: runningJob });
    const cancelJob = vi.fn(async () => ({ error: { code: 'ENGINE_TIMEOUT' as const, message: 'timeout', details: null } }));
    setDesktopBridge({ getJob, cancelJob });
    const store = new GlobalJobStore();
    await new Promise((resolve) => setImmediate(resolve));
    store.trackJob(runningJob);
    await vi.waitFor(() => expect(getJob).toHaveBeenCalledOnce());

    await store.cancelJob(runningJob.id);
    await vi.waitFor(() => expect(getJob).toHaveBeenCalledTimes(2));
    expect(store.getSnapshot().jobs[0]).toMatchObject({ status: 'CANCELLING', cancelling: true });
    expect(store.getSnapshot().notice?.code).toBe('ENGINE_TIMEOUT');
    store.dispose();
  });

  it('invalidates backtest history when a tracked backtest succeeds', async () => {
    const succeeded: JobResponse = { ...runningJob, status: 'SUCCEEDED', result: { run_id: 'run-1' } };
    const getJob = vi.fn(async () => ({ data: succeeded }));
    setDesktopBridge({ getJob });
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries').mockResolvedValue();
    const store = new GlobalJobStore();
    await new Promise((resolve) => setImmediate(resolve));
    store.trackJob(runningJob);

    await vi.waitFor(() => expect(getJob).toHaveBeenCalled());
    await vi.waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ['backtests'] }));
    await vi.waitFor(() => expect(store.getSnapshot().jobs[0]?.status).toBe('SUCCEEDED'));
    store.dispose();
  });

  it.each(['SUCCEEDED', 'FAILED', 'CANCELLED'] as const)(
    'invalidates sync history when a sync reaches %s',
    async (status) => {
      const syncRunning: JobResponse = { ...runningJob, job_type: 'SYNC', status: 'RUNNING' };
      const finished: JobResponse = { ...syncRunning, status };
      setDesktopBridge({ getJob: vi.fn(async () => ({ data: finished })) });
      const invalidate = vi.spyOn(queryClient, 'invalidateQueries').mockResolvedValue();
      const store = new GlobalJobStore();
      await new Promise((resolve) => setImmediate(resolve));
      store.trackJob(syncRunning);

      await vi.waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ['data-sync-runs'] }));
      if (status === 'SUCCEEDED') {
        expect(invalidate).toHaveBeenCalledWith({ queryKey: ['stock-directory'] });
        expect(invalidate).toHaveBeenCalledWith({ queryKey: ['stock-bars'] });
        expect(invalidate).toHaveBeenCalledWith({ queryKey: ['stock-attribution'] });
      } else {
        expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ['stock-bars'] });
        expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ['stock-attribution'] });
      }
      store.dispose();
    },
  );

  it('does not schedule conflict timers after dispose and coalesces concurrent pollOnce calls', async () => {
    const syncRunning: JobResponse = { ...runningJob, id: 'sync-dispose', job_type: 'SYNC', status: 'RUNNING' };
    const statusTemplate = {
      workspace_dir: '<workspace>',
      schema_version: 7,
      tushare_configured: false,
      market_date_bounds: null,
      latest_regime_date: null,
      latest_regime: null,
      active_jobs_count: 1,
    };
    let resolveStatus!: (value: { data: typeof statusTemplate }) => void;
    const getSystemStatus = vi.fn(() => new Promise<{ data: typeof statusTemplate }>((resolve) => {
      resolveStatus = resolve;
    }));
    const getJob = vi.fn(async () => ({ data: syncRunning }));
    setDesktopBridge({ getSystemStatus, getJob });
    const store = new GlobalJobStore();
    await new Promise((resolve) => setImmediate(resolve));

    const timerSpy = vi.spyOn(globalThis, 'setTimeout');
    store.reportSyncConflict();
    store.dispose();
    const callsBeforeResolve = timerSpy.mock.calls.length;
    resolveStatus({ data: statusTemplate });
    await new Promise((resolve) => setImmediate(resolve));
    expect(timerSpy.mock.calls.length).toBe(callsBeforeResolve);
    timerSpy.mockRestore();

    let releaseJob!: (value: { data: JobResponse }) => void;
    const controlledGetJob = vi.fn(() => new Promise<{ data: JobResponse }>((resolve) => {
      releaseJob = resolve;
    }));
    setDesktopBridge({
      getJob: controlledGetJob,
      getSystemStatus: vi.fn(async () => ({ data: { ...statusTemplate, active_jobs_count: 0 } })),
    });
    const store2 = new GlobalJobStore();
    await new Promise((resolve) => setImmediate(resolve));
    store2.trackJob(syncRunning);
    window.dispatchEvent(new Event('blur'));
    window.dispatchEvent(new Event('focus'));
    await new Promise((resolve) => setImmediate(resolve));
    expect(controlledGetJob).toHaveBeenCalledTimes(1);
    releaseJob({ data: { ...syncRunning, status: 'SUCCEEDED', progress_pct: 100 } });
    await new Promise((resolve) => setImmediate(resolve));
    store2.dispose();
  });
});
