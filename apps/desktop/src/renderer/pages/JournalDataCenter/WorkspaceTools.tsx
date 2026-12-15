import { useState } from 'react';
import { Archive, Download, Layers, Upload } from 'lucide-react';
import type { ApiError, WorkspaceBackupPreview } from '../../../shared/ipc-contract';
import { useConfirmation } from '../../components/ConfirmationDialog';
import { ErrorBanner } from '../../components/ErrorBanner';
import { FormDialog } from '../../components/FormDialog';
import { requireApiData } from '../../lib/api-client';
import { jobStore, useJobStore } from '../../lib/job-store';
import { MarketVersionsDialog } from './MarketVersionsDialog';
import { formatBytes, marketRange, modifiedTime, workspaceBlocker, workspaceError } from './workspace';

export function WorkspaceTools({ ready }: { ready: boolean }) {
  const [open, setOpen] = useState<'versions' | 'backup' | null>(null);
  const close = () => setOpen(null);
  return (
    <div className="ml-auto flex flex-wrap gap-2">
      <button type="button" className="button-secondary button-sm" aria-haspopup="dialog"
        disabled={!ready} onClick={() => setOpen('versions')}>
        <Layers size={15} aria-hidden="true" />行情快照
      </button>
      <button type="button" className="button-secondary button-sm" aria-haspopup="dialog"
        disabled={!ready} onClick={() => setOpen('backup')}>
        <Archive size={15} aria-hidden="true" />备份与恢复
      </button>
      {open === 'versions' && <MarketVersionsDialog onClose={close} />}
      {open === 'backup' && <BackupDialog onClose={close} />}
    </div>
  );
}

function BackupSummary({ backup }: { backup: WorkspaceBackupPreview }) {
  return (
    <div className="text-xs leading-5 text-secondary [overflow-wrap:anywhere]">
      <p className="font-semibold text-ink">{backup.file_name}</p>
      <p>{modifiedTime(backup.created_at)} · {backup.file_count} 个文件 · {formatBytes(backup.size_bytes)}</p>
      <p>行情：{marketRange(backup)}</p>
      <p>策略 {backup.strategies} 个 · 回测 {backup.backtests} 次 · 人工交易 {backup.journal_trades} 笔</p>
      <p className="text-muted">备份格式 v{backup.format_version} · 数据库 v{backup.database_version}</p>
    </div>
  );
}

type BackupResult = { kind: 'export' | 'preview'; backup: WorkspaceBackupPreview } | { kind: 'restored'; folder: string };
const progress = { export: '正在导出工作区…', preview: '正在校验备份…', restore: '正在恢复到新工作区…' };

