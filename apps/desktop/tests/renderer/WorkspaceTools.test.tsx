import './dialog-test-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ApiMethods, MarketVersion, MarketVersions, WorkspaceBackupPreview } from '../../src/shared/ipc-contract';
import { WorkspaceTools } from '../../src/renderer/pages/JournalDataCenter/WorkspaceTools';

const jobs = vi.hoisted(() => ({
  engine: { status: 'READY' }, syncBlocked: false, jobs: [] as { status: string }[],
}));
vi.mock('../../src/renderer/lib/job-store', async (original) => ({
  ...await original<typeof import('../../src/renderer/lib/job-store')>(),
  jobStore: { getSnapshot: () => jobs },
  useJobStore: () => jobs,
}));

const backup: WorkspaceBackupPreview = {
  file_name: '测试备份.tidebackup', preview_token: 'a'.repeat(64), created_at: '2026-12-10T02:00:00Z',
  format_version: 1, database_version: 7, start_date: '2025-01-01', end_date: '2026-12-10',
  file_count: 29, size_bytes: 8388608, strategies: 4, backtests: 3, journal_trades: 15,
};
const snapshots = (statuses: MarketVersion['protection'][]): MarketVersions => ({
  versions: statuses.map((protection, index) => ({
    protection, id: index.toString(16).padStart(32, '0'), source: 'baostock', modified_at: '2026-12-10T02:00:00Z',
    start_date: null, end_date: null, size_bytes: 4194304,
  })),
  preview_token: statuses.includes(null) ? 'b'.repeat(64) : null,
  reclaimable_bytes: statuses.includes(null) ? 5242880 : 0,
});
const inventory = snapshots(['current', 'rollback', 'rollback', 'referenced', 'recent', 'unknown', null, null]);
const conflict = { error: { code: 'CONFLICT', message: '预览已过期，请重新检查。', details: null } } as const;

function setup() {
  const api = {
    listMarketVersions: vi.fn<ApiMethods['listMarketVersions']>().mockResolvedValue({ data: inventory }),
    cleanupMarketVersions: vi.fn<ApiMethods['cleanupMarketVersions']>(),
    exportWorkspaceBackup: vi.fn<ApiMethods['exportWorkspaceBackup']>().mockResolvedValue({ data: backup }),
    previewWorkspaceBackup: vi.fn<ApiMethods['previewWorkspaceBackup']>().mockResolvedValue({ data: backup }),
    restoreWorkspaceBackup: vi.fn<ApiMethods['restoreWorkspaceBackup']>(),
  };
  Object.defineProperty(window, 'tideseeker', { configurable: true, value: { api } });
  const client = new QueryClient();
  const view = render(<QueryClientProvider client={client}><WorkspaceTools ready /></QueryClientProvider>);
  return { api, client, view };
}

const button = (name: string) => screen.getByRole<HTMLButtonElement>('button', { name });
const click = (name: string) => fireEvent.click(button(name));

beforeEach(() => { jobs.engine.status = 'READY'; jobs.syncBlocked = false; jobs.jobs = []; });
afterEach(cleanup);

describe('备份与恢复', () => {
  it('shows a summary on export but requires a separately validated preview to restore', async () => {
    const { api } = setup();
    click('备份与恢复');
    click('导出备份');
    expect(button('选择备份').disabled).toBe(true);
    await screen.findByText('备份已导出');
    expect(screen.getByText(/29 个文件 · 8 MiB/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: '恢复到新工作区' })).toBeNull();
    expect(api.previewWorkspaceBackup).not.toHaveBeenCalled();
    click('选择备份');
    await screen.findByText('校验通过 · 恢复预览');
    expect(screen.getByText(/策略 4 个 · 回测 3 次 · 人工交易 15 笔/)).toBeTruthy();
    click('恢复到新工作区');
    const dialog = screen.getByRole('alertdialog');
    expect(within(dialog).getByText(backup.file_name)).toBeTruthy();
    expect(within(dialog).getByText(/不会覆盖或切换当前工作区/)).toBeTruthy();
    click('取消');
    expect(api.restoreWorkspaceBackup).not.toHaveBeenCalled();
    api.restoreWorkspaceBackup.mockResolvedValueOnce({ data: null }).mockResolvedValueOnce({ data: { folder_name: '新工作区-1' } });
    click('恢复到新工作区');
    click('选择位置并恢复');
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.queryByText(/已恢复到新文件夹/)).toBeNull();
    click('恢复到新工作区');
    click('选择位置并恢复');
    await screen.findByText('新工作区-1');
    expect(api.restoreWorkspaceBackup).toHaveBeenLastCalledWith(backup.preview_token);
    expect(screen.queryByRole('button', { name: '恢复到新工作区' })).toBeNull();
    expect(screen.getByText(/当前工作区未切换/)).toBeTruthy();
    expect(screen.getByText('QUANT_WORKSPACE_DIR')).toBeTruthy();
    expect(screen.getByText('TIDESEEKER_BETA_USE_WORKSPACE=1')).toBeTruthy();
  });

  it('disarms the previous preview on cancellation or invalid input', async () => {
    const { api } = setup();
    click('备份与恢复');
    click('选择备份');
    await screen.findByText('恢复到新工作区');
    api.previewWorkspaceBackup.mockResolvedValueOnce({ data: null }).mockResolvedValueOnce(conflict)
      .mockResolvedValueOnce({ data: { ...backup, preview_token: 'invalid' } });
    click('选择备份');
    await waitFor(() => expect(button('选择备份').disabled).toBe(false));
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.queryByText(backup.file_name)).toBeNull();
    click('选择备份');
    await screen.findByText(conflict.error.message);
    click('选择备份');
    await screen.findByText(/无法校验备份/);
    expect(screen.queryByRole('button', { name: '恢复到新工作区' })).toBeNull();
    expect(api.restoreWorkspaceBackup).not.toHaveBeenCalled();
  });

  it('clears the preview if the selected file changed and never announces a successful restore', async () => {
    const { api } = setup();
    api.restoreWorkspaceBackup.mockResolvedValue(conflict);
    click('备份与恢复');
    click('选择备份');
    await screen.findByText('恢复到新工作区');
    click('恢复到新工作区');
    click('选择位置并恢复');
    await screen.findByText(conflict.error.message);
    expect(screen.queryByText(/已恢复到新文件夹/)).toBeNull();
    expect(screen.queryByRole('button', { name: '恢复到新工作区' })).toBeNull();
  });
});

