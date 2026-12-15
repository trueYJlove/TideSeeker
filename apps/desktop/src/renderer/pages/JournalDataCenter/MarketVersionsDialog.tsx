import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { RefreshCw, Trash2 } from 'lucide-react';
import type { ApiError, MarketVersion, MarketVersions } from '../../../shared/ipc-contract';
import { useConfirmation } from '../../components/ConfirmationDialog';
import { ErrorBanner } from '../../components/ErrorBanner';
import { FormDialog } from '../../components/FormDialog';
import { requireApiData } from '../../lib/api-client';
import { jobStore, useJobStore } from '../../lib/job-store';
import { formatBytes, marketRange, modifiedTime, workspaceBlocker, workspaceError } from './workspace';

const versionsKey = ['market-versions'] as const;
const protectionLabels: Record<NonNullable<MarketVersion['protection']>, string> = {
  current: '当前生效',
  rollback: '保护 · 最近两版',
  recent: '保护 · 未满 7 天',
  referenced: '保护 · 已被引用',
  unknown: '保护 · 状态不明',
};

function validBytes(bytes: number) {
  return Number.isSafeInteger(bytes) && bytes >= 0;
}

// Eligibility comes from the engine, not a renderer-side age or size heuristic.
// Never infer that a missing protection field means eligible.
function cleanupPlan(data: MarketVersions) {
  const { versions, preview_token: token, reclaimable_bytes: bytes } = data;
  if (!token || !/^[a-f0-9]{64}$/.test(token) || !validBytes(bytes)
    || versions.filter((item) => item.protection === 'current').length !== 1
    || new Set(versions.map((item) => item.id)).size !== versions.length
    || !versions.every((item) => /^[a-f0-9]{32}$/.test(item.id) && validBytes(item.size_bytes)
      && (item.protection === null || Object.hasOwn(protectionLabels, item.protection)))) return null;
  const targets = versions.filter((item) => item.protection === null);
  return targets.length ? { token, targets, summary: `${targets.length} 个快照，预计释放 ${formatBytes(bytes)}` } : null;
}