function BackupDialog({ onClose }: { onClose: () => void }) {
  const blocked = workspaceBlocker(useJobStore());
  const { confirmation, requestConfirmation } = useConfirmation();
  const [action, setAction] = useState<keyof typeof progress | null>(null);
  const [result, setResult] = useState<BackupResult | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const busy = action !== null;
  const disabled = busy || !!blocked;

  async function choose(kind: 'preview' | 'export') {
    if (disabled) return;
    setAction(kind);
    setResult(null);
    setError(null);
    try {
      const api = window.tideseeker.api;
      const backup = await requireApiData(kind === 'export' ? api.exportWorkspaceBackup() : api.previewWorkspaceBackup());
      if (!backup) return; // Native file chooser cancelled; never leave a previous selection armed.
      if (kind === 'preview' && !/^[a-f0-9]{64}$/.test(backup.preview_token)) throw new Error('Invalid preview token');
      setResult({ kind, backup });
    } catch (caught) {
      setError(workspaceError(caught, kind === 'export' ? '无法导出工作区，请检查保存位置。' : '无法校验备份，请重新选择文件。'));
    } finally {
      setAction(null);
    }
  }

  function confirmRestore(backup: WorkspaceBackupPreview) {
    if (disabled || !backup.preview_token) return;
    requestConfirmation({
      title: '恢复到新工作区？',
      subject: <BackupSummary backup={backup} />,
      description: '请选择安装目录和当前工作区之外的位置。系统会新建独立文件夹，不会覆盖或切换当前工作区。',
      confirmLabel: '选择位置并恢复',
      onConfirm: async () => {
        if (workspaceBlocker(jobStore.getSnapshot())) return;
        setError(null);
        setAction('restore');
        try {
          const restored = await requireApiData(window.tideseeker.api.restoreWorkspaceBackup(backup.preview_token));
          if (!restored) return; // Cancelling the destination chooser keeps the validated preview available.
          if (!restored.folder_name) throw new Error('Missing restore folder');
          setResult({ kind: 'restored', folder: restored.folder_name });
        } catch (caught) {
          setResult(null);
          setError(workspaceError(caught, '恢复失败，请重新选择并校验备份。'));
        } finally {
          setAction(null);
        }
      },
    });
  }

  return (
    <>
      <FormDialog titleId="backup-title" onDismiss={onClose} busy={busy} wide>
        <div className="flex items-center justify-between gap-3">
          <h2 id="backup-title" className="text-lg font-semibold">备份与恢复</h2>
          <button className="button-secondary button-sm" type="button" disabled={busy} onClick={onClose}>关闭</button>
        </div>
        <section className="my-5 flex items-start justify-between gap-4 border-b border-line pb-5">
          <div className="space-y-1 text-xs leading-5 text-secondary">
            <h3 className="text-sm font-semibold text-ink">备份当前工作区</h3>
            <p>包含当前行情、策略、选股记录、回测和人工交易。</p>
            <p className="text-muted">不含历史行情快照、同步记录与检查点、配置与令牌、插件和日志。</p>
            <p>备份未加密，请保存在安全的位置，建议另存到其他磁盘。</p>
          </div>
          <button type="button" className="button-primary shrink-0" disabled={disabled} onClick={() => void choose('export')}>
            <Download size={15} aria-hidden="true" />导出备份
          </button>
        </section>
        <section className="flex items-start justify-between gap-4">
          <div className="space-y-1 text-xs leading-5 text-secondary">
            <h3 className="text-sm font-semibold text-ink">从备份恢复</h3>
            <p>选择可信的 .tidebackup 文件，先校验并预览。恢复时只新建工作区，不会覆盖或切换当前工作区。</p>
          </div>
          <button type="button" className="button-secondary shrink-0" disabled={disabled} onClick={() => void choose('preview')}>
            <Upload size={15} aria-hidden="true" />选择备份
          </button>
        </section>
        {blocked && <p className="notice-strip mt-4 text-xs" role="status">{blocked}</p>}
        {action && <p role="status" className="mt-4 text-sm text-muted">{progress[action]}</p>}
        {error && <div className="mt-4"><ErrorBanner error={error} /></div>}
        {result && <div className="mt-4 rounded-xl border border-line bg-surface p-4">
          <div role="status" className="space-y-2 text-sm">
            {result.kind === 'restored' ? (
              <>
                <p className="[overflow-wrap:anywhere]">已恢复到新文件夹 <strong>{result.folder}</strong>。当前工作区未切换。</p>
                <p className="text-xs text-secondary [overflow-wrap:anywhere]">
                  如需启用，请退出应用，启动前将 <code>QUANT_WORKSPACE_DIR</code> 设为新文件夹的完整路径。
                  安装版和便携版还需设置 <code>TIDESEEKER_BETA_USE_WORKSPACE=1</code>。
                </p>
              </>
            ) : (
              <>
                <p className="font-semibold text-tide-ink">{result.kind === 'export' ? '备份已导出' : '校验通过 · 恢复预览'}</p>
                <BackupSummary backup={result.backup} />
              </>
            )}
          </div>
          {result.kind === 'preview' && <div className="mt-3 flex justify-end">
            <button type="button" className="button-primary" disabled={disabled}
              onClick={() => confirmRestore(result.backup)}>恢复到新工作区</button>
          </div>}
        </div>}
      </FormDialog>
      {confirmation}
    </>
  );
}