describe('行情快照', () => {
  it('separates active and protected versions; confirms only eligible IDs and reports the engine estimate', async () => {
    const { api } = setup();
    const eligible = inventory.versions.filter((item) => item.protection === null).map((item) => item.id);
    api.cleanupMarketVersions.mockResolvedValue({ data: { removed: eligible, reclaimed_bytes: 5242880 } });
    click('行情快照');
    await screen.findByText('当前生效');
    expect(screen.getAllByText('保护 · 最近两版')).toHaveLength(2);
    expect(screen.getByText('保护 · 已被引用')).toBeTruthy();
    expect(screen.getByText('保护 · 未满 7 天')).toBeTruthy();
    expect(screen.getByText('保护 · 状态不明')).toBeTruthy();
    expect(screen.getAllByText('可清理')).toHaveLength(2);
    click('清理历史快照');
    const dialog = screen.getByRole('alertdialog');
    expect(within(dialog).getByText('2 个快照，预计释放 5 MiB')).toBeTruthy();
    expect(within(dialog).getAllByRole('listitem')).toHaveLength(2);
    for (const id of eligible) expect(within(dialog).getByText(id)).toBeTruthy();
    expect(document.activeElement).toBe(button('取消'));
    click('取消');
    expect(api.cleanupMarketVersions).not.toHaveBeenCalled();
    api.listMarketVersions.mockResolvedValue({ data: snapshots(['current', 'rollback', 'rollback']) });
    click('清理历史快照');
    click('永久清理');
    await screen.findByText('暂无可清理的快照');
    expect(button('清理历史快照').disabled).toBe(true);
    expect(screen.getByText('已清理 2 个快照，估计释放 5 MiB。')).toBeTruthy();
    expect(api.cleanupMarketVersions).toHaveBeenCalledExactlyOnceWith(inventory.preview_token);
    expect(api.listMarketVersions).toHaveBeenCalledTimes(2);
  });

  it('refreshes stale previews on conflict and rejects mismatched acknowledgements', async () => {
    const { api } = setup();
    api.cleanupMarketVersions.mockResolvedValueOnce(conflict)
      .mockResolvedValueOnce({ data: { removed: ['not-previewed'], reclaimed_bytes: 1024 } });
    click('行情快照');
    await screen.findByText('当前生效');
    click('清理历史快照');
    click('永久清理');
    await screen.findByText(conflict.error.message);
    await screen.findByText('当前生效');
    expect(api.listMarketVersions).toHaveBeenCalledTimes(2);
    click('清理历史快照');
    click('永久清理');
    await screen.findByText(/无法确认清理结果/);
    expect(screen.queryByText(/已清理 2 个快照/)).toBeNull();
  });

  it('does not retarget a confirmation if the inventory changes behind it', async () => {
    const { api, client } = setup();
    click('行情快照');
    await screen.findByText('当前生效');
    click('清理历史快照');
    act(() => { client.setQueryData(['market-versions'], { ...inventory, preview_token: 'c'.repeat(64) }); });
    click('永久清理');
    await screen.findByText(/快照或任务状态已有变化/);
    expect(api.cleanupMarketVersions).not.toHaveBeenCalled();
  });

  it.each([snapshots(['unknown', null]), { ...inventory, preview_token: null }, { ...inventory, reclaimable_bytes: -1 }])(
    'disables uncertain plans even if the response includes otherwise eligible entries', async (data) => {
      const { api } = setup();
      api.listMarketVersions.mockResolvedValue({ data });
      click('行情快照');
      await screen.findByText('清理范围无法核实，请刷新重试。');
      expect(button('清理历史快照').disabled).toBe(true);
      expect(screen.queryByText('可清理')).toBeNull();
    },
  );

  it('distinguishes a failed read from an empty workspace and restores focus', async () => {
    const { api } = setup();
    api.listMarketVersions.mockRejectedValueOnce(new Error()).mockResolvedValueOnce({ data: snapshots([]) });
    const trigger = button('行情快照');
    trigger.focus();
    fireEvent.click(trigger);
    await screen.findByText(/无法读取行情快照/);
    click('刷新行情快照');
    await screen.findByText(/暂无行情快照/);
    expect(screen.queryByRole('button', { name: '清理历史快照' })).toBeNull();
    click('关闭');
    expect(document.activeElement).toBe(trigger);
  });

  it('keeps writes disabled during outstanding jobs and checks again on confirmation', async () => {
    const { api } = setup();
    jobs.syncBlocked = true;
    click('备份与恢复');
    expect(button('导出备份').disabled).toBe(true);
    expect(button('选择备份').disabled).toBe(true);
    click('关闭');
    jobs.syncBlocked = false;
    click('行情快照');
    await screen.findByText('当前生效');
    click('清理历史快照');
    jobs.jobs = [{ status: 'RUNNING' }];
    click('永久清理');
    await screen.findByText(/请等待同步和回测任务结束/);
    expect(api.cleanupMarketVersions).not.toHaveBeenCalled();
  });
});
