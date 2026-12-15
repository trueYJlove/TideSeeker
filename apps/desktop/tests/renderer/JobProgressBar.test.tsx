import { afterEach, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import type { JobResponse } from '../../src/shared/ipc-contract';
import { JobProgressBar } from '../../src/renderer/components/JobProgressBar';
import { jobStore } from '../../src/renderer/lib/job-store';

const sync: JobResponse = {
  id: 'sync-1', job_type: 'SYNC', status: 'RUNNING', progress_pct: 25,
  stage: 'sync', message: 'running', params: {}, result: null, error_message: null,
  created_at: '2025-01-01T00:00:00Z', started_at: '2025-01-01T00:00:01Z', finished_at: null,
};

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  vi.restoreAllMocks();
  delete (window as Partial<Window>).tideseeker;
});

it('retains cancel-button identity and focus across out-of-order polls and a sibling completing', () => {
  const backtest = { ...sync, job_type: 'BACKTEST' as const, id: 'backtest-1' };
  const other = { ...backtest, id: 'backtest-2' };
  const cancelJob = vi.fn(() => new Promise(() => {}));
  Object.defineProperty(window, 'tideseeker', { configurable: true, value: { api: { cancelJob } } });
  for (const job of [sync, backtest, other]) jobStore.trackJob(job);
  render(<JobProgressBar />);
  const first = screen.getByRole('button', { name: '取消行情同步 sync-1' });
  const second = screen.getByRole('button', { name: '取消回测任务 backtest-1' });
  const third = screen.getByRole('button', { name: '取消回测任务 backtest-2' });
  first.focus();
  fireEvent.mouseDown(first);
  act(() => jobStore.trackJob({ ...sync, progress_pct: 40 }));
  expect(screen.getAllByRole('button')).toEqual([first, second, third]);
  expect(document.activeElement).toBe(first);
  fireEvent.mouseUp(first);
  fireEvent.click(first);
  expect(cancelJob).toHaveBeenCalledWith(sync.id);
  expect(first).toHaveProperty('disabled', true);
  third.focus();
  act(() => {
    jobStore.trackJob({ ...backtest, status: 'SUCCEEDED' });
    jobStore.trackJob({ ...sync, progress_pct: 60 });
  });
  expect(second.isConnected).toBe(false);
  expect(document.activeElement).toBe(third);
  fireEvent.click(third);
  expect(cancelJob.mock.calls).toEqual([[sync.id], [other.id]]);
});
