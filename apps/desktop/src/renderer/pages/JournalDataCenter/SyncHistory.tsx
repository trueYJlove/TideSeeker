import { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronDown, ChevronRight, FileClock, RefreshCw, RotateCcw, Trash2 } from 'lucide-react';
import type { components } from '../../../shared/api-types';
import type { ApiError, ApiMethods } from '../../../shared/ipc-contract';
import { formatNullableNumber } from '../../../shared/formatters';
import { syncRunStatusLabel } from '../../../shared/labels';
import { ErrorBanner } from '../../components/ErrorBanner';
import { useConfirmation } from '../../components/ConfirmationDialog';
import { ApiRequestError, requireApiData, requireDeletion } from '../../lib/api-client';
import { archiveError } from '../../lib/archive-error';
import { jobStore, useJobStore } from '../../lib/job-store';
import { SyncRepairPanel } from './SyncRepairPanel';
import { formatSyncErrorMessage } from '../../lib/sync-diagnostics';

type SyncRun = components['schemas']['DataSyncRunItem'];
type SyncRunDetail = components['schemas']['DataSyncRunDetailResponse'];
type SyncRequest = Parameters<ApiMethods['startDataSync']>[0];
type SyncProvider = SyncRequest['provider'];

function formatSyncTime(value: string | null): string {
  if (!value) return '时间未知';
  const time = new Date(value);
  if (!Number.isFinite(time.getTime())) return value;
  return new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'medium' }).format(time);
}

const PAGE_SIZE = 20;
const DELETABLE = new Set(['DONE', 'SUCCEEDED', 'PARTIAL', 'FAILED', 'CANCELLED']);
const DISCARDABLE_REVIEW = new Set(['PARTIAL', 'FAILED', 'CANCELLED', 'REVIEW_REQUIRED']);
const RESUMABLE_PROVIDERS: ReadonlySet<string> = new Set<SyncProvider>(['baostock', 'tushare_pro', 'akshare']);
const SYNC_SCOPE_RANGE = /^(\d{4}-\d{2}-\d{2}):(\d{4}-\d{2}-\d{2}):/;

function parseResumableSync(run: SyncRun): SyncRequest | null {
  if (run.status !== 'PARTIAL' && run.status !== 'FAILED') return null;
  if (!RESUMABLE_PROVIDERS.has(run.provider)) return null;
  const match = SYNC_SCOPE_RANGE.exec(run.sync_scope);
  if (!match) return null;
  const [, start, end] = match;
  if (!start || !end || start > end) return null;
  // A scope is not a run identity: multiple interrupted jobs can share it.
  return { provider: run.provider as SyncProvider, start, end, run_id: run.id };
}

