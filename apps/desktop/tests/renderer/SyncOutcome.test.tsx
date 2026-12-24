import './dialog-test-dom';
import { QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import type { JobResponse } from '../../src/shared/ipc-contract';
import { queryClient } from '../../src/renderer/lib/query-client';

it('resumes the older matching row and surfaces partial publication after a successful job poll', async () => {
  const target = '193ac947-2e4a-4b93-8351-517493832c58';
  const scope = {
    provider: 'baostock', sync_scope: '2020-01-05:2023-01-05:baostock', status: 'PARTIAL',
    checkpoints: { total: 4987, done: 4, failed: 1, pending: 4982 },
  };
  const items = [
    { ...scope, id: '610f45ca-9d55-40d2-97e1-31d38720bf48', created_at: '2026-12-17T11:00:00Z' },
    { ...scope, id: target, created_at: '2026-12-17T10:00:00Z' },
  ];
  const job: JobResponse = {
    id: 'retry-1', job_type: 'SYNC', status: 'RUNNING', progress_pct: 0, stage: 'SYNC_PLAN',
    params: {}, message: null, result: null, error_message: null, created_at: '2026-12-17T12:00:00Z',
    started_at: '2026-12-17T12:00:00Z', finished_at: null,
  };
  const api = {
    getSystemHealth: async () => ({ data: { status: 'ok' } }),
    getSystemStatus: async () => ({ data: { tushare_configured: false } }),
    getDataCoverage: async () => ({ data: { warnings: [] } }),
    listDataSyncRuns: async () => ({ data: { items, total: items.length, offset: 0, limit: 20 } }),
    startDataSync: vi.fn(async () => ({ data: { job } })),
    getJob: vi.fn(async () => ({ data: { ...job, status: 'SUCCEEDED', progress_pct: 100,
      result: { run_id: target, status: 'PARTIAL', failures: [
        { scope: 'stock', key: '000001.SZ', message: 'SYNC_ADJUSTMENT_DISCONTINUITY' },
        { scope: 'stock', key: '600000.SH', message: 'SYNC_INVALID_PRICE' },
      ] },
    } })),
  };
  // Import the real job store only once its desktop bridge is ready.
  Object.defineProperty(window, 'tideseeker', { configurable: true, value: { api, engine: {
    getLifecycleState: async () => ({ status: 'READY', message: null }),
    onLifecycleChange: () => () => undefined,
  } } });
  const { jobStore } = await import('../../src/renderer/lib/job-store');
  const { TopStatusBar } = await import('../../src/renderer/components/TopStatusBar');
  const { SyncHistory } = await import('../../src/renderer/pages/JournalDataCenter/SyncHistory');
  const open = vi.fn();
  try {
    render(<QueryClientProvider client={queryClient}>
      <TopStatusBar onOpenDataCenter={open} />
      <SyncHistory tushareConfigured={false} />
    </QueryClientProvider>);
    const buttons = await screen.findAllByRole('button', { name: '继续同步' });
    expect(buttons).toHaveLength(2);
    fireEvent.click(buttons[1]!);
    const alert = await screen.findByRole('alert');
    expect(api.startDataSync).toHaveBeenCalledExactlyOnceWith({
      provider: 'baostock', start: '2020-01-05', end: '2023-01-05', run_id: target,
    });
    expect(api.getJob).toHaveBeenCalledWith('retry-1');
    expect(alert.textContent).toMatch(/同步部分完成.*未更新本地行情.*2 项失败.*000001\.SZ.*复权连续性.*核对失败项/);
    await waitFor(() => expect(buttons[1]).toHaveProperty('disabled', false));
    fireEvent.click(screen.getByRole('button', { name: '查看数据中心' }));
    expect(open).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole('button', { name: '关闭同步提示' }));
    expect(screen.queryByRole('alert')).toBeNull();
  } finally {
    cleanup();
    jobStore.dispose();
    queryClient.clear();
    delete (window as Partial<Window>).tideseeker;
  }
});

it('shows a staged retry as unpublished and protects its audit details', async () => {
  const run = {
    provider: 'baostock', sync_scope: '2020-01-05:2023-01-05:baostock',
    status: 'REVIEW_REQUIRED', id: '193ac947-2e4a-4b93-8351-517493832c58',
    created_at: '2026-12-17T10:00:00Z', publication_held: true,
    record_revision: 3,
    checkpoints: { total: 4987, done: 4987, failed: 0, pending: 0 },
  };
  const api = {
    listDataSyncRuns: async () => ({ data: { items: [run], total: 1, offset: 0, limit: 20 } }),
    getDataSyncRun: async () => ({ data: { ...run, checkpoints: [], review_issues: [{
      partition_key: '300892.SZ', error_date: '2020-12-09',
      error_message: 'SYNC_INVALID_UNITS', error_check: 'amount_volume',
    }] } }),
    startDataSync: vi.fn(),
    deleteDataSyncRun: vi.fn(async () => ({ data: { id: run.id, deleted: true, cleanup_pending: false } })),
  };
  Object.defineProperty(window, 'tideseeker', { configurable: true, value: { api, engine: {
    getLifecycleState: async () => ({ status: 'READY', message: null }),
    onLifecycleChange: () => () => undefined,
  } } });
  const { jobStore } = await import('../../src/renderer/lib/job-store');
  const { syncIssueMessage, unpublishedSync } = await import('../../src/renderer/lib/sync-diagnostics');
  const { SyncHistory } = await import('../../src/renderer/pages/JournalDataCenter/SyncHistory');
  try {
    render(<QueryClientProvider client={queryClient}>
      <SyncHistory tushareConfigured={false} />
    </QueryClientProvider>);
    expect(await screen.findByText('待核验 · 未发布')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '继续同步' })).toBeNull();
    expect(screen.queryByRole('button', { name: /删除同步记录/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { expanded: false, name: /2026/ }));
    expect(await screen.findByText(/300892\.SZ.*2020-12-09.*成交量或成交金额单位异常/)).toBeTruthy();
    expect(screen.getByText('发布已暂停，当前行情不受影响')).toBeTruthy();
    expect(api.startDataSync).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '放弃并删除记录' }));
    expect(await screen.findByText('放弃未发布的待核验记录并删除？')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '放弃并删除' }));
    await waitFor(() => expect(api.deleteDataSyncRun).toHaveBeenCalledExactlyOnceWith(run.id, {
      expected_revision: 3, discard_review: true,
    }));
    expect(unpublishedSync({ status: 'REVIEW_REQUIRED' })).toBe(true);
    expect(syncIssueMessage({ status: 'REVIEW_REQUIRED' })).toContain('当前行情未更新');
  } finally {
    cleanup();
    jobStore.dispose();
    queryClient.clear();
    delete (window as Partial<Window>).tideseeker;
  }
});