function VersionsTable({ versions, canPreview }: { versions: MarketVersion[]; canPreview: boolean }) {
  return (
    <div className="max-h-[44vh] overflow-auto rounded-lg border border-line">
      <table className="w-full text-left text-xs tabular-nums">
        <thead className="sticky top-0 bg-surface text-muted">
          <tr>
            <th className="px-3 py-2">更新时间 / 编号</th>
            <th className="px-3 py-2">行情区间 / 最近同步来源</th>
            <th className="px-3 py-2 text-right">快照大小</th>
            <th className="px-3 py-2 text-right">状态</th>
          </tr>
        </thead>
        <tbody>
          {versions.map((item) => (
            <tr key={item.id} className="border-t border-line">
              <td className="px-3 py-2">
                {modifiedTime(item.modified_at)}
                <div title={item.id} className="text-muted">{item.id.slice(0, 10)}</div>
              </td>
              <td className="px-3 py-2">
                {marketRange(item)}
                <div className="text-muted [overflow-wrap:anywhere]">{item.source || '来源未知'}</div>
              </td>
              <td className="px-3 py-2 text-right">{formatBytes(item.size_bytes)}</td>
              <td className="px-3 py-2 text-right">
                {item.protection === null ? <span className="text-warning">{canPreview ? '可清理' : '待核实'}</span>
                  : <span className={item.protection === 'current' ? 'rounded-md bg-tide-soft px-2 py-1 font-semibold text-tide-ink' : 'text-secondary'}>
                    {protectionLabels[item.protection] ?? protectionLabels.unknown}
                  </span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function MarketVersionsDialog({ onClose }: { onClose: () => void }) {
  const { confirmation, requestConfirmation } = useConfirmation();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState<ApiError | null>(null);
  const blocked = workspaceBlocker(useJobStore());
  const client = useQueryClient();
  const query = useQuery({
    queryKey: versionsKey,
    queryFn: () => requireApiData(window.tideseeker.api.listMarketVersions()),
    enabled: !blocked, retry: false, gcTime: 0, staleTime: 0,
  });
  const data = query.isSuccess && !query.isFetching && !blocked ? query.data : null;
  const plan = data && cleanupPlan(data);

  function confirmCleanup() {
    if (busy || !plan) return;
    const { token, targets, summary } = plan;
    requestConfirmation({
      title: '永久清理这些行情快照？',
      subject: <div>
        <p className="font-semibold">{summary}</p>
        <ul className="mt-2 max-h-40 overflow-y-auto" tabIndex={0} aria-label="待清理快照">
          {targets.map((item) => (
            <li key={item.id} className="border-t border-line py-1">
              {marketRange(item)} · {formatBytes(item.size_bytes)}
              <div className="text-muted">{item.id}</div>
            </li>
          ))}
        </ul>
      </div>,
      description: '只删除上面列出的历史行情快照，无法撤销。当前行情、受保护的快照和同步记录均保留。',
      confirmLabel: '永久清理',
      destructive: true,
      onConfirm: async () => {
        setBusy(true);
        setError(null);
        setNotice('');
        try {
          const latest = client.getQueryState<MarketVersions>(versionsKey);
          if (workspaceBlocker(jobStore.getSnapshot()) || latest?.status !== 'success'
            || latest.fetchStatus !== 'idle' || latest.data?.preview_token !== token) {
            setError(workspaceError(null, '快照或任务状态已有变化，请重新确认。'));
            return;
          }
          const result = await requireApiData(window.tideseeker.api.cleanupMarketVersions(token));
          const removed = new Set(result.removed);
          if (!validBytes(result.reclaimed_bytes) || result.removed.length !== targets.length
            || !targets.every((item) => removed.has(item.id))) throw new Error('Unexpected cleanup result');
          setNotice(`已清理 ${targets.length} 个快照，估计释放 ${formatBytes(result.reclaimed_bytes)}。`);
        } catch (caught) {
          setError(workspaceError(caught, '无法确认清理结果，请核对最新快照列表。'));
        } finally {
          if (!workspaceBlocker(jobStore.getSnapshot())) await query.refetch();
          setBusy(false);
        }
      },
    });
  }

  return (
    <>
      <FormDialog titleId="versions-title" onDismiss={onClose} busy={busy} wide>
        <div className="flex items-center gap-2">
          <h2 id="versions-title" className="mr-auto text-lg font-semibold">行情快照</h2>
          <button type="button" className="icon-button" aria-label="刷新行情快照" disabled={busy || !!blocked || query.isFetching}
            onClick={() => { setError(null); setNotice(''); void query.refetch(); }}>
            <RefreshCw size={15} aria-hidden="true" />
          </button>
          <button type="button" className="button-secondary button-sm" disabled={busy} onClick={onClose}>关闭</button>
        </div>
        <div className="mt-3 space-y-3 text-xs leading-5 text-secondary">
          <p>删除同步记录不会删除行情快照。当前版本、前两版、近 7 天及仍被引用的快照均受保护。</p>
          {notice && <p role="status" className="font-semibold text-tide-ink">{notice}</p>}
          {error && <ErrorBanner error={error} />}
          {blocked ? <p role="status" className="notice-strip">{blocked}</p>
            : query.isFetching ? <p role="status">正在读取行情快照…</p>
            : query.error ? <ErrorBanner error={workspaceError(query.error, '无法读取行情快照，请刷新重试。')} />
            : !data?.versions.length ? <p className="rounded-lg bg-surface p-5 text-center" role="status">暂无行情快照。同步发布行情后可在这里查看。</p>
            : <>
              <VersionsTable versions={data.versions} canPreview={!!plan} />
              {data.versions.some((item) => item.protection === 'unknown') &&
                <p>若旧回测未记录快照编号或快照内容无法核实，相关快照会保留。</p>}
              <p className="text-muted">各快照可能共享文件，预计释放空间不重复计算共享部分。恢复不带入同步历史，相关快照的来源可能显示未知。</p>
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
                <p className="text-sm font-semibold text-ink">
                  {plan ? `可清理 ${plan.summary}` : data.versions.some((item) => item.protection === null)
                    ? '清理范围无法核实，请刷新重试。' : '暂无可清理的快照'}
                </p>
                <button type="button" className="button-secondary" disabled={busy || !plan} onClick={confirmCleanup}>
                  <Trash2 size={15} aria-hidden="true" />清理历史快照
                </button>
              </div>
            </>}
        </div>
      </FormDialog>
      {confirmation}
    </>
  );
}