function SyncRunRow({
  run, selected, detail, loading, error, resumable, resumeDisabled, resuming,
  onResume, onSkipPublish, onToggle, onPage, onDelete, deleteDisabled,
}: {
  onDelete: () => void;
  deleteDisabled: boolean;
  run: SyncRun;
  selected: boolean;
  detail: SyncRunDetail | undefined;
  loading: boolean;
  error: unknown;
  resumable: SyncRequest | null;
  resumeDisabled: boolean;
  resuming: boolean;
  onResume: (request: SyncRequest) => void;
  onSkipPublish: (request: SyncRequest) => void;
  onToggle: () => void;
  onPage: (offset: number) => void;
}) {
  const interval = SYNC_SCOPE_RANGE.exec(run.sync_scope);
  const deletable = !run.publication_held && DELETABLE.has(run.status);
  const discardableReview = Boolean(run.publication_held) && DISCARDABLE_REVIEW.has(run.status);
  const canRepair = resumable?.provider === 'baostock' && run.checkpoints.failed > 0
    && run.checkpoints.done + run.checkpoints.failed === run.checkpoints.total;
  const stockTotal = Math.max(0, run.checkpoints.total - 4);
  const canSkipPublish = canRepair && run.checkpoints.failed > 0
    && run.checkpoints.failed <= 20 && stockTotal > 0
    && run.checkpoints.failed / stockTotal <= 0.01;
  const finished = run.status === 'SUCCEEDED' || run.status === 'DONE';
  return (
    <>
      <tr className="border-t border-line/70 hover:bg-surface">
        <td className="px-3 py-3">
          <button className="flex items-center gap-2 text-left font-semibold text-ink" type="button" onClick={onToggle} aria-expanded={selected}>
            {selected ? <ChevronDown size={15} aria-hidden="true" /> : <ChevronRight size={15} aria-hidden="true" />}
            <span className="tabular-nums" title={run.created_at ?? undefined}>{formatSyncTime(run.created_at)}</span>
          </button>
        </td>
        <td className="whitespace-nowrap px-3 py-3">{run.provider}</td>
        <td className="px-3 py-3 text-muted [overflow-wrap:anywhere]" title={run.sync_scope}>
          {interval ? <><span className="whitespace-nowrap">{interval[1]}</span> 至 <span className="whitespace-nowrap">{interval[2]}</span></> : run.sync_scope}
        </td>
        <td className="whitespace-nowrap px-3 py-3"><span className={`rounded-md px-2 py-0.5 text-xs font-medium ${run.status === 'SUCCEEDED' || run.status === 'DONE' ? 'bg-status-ok-soft text-status-ok' : run.status === 'FAILED' ? 'bg-status-danger-soft text-status-danger' : 'bg-warning-soft text-warning-ink'}`}>{syncRunStatusLabel(run.status)}</span></td>
        <td className="px-3 py-3 text-right tabular-nums">{formatNullableNumber(run.checkpoints.done, 0)}/{formatNullableNumber(run.checkpoints.total, 0)} 完成{run.checkpoints.failed > 0 && <span className={`ml-2 ${finished ? 'text-warning-ink' : 'text-status-danger'}`}>{run.checkpoints.failed} {finished ? '已跳过' : '失败'}</span>}</td>
        <td className="whitespace-nowrap px-3 py-2 text-right">
          <div className="flex flex-wrap items-center justify-end gap-1">
            {resumable && (!run.publication_held || !canRepair) && (
              <button className="button-secondary button-sm" type="button"
                disabled={resumeDisabled || resuming} title="继续这条同步记录，复用有效的检查点"
                onClick={() => onResume(resumable)}>
                <RotateCcw size={13} aria-hidden="true" />
                {resuming ? '提交中…' : '继续同步'}
              </button>
            )}
            {deletable ? (
              <button type="button" className="icon-button !min-h-8 !min-w-8 hover:!text-status-danger"
                title={deleteDisabled ? '请等待同步或刷新完成' : '删除同步记录'}
                aria-label={`删除同步记录 ${run.provider} · ${formatSyncTime(run.created_at)}`}
                disabled={deleteDisabled} onClick={onDelete}>
                <Trash2 size={15} aria-hidden="true" />
              </button>
            ) : discardableReview ? (
              <button type="button" className="icon-button !min-h-8 !min-w-8 text-warning-ink hover:!text-status-danger"
                title={deleteDisabled ? '请等待同步或刷新完成' : '放弃未发布的待核验记录并删除（不影响已入库行情）'}
                aria-label={`放弃并删除待核验记录 ${run.provider} · ${formatSyncTime(run.created_at)}`}
                disabled={deleteDisabled} onClick={onDelete}>
                <Trash2 size={15} aria-hidden="true" />
              </button>
            ) : <span className="text-muted">—</span>}
          </div>
        </td>
      </tr>
      {selected && (
        <tr className="border-t border-line/70 bg-surface">
          <td colSpan={6} className="px-4 py-4">
            {run.publication_held && (
              <section aria-label="行情发布状态" className="mb-3 space-y-2 rounded-lg border border-warning/40 p-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="font-semibold text-warning-ink">发布已暂停，当前行情不受影响</p>
                  {discardableReview && (
                    <button type="button" className="button-secondary button-sm text-status-danger"
                      disabled={deleteDisabled} onClick={onDelete}>
                      <Trash2 size={13} aria-hidden="true" />
                      放弃并删除记录
                    </button>
                  )}
                </div>
                <p className="text-muted">重试只补缺项，不代表数据准确。该批数据须独立核验，不能在此强制发布。</p>
                {!!detail?.review_issues?.length && (
                  <ul className="max-h-36 overflow-auto text-muted" aria-label="触发核验的记录">
                    {detail.review_issues.map((issue) => (
                      <li key={JSON.stringify(issue)} className="py-0.5 tabular-nums">
                        {issue.partition_key} · {issue.error_date ?? '日期待核实'} · {formatSyncErrorMessage(issue.error_message)}
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            )}
            {canRepair && resumable && <SyncRepairPanel disabled={resumeDisabled || resuming}
              failed={run.checkpoints.failed}
              canSkipPublish={canSkipPublish}
              onSkipPublish={() => onSkipPublish({ ...resumable, repair: {
                expected_revision: run.record_revision, corrections: [], skip_failed_stocks: true,
              } })}
              onSubmit={(corrections) => onResume({ ...resumable, repair: {
                expected_revision: run.record_revision, corrections, skip_failed_stocks: false,
              } })} />}
            {resumable && (
              <p className="mb-3 text-xs text-muted">
                点击“继续同步”将沿用原范围（{resumable.start} 至 {resumable.end}），跳过可复用的已完成分区。若本地行情版本变更或暂存数据失效，需重新下载。
              </p>
            )}
            {loading ? <p className="text-xs text-muted">读取分区明细…</p> : error ? <ErrorBanner error={error instanceof ApiRequestError ? error.apiError : { code: 'API_ERROR', message: '无法读取同步分区明细。', details: null }} /> : detail?.checkpoints.length ? (
              <div className="overflow-x-auto rounded-lg border border-line bg-panel">
                <table className="w-full text-left text-xs">
                  <thead className="bg-surface text-muted"><tr><th className="px-3 py-2">数据分区</th><th className="px-3 py-2">状态</th><th className="px-3 py-2 text-right">写入行数</th><th className="px-3 py-2 text-right">重试</th><th className="px-3 py-2">错误信息</th></tr></thead>
                  <tbody>{detail.checkpoints.map((item) => <tr className="border-t border-line/70" key={`${item.sync_scope}-${item.partition_key}`}><td className="px-3 py-2">{item.sync_scope} · {item.partition_key}</td><td className="px-3 py-2">{item.status}</td><td className="px-3 py-2 text-right tabular-nums">{formatNullableNumber(item.rows_fetched, 0)}</td><td className="px-3 py-2 text-right tabular-nums">{formatNullableNumber(item.retry_count, 0)}</td><td className="max-w-[420px] px-3 py-2 text-muted">{formatSyncErrorMessage(item.error_message)}{item.error_date && <span className="block tabular-nums">{item.error_date}{item.error_check && ({ ohlc: ' · 开高低收', amount_volume: ' · 成交量 / 成交额', adjustment: ' · 前收 / 复权因子', repair_evidence: ' · 更正证据不匹配' } as Record<string, string>)[item.error_check]}</span>}</td></tr>)}</tbody>
                </table>
                {detail.total > detail.limit && <nav aria-label="检查点分页" className="flex items-center justify-end gap-2 border-t border-line px-3 py-2 text-xs tabular-nums text-secondary">
                  <span className="mr-auto text-muted">{detail.offset + 1}–{detail.offset + detail.checkpoints.length} / {detail.total}</span>
                  <button className="button-secondary button-sm" type="button" disabled={detail.offset === 0} onClick={() => onPage(Math.max(0, detail.offset - detail.limit))}>上一页</button>
                  <button className="button-secondary button-sm" type="button" disabled={detail.offset + detail.limit >= detail.total} onClick={() => onPage(detail.offset + detail.limit)}>下一页</button>
                </nav>}
              </div>
            ) : <p className="text-xs text-muted">此同步运行没有分区检查点。</p>}
          </td>
        </tr>
      )}
    </>
  );
}

export function SyncHistory({ tushareConfigured }: { tushareConfigured: boolean | undefined }) {
  const { engine, syncBlocked } = useJobStore();
  const ready = engine.status === 'READY';
  const queryClient = useQueryClient();
  const { confirmation, requestConfirmation } = useConfirmation();
  const [offset, setOffset] = useState(0);
  const [notice, setNotice] = useState('');
  const [checkpointOffset, setCheckpointOffset] = useState(0);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [resumingRunId, setResumingRunId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<ApiError | null>(null);

  const syncRunsQuery = useQuery({
    queryKey: ['data-sync-runs', offset],
    queryFn: () => requireApiData(window.tideseeker.api.listDataSyncRuns({ limit: PAGE_SIZE, offset })),
    enabled: ready,
    retry: false,
  });
  const selectedRunQuery = useQuery({
    queryKey: ['data-sync-run', selectedRunId, checkpointOffset],
    queryFn: () => requireApiData(window.tideseeker.api.getDataSyncRun(selectedRunId ?? '', { limit: 50, offset: checkpointOffset })),
    enabled: ready && selectedRunId !== null,
    retry: false,
  });

  const runs = syncRunsQuery.data?.items ?? [];
  const total = syncRunsQuery.data?.total ?? 0;
  const blocked = !ready || syncBlocked || resumingRunId !== null || syncRunsQuery.isFetching;
  function changePage(next: number) {
    setSelectedRunId(null);
    setCheckpointOffset(0);
    setOffset(next);
  }
  useEffect(() => {
    if (!syncRunsQuery.data || syncRunsQuery.isFetching || syncRunsQuery.isError) return;
    const last = Math.max(0, Math.ceil(total / PAGE_SIZE) - 1) * PAGE_SIZE;
    if (offset > last) changePage(last);
    else if (!syncRunsQuery.data.items.some((run) => run.id === selectedRunId)) setSelectedRunId(null);
  }, [syncRunsQuery.data, syncRunsQuery.isFetching, syncRunsQuery.isError, offset, total, selectedRunId]);

  const requestDelete = (run: SyncRun) => {
    const isHeldDiscard = Boolean(run.publication_held) && DISCARDABLE_REVIEW.has(run.status);
    if (blocked || (!isHeldDiscard && (run.publication_held || !DELETABLE.has(run.status)))) return;
    const range = SYNC_SCOPE_RANGE.exec(run.sync_scope);
    requestConfirmation({
      title: isHeldDiscard ? '放弃未发布的待核验记录并删除？' : '删除这条同步记录？',
      subject: <div>
        <p className="font-semibold">{run.provider} · {syncRunStatusLabel(run.status)} · {formatSyncTime(run.created_at)}</p>
        <p className="text-muted">{range ? `${range[1]} 至 ${range[2]}` : run.sync_scope} · {formatNullableNumber(run.checkpoints.total, 0)} 个检查点</p>
      </div>,
      description: isHeldDiscard
        ? '该记录包含未发布的异常校验项。删除后将永久丢弃本次暂存数据、检查点与核验明细，无法再对此记录修复或续传；已入库的正式行情和财报不受影响。'
        : '记录、检查点和本次同步的暂存文件将永久删除，无法再从这些检查点继续同步。已入库的行情和财报不受影响。',
      destructive: true,
      confirmLabel: isHeldDiscard ? '放弃并删除' : '删除记录',
      onConfirm: async () => {
        setNotice('');
        setActionError(null);
        try {
          const response = await requireDeletion(run.id, window.tideseeker.api.deleteDataSyncRun(run.id, {
            expected_revision: run.record_revision,
            ...(isHeldDiscard ? { discard_review: true } : {}),
          }));
          if (run.id === selectedRunId) setSelectedRunId(null);
          queryClient.removeQueries({ queryKey: ['data-sync-run', run.id] });
          setNotice(response.cleanup_pending
            ? '同步记录已删除，部分临时文件待下次引擎启动重试清理。'
            : '已删除同步记录，已入库的数据不受影响。');
        } catch (error) {
          setActionError(archiveError(error));
        } finally {
          await queryClient.invalidateQueries({ queryKey: ['data-sync-runs'] });
        }
      },
    });
  };

  const toggleRun = (runId: string) => {
    setCheckpointOffset(0);
    setSelectedRunId((current) => current === runId ? null : runId);
  };

  const resumeSyncRun = async (runId: string, request: SyncRequest) => {
    if (!ready || syncBlocked || resumingRunId !== null) return;
    if (request.provider === 'tushare_pro' && tushareConfigured === false) return;
    setResumingRunId(runId);
    setNotice('');
    setActionError(null);
    try {
      const response = await requireApiData(window.tideseeker.api.startDataSync(request));
      jobStore.trackJob(response.job);
      if (selectedRunId === runId) setCheckpointOffset(0);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['data-sync-runs'] }),
        queryClient.invalidateQueries({ queryKey: ['data-sync-run', runId] }),
      ]);
    } catch (caught) {
      if (caught instanceof ApiRequestError && caught.apiError.code === 'CONFLICT') {
        jobStore.reportSyncConflict();
        return;
      }
      if (caught instanceof ApiRequestError) setActionError(caught.apiError);
      else setActionError({ code: 'ENGINE_UNAVAILABLE', message: '无法续传同步作业，请检查引擎状态。', details: null });
    } finally {
      setResumingRunId(null);
    }
  };

  return (
    <section className="panel-surface min-w-0 overflow-hidden" aria-labelledby="sync-history-title">
      {confirmation}
      <div className="panel-header">
        <div>
          <div className="flex items-center gap-2">
            <FileClock size={16} strokeWidth={1.6} className="text-muted" aria-hidden="true" />
            <h2 className="text-base font-semibold text-ink" id="sync-history-title">同步运行历史</h2>
          </div>
          <p className="mt-0.5 text-xs text-muted">展开记录查看分区、写入行数、重试次数与错误信息。</p>
        </div>
        <button className="icon-button" type="button" aria-label="刷新同步历史"
          onClick={() => void syncRunsQuery.refetch()} disabled={!ready || syncRunsQuery.isFetching}><RefreshCw size={15} aria-hidden="true" /></button>
      </div>
      {notice && <p className="border-b border-line bg-tide-soft/40 px-5 py-2.5 text-xs text-tide-ink" role="status">{notice}</p>}
      {actionError && <div className="border-b border-line p-4"><ErrorBanner error={actionError} onDismiss={() => setActionError(null)} /></div>}
      {syncRunsQuery.error ? <div className="p-5"><ErrorBanner error={syncRunsQuery.error instanceof ApiRequestError ? syncRunsQuery.error.apiError : { code: 'API_ERROR', message: '无法读取同步历史。', details: null }} /></div>
        : syncRunsQuery.isLoading && ready ? <p className="py-8 text-center text-sm text-muted">读取同步历史…</p>
        : runs.length === 0 ? (
          <div className="flex min-h-36 flex-col items-center justify-center px-5 py-10 text-center" role="status">
            <p className="text-sm font-semibold text-ink">还没有同步运行记录</p>
            <p className="mt-1 max-w-sm text-xs leading-5 text-muted">同步运行与分区核验结果会显示在这里。</p>
          </div>
        ) : (
          <div className="max-h-[clamp(440px,50vh,720px)] overflow-auto">
            <table className="w-full min-w-[650px] text-left text-xs">
              <thead className="sticky top-0 bg-surface text-xs text-muted">
                <tr>{['创建时间 / 详情', '来源', '范围', '状态', '检查点', '操作'].map((title, index) =>
                  <th className={'px-4 py-2.5 ' + (index >= 4 ? 'text-right' : '')} key={title}>{title}</th>)}</tr>
              </thead>
              <tbody>{runs.map((run) => {
                const resumable = parseResumableSync(run);
                return (
                  <SyncRunRow
                    key={run.id}
                    run={run}
                    selected={selectedRunId === run.id}
                    detail={selectedRunQuery.data}
                    loading={selectedRunId === run.id && selectedRunQuery.isLoading}
                    error={selectedRunId === run.id ? selectedRunQuery.error : null}
                    resumable={resumable}
                    resumeDisabled={blocked || (resumable?.provider === 'tushare_pro' && tushareConfigured === false)}
                    resuming={resumingRunId === run.id}
                    onResume={(request) => void resumeSyncRun(run.id, request)}
                    onSkipPublish={(request) => {
                      const range = SYNC_SCOPE_RANGE.exec(run.sync_scope);
                      requestConfirmation({
                        title: '跳过异常个股并发布其余行情？',
                        subject: <div>
                          <p className="font-semibold">{run.provider} · {range ? `${range[1]} 至 ${range[2]}` : run.sync_scope}</p>
                          <p className="text-muted">将跳过 {formatNullableNumber(run.checkpoints.failed, 0)} 只校验失败股票，直接发布已下载的 {formatNullableNumber(run.checkpoints.done, 0)} 个已完成分区。</p>
                        </div>,
                        description: '无需重新下载。被跳过的股票在本窗口内不会写入行情表或进入回测，但会保留失败记录和审计明细供后续核查。',
                        confirmLabel: '确认跳过并发布',
                        onConfirm: async () => {
                          await resumeSyncRun(run.id, request);
                        },
                      });
                    }}
                    onPage={setCheckpointOffset}
                    onToggle={() => toggleRun(run.id)}
                    onDelete={() => requestDelete(run)}
                    deleteDisabled={blocked}
                  />
                );
              })}</tbody>
            </table>
          </div>
        )}
      {total > PAGE_SIZE && (
        <nav aria-label="同步历史分页" className="flex flex-wrap items-center justify-end gap-3 border-t border-line px-5 py-2.5 text-xs text-secondary">
          <span className="mr-auto tabular-nums">{offset + 1}–{offset + runs.length} / {total}</span>
          <button className="button-secondary button-sm" type="button" disabled={offset === 0} onClick={() => changePage(Math.max(0, offset - PAGE_SIZE))}>上一页</button>
          <button className="button-secondary button-sm" type="button" disabled={offset + PAGE_SIZE >= total} onClick={() => changePage(offset + PAGE_SIZE)}>下一页</button>
        </nav>
      )}
    </section>
  );
}
