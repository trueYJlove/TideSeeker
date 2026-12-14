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
});
