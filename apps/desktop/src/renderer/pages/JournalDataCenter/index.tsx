import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Activity, ArrowDownToLine, ChevronDown, ChevronRight, Database, FileClock, Plus, RefreshCw, RotateCcw, Trash2 } from 'lucide-react';
import type { components } from '../../../shared/api-types';
import type { ApiError, ApiMethods } from '../../../shared/ipc-contract';
import { formatDateRange, formatNullableNumber, formatPercent, formatRatePercent, changeTone } from '../../../shared/formatters';
import { syncRunStatusLabel } from '../../../shared/labels';
import { StockPicker } from '../../components/StockPicker';
import { STOCK_CODE, stockQuery } from '../../lib/stock-search';
import { ErrorBanner } from '../../components/ErrorBanner';
import { SyncForm } from '../../components/SyncForm';
import { regimeLabel } from '../../components/RegimeBadge';
import { ApiRequestError, requireApiData } from '../../lib/api-client';
import { jobStore, useJobStore } from '../../lib/job-store';
import type { JournalDraft, JournalTab, StockContext } from '../../lib/navigation';

type JournalTrade = components['schemas']['JournalTradeItem'];
type Coverage = components['schemas']['DataCoverageResponse'];
type SyncRun = components['schemas']['DataSyncRunItem'];
type SyncRunDetail = components['schemas']['DataSyncRunDetailResponse'];
type SyncRequest = Parameters<ApiMethods['startDataSync']>[0];
type SyncProvider = SyncRequest['provider'];
type TradeStatus = 'ALL' | 'OPEN' | 'CLOSED';
type FormState = {
  tsCode: string;
  signalCode?: string;
  entryDate: string;
  entryPrice: string;
  entryShares: string;
  exitDate: string;
  exitPrice: string;
  exitShares: string;
  note: string;
  snapshotId: number | null;
  signalDate: string;
};

interface JournalDataCenterPageProps {
  activeTab: JournalTab;
  onTabChange: (tab: JournalTab) => void;
  draft: JournalDraft | null;
  onConsumeDraft: () => void;
  onOpenStock: (context: StockContext) => void;
}

const EMPTY_FORM: FormState = {
  tsCode: '', entryDate: '', entryPrice: '', entryShares: '', exitDate: '', exitPrice: '',
  exitShares: '', note: '', snapshotId: null, signalDate: '',
};

function today(): string {
  const value = new Date();
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
}

function toApiError(error: unknown, fallback: string): ApiError | null {
  if (error instanceof ApiRequestError) return error.apiError;
  if (!error) return null;
  return { code: 'INTERNAL_ERROR', message: fallback, details: null };
}

function positiveNumber(value: string): number | null {
  if (!value.trim()) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
}

function positiveInteger(value: string): number | null {
  const parsed = Number(value);
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : null;
}

function TradeMetric({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: string }) {
  return (
    <div className="rounded-xl border border-line bg-panel px-4 py-3">
      <div className="text-xs font-medium text-muted">{label}</div>
      <div className={`mt-1.5 text-lg font-semibold tabular-nums ${tone ?? 'text-ink'}`}>{value}</div>
      {note && <div className="mt-0.5 text-xs text-muted">{note}</div>}
    </div>
  );
}

const RESUMABLE_PROVIDERS: ReadonlySet<string> = new Set<SyncProvider>(['baostock', 'tushare_pro', 'akshare']);
const SYNC_SCOPE_RANGE = /^(\d{4}-\d{2}-\d{2}):(\d{4}-\d{2}-\d{2}):/;
const SYNC_ERROR_LABELS: Record<string, string> = {
  SYNC_RATE_LIMITED: 'SYNC_RATE_LIMITED（数据源触发限流）',
  SYNC_DISCONNECTED: 'SYNC_DISCONNECTED（数据源连接中断）',
  SYNC_FETCH_FAILED: 'SYNC_FETCH_FAILED（分区拉取失败）',
  SYNC_PLAN_FAILED: 'SYNC_PLAN_FAILED（同步规划失败）',
  SYNC_PUBLISH_FAILED: 'SYNC_PUBLISH_FAILED（数据落库校验失败）',
};

function parseResumableSync(run: SyncRun): SyncRequest | null {
  if (run.status !== 'PARTIAL' && run.status !== 'FAILED') return null;
  if (!RESUMABLE_PROVIDERS.has(run.provider)) return null;
  const match = SYNC_SCOPE_RANGE.exec(run.sync_scope);
  if (!match) return null;
  const [, start, end] = match;
  if (!start || !end || start > end) return null;
  return { provider: run.provider as SyncProvider, start, end };
}

function formatSyncErrorMessage(value: string | null): string {
  if (!value) return '—';
  return SYNC_ERROR_LABELS[value] ?? value;
}

function SyncRunRow({ run, selected, detail, loading, error, resumable, resumeDisabled, resuming, onResume, onToggle, onPage }: {
  run: SyncRun;
  selected: boolean;
  detail: SyncRunDetail | undefined;
  loading: boolean;
  error: unknown;
  resumable: SyncRequest | null;
  resumeDisabled: boolean;
  resuming: boolean;
  onResume: (request: SyncRequest) => void;
  onToggle: () => void;
  onPage: (offset: number) => void;
}) {
  return (
    <>
      <tr className="border-t border-line/70 hover:bg-surface">
        <td className="px-3 py-3">
          <button className="flex items-center gap-2 text-left font-semibold text-ink" type="button" onClick={onToggle} aria-expanded={selected}>
            {selected ? <ChevronDown size={15} aria-hidden="true" /> : <ChevronRight size={15} aria-hidden="true" />}
            <span>{run.created_at ?? '时间未知'}</span>
          </button>
        </td>
        <td className="whitespace-nowrap px-3 py-3">{run.provider}</td>
        <td className="whitespace-nowrap px-3 py-3 text-muted">{run.sync_scope}</td>
        <td className="px-3 py-3"><span className={`rounded-md px-2 py-0.5 text-xs font-medium ${run.status === 'SUCCEEDED' || run.status === 'DONE' ? 'bg-fall-soft text-fall' : run.status === 'FAILED' ? 'bg-rise-soft text-rise' : 'bg-warning-soft text-warning'}`}>{syncRunStatusLabel(run.status)}</span></td>
        <td className="px-3 py-3 text-right tabular-nums">{formatNullableNumber(run.checkpoints.done, 0)}/{formatNullableNumber(run.checkpoints.total, 0)} 完成{run.checkpoints.failed > 0 && <span className="ml-2 text-rise">{run.checkpoints.failed} 失败</span>}</td>
        <td className="whitespace-nowrap px-3 py-2 text-right">
          {resumable ? (
            <button
              className="button-secondary button-sm"
              type="button"
              disabled={resumeDisabled || resuming}
              title="跳过已完成分区，仅重跑失败与待处理分区"
              onClick={() => onResume(resumable)}
            >
              <RotateCcw size={13} aria-hidden="true" />
              {resuming ? '提交中…' : '继续同步'}
            </button>
          ) : (
            <span className="text-muted">—</span>
          )}
        </td>
      </tr>
      {selected && (
        <tr className="border-t border-line/70 bg-surface">
          <td colSpan={6} className="px-4 py-4">
            {resumable && (
              <p className="mb-3 text-xs text-muted">
                点击“继续同步”将沿用原范围（{resumable.start} 至 {resumable.end}）跳过已完成分区，仅重跑失败与待处理分区。
              </p>
            )}
            {loading ? <p className="text-xs text-muted">读取分区明细…</p> : error ? <ErrorBanner error={toApiError(error, '无法读取同步分区明细。')} /> : detail?.checkpoints.length ? (
              <div className="overflow-x-auto rounded-lg border border-line bg-panel">
                <table className="w-full text-left text-xs">
                  <thead className="bg-surface text-muted"><tr><th className="px-3 py-2">数据分区</th><th className="px-3 py-2">状态</th><th className="px-3 py-2 text-right">写入行数</th><th className="px-3 py-2 text-right">重试</th><th className="px-3 py-2">错误信息</th></tr></thead>
                  <tbody>{detail.checkpoints.map((item) => <tr className="border-t border-line/70" key={`${item.sync_scope}-${item.partition_key}`}><td className="px-3 py-2">{item.sync_scope} · {item.partition_key}</td><td className="px-3 py-2">{item.status}</td><td className="px-3 py-2 text-right tabular-nums">{formatNullableNumber(item.rows_fetched, 0)}</td><td className="px-3 py-2 text-right tabular-nums">{formatNullableNumber(item.retry_count, 0)}</td><td className="max-w-[420px] px-3 py-2 text-muted">{formatSyncErrorMessage(item.error_message)}</td></tr>)}</tbody>
                </table>
                {detail.total > detail.limit && <nav aria-label="检查点分页" className="flex items-center gap-3 p-2">
                  <button type="button" disabled={detail.offset === 0} onClick={() => onPage(Math.max(0, detail.offset - detail.limit))}>上一页</button>
                  <span>{detail.offset + 1}–{detail.offset + detail.checkpoints.length} / {detail.total}</span>
                  <button type="button" disabled={detail.offset + detail.limit >= detail.total} onClick={() => onPage(detail.offset + detail.limit)}>下一页</button>
                </nav>}
              </div>
            ) : <p className="text-xs text-muted">此同步运行没有分区检查点。</p>}
          </td>
        </tr>
      )}
    </>
  );
}

function formatCoveragePercent(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) ? formatNullableNumber(value) + '%' : '—';
}

function CoverageTile({ label, value, detail }: { label: string; value: string; detail: string }) {
  return <div className="rounded-xl border border-line bg-panel p-4"><div className="text-xs font-medium text-muted">{label}</div><div className="mt-2 text-sm font-semibold text-ink">{value}</div><div className="mt-1 text-xs leading-5 text-muted">{detail}</div></div>;
}

export function JournalDataCenterPage({ activeTab, onTabChange, draft, onConsumeDraft, onOpenStock }: JournalDataCenterPageProps) {
  const { engine, syncBlocked } = useJobStore();
  const ready = engine.status === 'READY';
  const queryClient = useQueryClient();
  const [filterInput, setFilterInput] = useState('');
  const [tsCodeFilter, setTsCodeFilter] = useState('');
  const [status, setStatus] = useState<TradeStatus>('ALL');
  const [regime, setRegime] = useState('');
  const [formOpen, setFormOpen] = useState(false);
  const [editingTrade, setEditingTrade] = useState<JournalTrade | null>(null);
  const [deleteTrade, setDeleteTrade] = useState<JournalTrade | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const [pageError, setPageError] = useState<ApiError | null>(null);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [checkpointOffset, setCheckpointOffset] = useState(0);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [resumingRunId, setResumingRunId] = useState<string | null>(null);
  const [resumeError, setResumeError] = useState<ApiError | null>(null);
  const consumedDraftRef = useRef<JournalDraft | null>(null);

  const systemQuery = useQuery({
    queryKey: ['system-status'],
    queryFn: () => requireApiData(window.tideseeker.api.getSystemStatus()),
    enabled: ready,
    retry: false,
  });
  const coverageQuery = useQuery({
    queryKey: ['data-coverage'],
    queryFn: () => requireApiData(window.tideseeker.api.getDataCoverage()),
    enabled: ready && activeTab === 'data',
    retry: false,
  });
  // Keep the last applied filter while the lookup text is incomplete.
  const changeFilter = (text: string) => {
    setFilterInput(text);
    const code = stockQuery(text);
    if (!code || STOCK_CODE.test(code)) setTsCodeFilter(code);
  };
  const tradesQuery = useQuery({
    queryKey: ['journal-trades', tsCodeFilter, status, regime],
    queryFn: () => requireApiData(window.tideseeker.api.listJournalTrades({
      limit: 100,
      offset: 0,
      status,
      ...(tsCodeFilter ? { ts_code: tsCodeFilter } : {}),
      ...(regime ? { regime } : {}),
    })),
    enabled: ready && activeTab === 'trades',
    retry: false,
  });
  const syncRunsQuery = useQuery({
    queryKey: ['data-sync-runs'],
    queryFn: () => requireApiData(window.tideseeker.api.listDataSyncRuns({ limit: 20, offset: 0 })),
    enabled: ready && activeTab === 'data',
    retry: false,
  });
  const selectedRunQuery = useQuery({
    queryKey: ['data-sync-run', selectedRunId, checkpointOffset],
    queryFn: () => requireApiData(window.tideseeker.api.getDataSyncRun(selectedRunId ?? '', { limit: 50, offset: checkpointOffset })),
    enabled: ready && activeTab === 'data' && selectedRunId !== null,
    retry: false,
  });

  useEffect(() => {
    if (!draft || consumedDraftRef.current === draft) return;
    consumedDraftRef.current = draft;
    setEditingTrade(null);
    setForm({
      ...EMPTY_FORM,
      tsCode: draft.tsCode,
      signalCode: draft.tsCode,
      entryDate: draft.signalDate ?? '',
      snapshotId: draft.snapshotId ?? null,
      signalDate: draft.signalDate ?? '',
    });
    setFormError(null);
    setFormOpen(true);
    onConsumeDraft();
  }, [draft, onConsumeDraft]);

  const trades = tradesQuery.data?.items ?? [];
  const summary = tradesQuery.data?.summary;
  const runs = syncRunsQuery.data?.items ?? [];
  const coverage: Coverage | undefined = coverageQuery.data;
  const latestRun = runs[0];

  const openCreateForm = () => {
    setEditingTrade(null);
    setForm({ ...EMPTY_FORM, entryDate: today() });
    setFormError(null);
    setFormOpen(true);
  };
  const openEditForm = (trade: JournalTrade) => {
    setEditingTrade(trade);
    setForm({
      tsCode: trade.ts_code,
      entryDate: trade.entry_date,
      entryPrice: String(trade.entry_price),
      entryShares: String(trade.entry_shares),
      exitDate: trade.exit_date ?? '',
      exitPrice: trade.exit_price === null ? '' : String(trade.exit_price),
      exitShares: trade.exit_shares === null ? '' : String(trade.exit_shares),
      note: trade.note ?? '',
      snapshotId: trade.snapshot_id,
      signalDate: '',
    });
    setFormError(null);
    setFormOpen(true);
  };

  const invalidateTrades = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['journal-trades'] }),
      queryClient.invalidateQueries({ queryKey: ['stock-attribution'] }),
    ]);
  };

  const saveTrade = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!ready || saving) return;
    setFormError(null);
    const tsCode = stockQuery(form.tsCode);
    const entryPrice = positiveNumber(form.entryPrice);
    const entryShares = positiveInteger(form.entryShares);
    const exitDate = form.exitDate || null;
    const exitPrice = positiveNumber(form.exitPrice);
    const exitShares = form.exitShares ? positiveInteger(form.exitShares) : null;
    const hasAnyExit = Boolean(exitDate || form.exitPrice || form.exitShares);
    const hasAllExit = Boolean(exitDate && exitPrice !== null && exitShares !== null);

    if (!editingTrade && !STOCK_CODE.test(tsCode)) {
      setFormError('请在候选列表中选择证券，或输入完整代码，例如 000001.SZ。');
      return;
    }
    if (!editingTrade && !form.entryDate) {
      setFormError('请选择实际入场日。');
      return;
    }
    if (!entryPrice || !entryShares) {
      setFormError('入场价格和股数必须为正数，股数必须是正整数。');
      return;
    }
    if (hasAnyExit && !hasAllExit) {
      setFormError('平仓日期、价格和股数必须全部填写，或全部留空。');
      return;
    }
    if (hasAllExit && exitDate && exitDate < form.entryDate) {
      setFormError('平仓日期不能早于入场日期。');
      return;
    }
    if (hasAllExit && exitShares !== entryShares) {
      setFormError('单表不支持半平仓；平仓股数必须等于入场股数。分批卖出请拆单记录。');
      return;
    }
    if (form.note.length > 1000) {
      setFormError('备注不能超过 1000 字。');
      return;
    }

    setSaving(true);
    try {
      if (editingTrade) {
        await requireApiData(window.tideseeker.api.updateJournalTrade(editingTrade.id, {
          exit_date: exitDate,
          exit_price: hasAllExit ? exitPrice : null,
          exit_shares: hasAllExit ? exitShares : null,
          note: form.note.trim() || null,
        }));
      } else {
        await requireApiData(window.tideseeker.api.createJournalTrade({
          ts_code: tsCode,
          entry_date: form.entryDate,
          entry_price: entryPrice,
          entry_shares: entryShares,
          ...(hasAllExit ? { exit_date: exitDate, exit_price: exitPrice, exit_shares: exitShares } : {}),
          ...(form.snapshotId !== null && form.signalCode === tsCode ? { snapshot_id: form.snapshotId } : {}),
          note: form.note.trim() || null,
        }));
      }
      await invalidateTrades();
      setFormOpen(false);
      setEditingTrade(null);
    } catch (error) {
      setFormError(toApiError(error, '保存交易记录失败，请稍后重试。')?.message ?? '保存交易记录失败。');
    } finally {
      setSaving(false);
    }
  };

  const confirmDelete = async () => {
    if (!ready || !deleteTrade || deleting) return;
    setDeleting(true);
    setPageError(null);
    try {
      await requireApiData(window.tideseeker.api.deleteJournalTrade(deleteTrade.id));
      await invalidateTrades();
      setDeleteTrade(null);
    } catch (error) {
      setPageError(toApiError(error, '删除交易记录失败，请稍后重试。'));
    } finally {
      setDeleting(false);
    }
  };

  const toggleRun = (runId: string) => {
    setCheckpointOffset(0);
    setSelectedRunId((current) => current === runId ? null : runId);
  };

  const resumeSyncRun = async (runId: string, request: SyncRequest) => {
    if (!ready || syncBlocked || resumingRunId !== null) return;
    if (request.provider === 'tushare_pro' && systemQuery.data?.tushare_configured === false) return;
    setResumingRunId(runId);
    setResumeError(null);
    try {
      const response = await requireApiData(window.tideseeker.api.startDataSync(request));
      jobStore.trackJob(response.job);
      await queryClient.invalidateQueries({ queryKey: ['data-sync-runs'] });
    } catch (caught) {
      if (caught instanceof ApiRequestError && caught.apiError.code === 'CONFLICT') {
        jobStore.reportSyncConflict();
        return;
      }
      if (caught instanceof ApiRequestError) setResumeError(caught.apiError);
      else setResumeError({ code: 'ENGINE_UNAVAILABLE', message: '无法续传同步作业，请检查引擎状态。', details: null });
    } finally {
      setResumingRunId(null);
    }
  };

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="page-title">交易复盘与数据中心</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-muted">记录人工交易、核对数据覆盖与同步历史；所有数据保存在本机工作区。</p>
        </div>
        <span className={`rounded-md px-2.5 py-1 text-xs font-medium ${ready ? 'bg-fall-soft text-fall' : 'bg-warning-soft text-warning'}`} role="status">{ready ? '本地引擎就绪' : '等待本地引擎就绪'}</span>
      </div>

      <div className="mb-5 flex gap-2 border-b border-line" role="tablist" aria-label="交易与数据中心">
        <button className={`px-4 py-3 text-sm font-semibold transition-colors ${activeTab === 'trades' ? 'border-b-2 border-tide text-tide' : 'text-muted hover:text-ink'}`} type="button" role="tab" aria-selected={activeTab === 'trades'} onClick={() => onTabChange('trades')}>人工交易复盘</button>
        <button className={`px-4 py-3 text-sm font-semibold transition-colors ${activeTab === 'data' ? 'border-b-2 border-tide text-tide' : 'text-muted hover:text-ink'}`} type="button" role="tab" aria-selected={activeTab === 'data'} onClick={() => onTabChange('data')}>本地数据中心</button>
      </div>

      {!ready && <div className="mb-5 rounded-xl border border-dashed border-line bg-panel p-5 text-sm text-muted" role="status">引擎就绪后会读取本地交易、覆盖度与同步历史。当前查询和写操作均已暂停。</div>}
      {pageError && <div className="mb-5"><ErrorBanner error={pageError} onDismiss={() => setPageError(null)} /></div>}

      {activeTab === 'trades' ? (
        <section aria-label="人工交易复盘">
          <div className="mb-4 rounded-xl border border-warning/30 bg-warning-soft px-4 py-3 text-xs leading-5 text-ink">税前毛收益，不含佣金与印花税；分批卖出请拆单录入。</div>
          <div className="mb-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <TradeMetric label="总记录 / 持仓中" value={`${summary?.total_trades ?? 0} / ${summary?.open_trades ?? 0}`} note="按当前筛选条件汇总" />
            <TradeMetric label="已平仓胜率" value={formatRatePercent(summary?.win_rate)} note={`${summary?.closed_trades ?? 0} 笔已平仓`} />
            <TradeMetric label="平均税前毛收益" value={formatPercent(summary?.avg_realized_return_pct)} note="按已平仓记录计算" tone={changeTone(summary?.avg_realized_return_pct ?? null)} />
            <TradeMetric label="相对模型 Top-K 平均超额" value={formatPercent(summary?.avg_excess_return_pct)} note="按有效模型基准记录计算" tone={changeTone(summary?.avg_excess_return_pct ?? null)} />
          </div>

          <section className="rounded-2xl border border-line bg-panel shadow-card" aria-labelledby="journal-table-title">
            <div className="flex flex-wrap items-end justify-between gap-3 border-b border-line px-5 py-4">
              <div><div className="flex items-center gap-2"><Activity size={16} strokeWidth={1.5} className="text-muted" aria-hidden="true" /><h2 className="text-sm font-semibold" id="journal-table-title">人工交易台账</h2></div><p className="mt-1 text-xs text-muted">点击证券代码查看个股归因与相关记录。</p></div>
              <button className="button-primary" type="button" onClick={openCreateForm} disabled={!ready}><Plus size={15} aria-hidden="true" />记录新交易</button>
            </div>
            <div className="flex flex-wrap items-end gap-3 border-b border-line bg-surface px-5 py-4">
              <StockPicker mode="filter" value={filterInput} onChange={changeFilter} onSelect={changeFilter} disabled={!ready} />
              <label className="field-label min-w-[140px]">持仓状态<select className="field-input" value={status} onChange={(event) => setStatus(event.target.value as TradeStatus)} disabled={!ready}><option value="ALL">全部</option><option value="OPEN">持仓中</option><option value="CLOSED">已平仓</option></select></label>
              <label className="field-label min-w-[160px]">入场市场状态<select className="field-input" value={regime} onChange={(event) => setRegime(event.target.value)} disabled={!ready}><option value="">全部状态</option><option value="BULL_LARGE">大盘趋势</option><option value="BULL_SMALL">小盘趋势</option><option value="OSC_LARGE">大盘震荡</option><option value="OSC_SMALL">小盘震荡</option><option value="BEAR_RISK_OFF">风险防御</option></select></label>
              <button className="button-secondary" type="button" aria-label="刷新交易记录" onClick={() => void tradesQuery.refetch()} disabled={!ready}><RefreshCw size={15} aria-hidden="true" /></button>
            </div>
            {stockQuery(filterInput) !== tsCodeFilter && (
              <p className="px-5 pt-3 text-xs text-muted" role="status">当前显示：{tsCodeFilter || '全部证券'}。选择候选后应用新筛选。</p>
            )}
            {tradesQuery.error ? <div className="p-5"><ErrorBanner error={toApiError(tradesQuery.error, '无法读取交易复盘记录。')} /></div> : tradesQuery.isLoading && ready ? <div className="flex min-h-48 items-center justify-center text-sm text-muted">读取交易记录…</div> : trades.length === 0 ? (
              <div className="flex min-h-64 flex-col items-center justify-center px-6 text-center" role="status">
                <div className="flex size-12 items-center justify-center rounded-2xl bg-tide-soft text-tide"><FileClock size={21} aria-hidden="true" /></div>
                <h3 className="mt-3 text-sm font-semibold text-ink">还没有符合条件的交易记录</h3>
                <p className="mt-1 max-w-md text-xs leading-5 text-muted">可以从今日候选或个股详情带入信号，也可以手动记录一笔实际成交。</p>
                <button className="button-secondary mt-4" type="button" onClick={openCreateForm} disabled={!ready}>记录第一笔交易</button>
              </div>
            ) : (
              <div className="workspace-table overflow-auto rounded-b-2xl">
                <table className="min-w-[1240px] w-full text-left text-xs">
                  <thead className="sticky top-0 z-[1] bg-surface text-xs font-medium text-muted"><tr>{['证券', '状态', '入场日 / 价格', '平仓日 / 价格', '税前毛收益', '相对 Top-K', '排名 / 入场状态', '复权', '备注', '操作'].map((label) => <th className="px-3 py-3" key={label}>{label}</th>)}</tr></thead>
                  <tbody>{trades.map((trade) => (
                    <tr className="border-t border-line/70 hover:bg-surface" key={trade.id}>
                      <td className="whitespace-nowrap px-3 py-3"><button className="font-mono font-semibold text-tide underline-offset-2 hover:underline" type="button" onClick={() => onOpenStock({ tsCode: trade.ts_code, ...(trade.snapshot_id !== null ? { snapshotId: trade.snapshot_id } : {}), tradeDate: trade.entry_date, source: 'journal', returnTo: 'journal' })}>{trade.ts_code}</button><div className="mt-1 text-xs text-muted">{trade.entry_shares} 股</div></td>
                      <td className="px-3 py-3"><span className={`rounded-md px-2 py-0.5 text-xs font-medium ${trade.exit_date ? 'bg-surface-raised text-muted' : 'bg-fall-soft text-fall'}`}>{trade.exit_date ? '已平仓' : '持仓中'}</span></td>
                      <td className="whitespace-nowrap px-3 py-3 tabular-nums">{trade.entry_date}<div className="mt-1 text-muted">¥{formatNullableNumber(trade.entry_price, 2)}</div></td>
                      <td className="whitespace-nowrap px-3 py-3 tabular-nums">{trade.exit_date ?? '—'}<div className="mt-1 text-muted">{trade.exit_price === null ? '—' : `¥${formatNullableNumber(trade.exit_price, 2)}`}</div></td>
                      <td className={`whitespace-nowrap px-3 py-3 font-semibold tabular-nums ${changeTone(trade.realized_return_pct)}`}>{formatPercent(trade.realized_return_pct)}</td>
                      <td className={`whitespace-nowrap px-3 py-3 tabular-nums ${changeTone(trade.realized_return_pct !== null && trade.benchmark_topk_return_pct !== null ? trade.realized_return_pct - trade.benchmark_topk_return_pct : null)}`}>{trade.realized_return_pct !== null && trade.benchmark_topk_return_pct !== null ? formatPercent(trade.realized_return_pct - trade.benchmark_topk_return_pct) : '—'}</td>
                      <td className="whitespace-nowrap px-3 py-3">{trade.model_rank_at_entry === null ? '—' : `#${trade.model_rank_at_entry}`}<div className="mt-1 text-muted">{regimeLabel(trade.regime_at_entry)}</div></td>
                      <td className="px-3 py-3">{trade.is_adj_corrected ? <span className="rounded-md bg-fall-soft px-2 py-1 text-xs font-semibold text-fall">已复权修正</span> : <span className="text-muted">{trade.realized_return_source === 'UNKNOWN' ? '口径未知' : trade.realized_return_source === 'RAW' ? '裸价' : '—'}</span>}</td>
                      <td className="max-w-[180px] truncate px-3 py-3 text-muted" title={trade.note ?? undefined}>{trade.note ?? '—'}</td>
                      <td className="whitespace-nowrap px-3 py-2"><div className="flex gap-1"><button className="button-secondary button-sm" type="button" onClick={() => openEditForm(trade)} disabled={!ready}>{trade.exit_date ? '编辑' : '平仓 / 编辑'}</button><button className="icon-button !min-h-8 !min-w-8 text-rise" type="button" aria-label={`删除 ${trade.ts_code} 交易记录`} onClick={() => setDeleteTrade(trade)} disabled={!ready}><Trash2 size={14} aria-hidden="true" /></button></div></td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            )}
          </section>
        </section>
      ) : (
        <section className="space-y-5" aria-label="本地数据中心">
          {(coverageQuery.error || systemQuery.error || syncRunsQuery.error) && <ErrorBanner error={toApiError(coverageQuery.error ?? systemQuery.error ?? syncRunsQuery.error, '无法读取本地数据中心信息。')} />}
          <section className="rounded-2xl border border-line bg-panel p-5 shadow-card" aria-labelledby="coverage-title">
            <div className="flex flex-wrap items-center justify-between gap-3"><div><div className="flex items-center gap-2"><Database size={16} strokeWidth={1.5} className="text-muted" aria-hidden="true" /><h2 className="text-sm font-semibold" id="coverage-title">数据覆盖度</h2></div><p className="mt-1 text-xs text-muted">状态与覆盖信息来自本地引擎，不代表盘中实时数据。</p></div><div className="flex flex-wrap gap-2 text-xs">{latestRun && <span className="rounded-md bg-surface-raised px-2 py-0.5 text-muted">最近来源 · {latestRun.provider} · {latestRun.status}</span>}{latestRun?.pit_mode && <span className="rounded-md bg-surface-raised px-2 py-0.5 text-muted">PIT · {latestRun.pit_mode}</span>}{latestRun?.st_mode && <span className="rounded-md bg-surface-raised px-2 py-0.5 text-muted">ST · {latestRun.st_mode}</span>}{latestRun?.mv_mode && <span className="rounded-md bg-surface-raised px-2 py-0.5 text-muted">市值 · {latestRun.mv_mode}</span>}{systemQuery.data && <span className="rounded-md bg-surface-raised px-2 py-0.5 text-muted">Tushare Pro · {systemQuery.data.tushare_configured ? '已配置' : '未配置'}</span>}</div></div>
            {coverageQuery.isLoading && ready ? <div className="mt-4 flex min-h-24 items-center justify-center text-sm text-muted">读取本地数据覆盖…</div> : coverage ? (
              <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4 2xl:grid-cols-5">
                <CoverageTile label="交易日历" value={`${formatNullableNumber(coverage.calendar.trading_sessions, 0)} 个交易日`} detail={formatDateRange({ start: coverage.calendar.start, end: coverage.calendar.end })} />
                <CoverageTile label="日线行情" value={`${formatNullableNumber(coverage.daily_bars.valid_stock_count, 0)} 只标的`} detail={`${formatDateRange({ start: coverage.daily_bars.start, end: coverage.daily_bars.end })} · 覆盖 ${formatCoveragePercent(coverage.daily_bars.coverage_pct)}`} />
                <CoverageTile label="指数行情" value={`${Object.keys(coverage.index_daily).length} 个指数`} detail={`${formatNullableNumber(Object.values(coverage.index_daily).reduce((sum, item) => sum + item.covered_sessions, 0), 0)} 个已覆盖交易日`} />
                <CoverageTile label="估值日线" value={`${formatNullableNumber(coverage.valuation_daily.covered_sessions, 0)} 个交易日`} detail={`覆盖 ${formatCoveragePercent(coverage.valuation_daily.coverage_pct)}`} />
                <CoverageTile label="财报 PIT" value={`${formatNullableNumber(coverage.financial_pit.covered_sessions, 0)} 个交易日`} detail={`${coverage.financial_pit.pit_mode ?? '暂无 PIT 模式'} · 覆盖 ${formatCoveragePercent(coverage.financial_pit.coverage_pct)}`} />
              </div>
            ) : !ready ? <div className="mt-4 rounded-xl border border-dashed border-line bg-surface p-5 text-sm text-muted">引擎连接后将显示行情、日历、指数与估值覆盖情况。</div> : <div className="mt-4 rounded-xl border border-dashed border-line bg-surface p-5 text-sm text-muted">本地暂无覆盖数据。选择数据源和区间后，可在下方发起首次同步。</div>}
            {coverage && coverage.daily_bars.valid_stock_count === 0 && coverage.calendar.trading_sessions === 0 && <p className="mt-3 rounded-lg bg-tide-soft/60 px-3 py-2 text-xs text-ink" role="status">本机工作区尚无行情数据；可从“增量同步”开始建立本地数据。</p>}
            {coverage?.warnings.length ? <ul className="mt-4 space-y-2">{coverage.warnings.map((warning, index) => <li className="rounded-lg border border-warning/30 bg-warning-soft px-3 py-2 text-xs text-ink" key={`${warning.code}-${index}`}><strong>{warning.code}</strong> · {warning.message}</li>)}</ul> : null}
          </section>

          <section className="grid grid-cols-1 gap-5 xl:grid-cols-[min(36%,36rem)_minmax(0,1fr)]">
            <div className="rounded-2xl border border-line bg-panel p-5 shadow-card" aria-labelledby="sync-form-title">
              <div className="mb-4 flex items-center gap-2"><ArrowDownToLine size={16} strokeWidth={1.5} className="text-muted" aria-hidden="true" /><div><h2 className="text-sm font-semibold" id="sync-form-title">增量同步</h2><p className="mt-1 text-xs text-muted">任务在本机后台执行，可在顶部查看进度。</p></div></div>
              <SyncForm dateBounds={systemQuery.data?.market_date_bounds ?? null} tushareConfigured={systemQuery.data?.tushare_configured} ready={ready} syncBlocked={syncBlocked} />
            </div>

            <div className="rounded-2xl border border-line bg-panel p-5 shadow-card" aria-labelledby="sync-history-title">
              <div className="mb-3 flex items-center justify-between gap-3"><div><div className="flex items-center gap-2"><FileClock size={16} strokeWidth={1.5} className="text-muted" aria-hidden="true" /><h2 className="text-sm font-semibold" id="sync-history-title">同步运行历史</h2></div><p className="mt-1 text-xs text-muted">展开记录查看分区、写入行数、重试次数与错误信息。</p></div><button className="icon-button" type="button" aria-label="刷新同步历史" onClick={() => void syncRunsQuery.refetch()} disabled={!ready}><RefreshCw size={15} aria-hidden="true" /></button></div>
              {resumeError && <div className="mb-3"><ErrorBanner error={resumeError} /></div>}
              {syncRunsQuery.isLoading && ready ? <div className="flex min-h-36 items-center justify-center text-sm text-muted">读取同步历史…</div> : runs.length === 0 ? <div className="flex min-h-36 flex-col items-center justify-center rounded-xl border border-dashed border-line bg-surface px-4 text-center" role="status"><p className="text-sm font-semibold text-ink">还没有同步运行记录</p><p className="mt-1 max-w-sm text-xs leading-5 text-muted">完成首次本地同步后，运行与分区核验结果会显示在这里。</p></div> : (
                <div className="max-h-[clamp(440px,50vh,720px)] overflow-auto rounded-xl border border-line"><table className="w-full min-w-[680px] text-left text-xs"><thead className="sticky top-0 bg-surface text-xs text-muted"><tr><th className="px-3 py-2.5">创建时间 / 详情</th><th className="px-3 py-2.5">来源</th><th className="px-3 py-2.5">范围</th><th className="px-3 py-2.5">状态</th><th className="px-3 py-2.5 text-right">检查点</th><th className="px-3 py-2.5 text-right">操作</th></tr></thead><tbody>{runs.map((run) => {
                  const resumable = parseResumableSync(run);
                  const resumeDisabled = !ready || syncBlocked || resumingRunId !== null || (resumable?.provider === 'tushare_pro' && systemQuery.data?.tushare_configured === false);
                  return (
                    <SyncRunRow
                      key={run.id}
                      run={run}
                      selected={selectedRunId === run.id}
                      detail={selectedRunQuery.data}
                      loading={selectedRunId === run.id && selectedRunQuery.isLoading}
                      error={selectedRunId === run.id ? selectedRunQuery.error : null}
                      resumable={resumable}
                      resumeDisabled={resumeDisabled}
                      resuming={resumingRunId === run.id}
                      onResume={(request) => void resumeSyncRun(run.id, request)}
                      onPage={setCheckpointOffset}
                      onToggle={() => toggleRun(run.id)}
                    />
                  );
                })}</tbody></table></div>
              )}
            </div>
          </section>
        </section>
      )}

      {formOpen && <TradeDialog form={form} setForm={setForm} editingTrade={editingTrade} signalDate={form.signalCode === stockQuery(form.tsCode) ? form.signalDate : ''} saving={saving} error={formError} onClose={() => { setFormOpen(false); setEditingTrade(null); setFormError(null); }} onSubmit={saveTrade} />}
      {deleteTrade && <DeleteTradeDialog trade={deleteTrade} deleting={deleting} onCancel={() => setDeleteTrade(null)} onConfirm={() => void confirmDelete()} />}
    </div>
  );
}

function TradeDialog({ form, setForm, editingTrade, signalDate, saving, error, onClose, onSubmit }: {
  form: FormState;
  setForm: React.Dispatch<React.SetStateAction<FormState>>;
  editingTrade: JournalTrade | null;
  signalDate?: string;
  saving: boolean;
  error: string | null;
  onClose: () => void;
  onSubmit: (event: React.FormEvent<HTMLFormElement>) => void;
}) {
  const changeCode = (tsCode: string) => set('tsCode', tsCode);
  const set = (key: keyof FormState, value: string) => setForm((current) => ({ ...current, [key]: value }));
  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/45 p-6" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <section className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-line bg-panel p-6 shadow-panel" role="dialog" aria-modal="true" aria-labelledby="trade-dialog-title">
        <div className="flex items-start justify-between gap-4"><div><h2 className="text-lg font-semibold text-ink" id="trade-dialog-title">{editingTrade ? '编辑 / 平仓' : '记录新交易'}</h2></div><button className="button-secondary button-sm" type="button" onClick={onClose}>取消</button></div>
        {signalDate && !editingTrade && <div className="mt-4 rounded-lg bg-tide-soft/70 px-3 py-2 text-xs text-ink" role="status">来源信号日（只读）：<strong>{signalDate}</strong>。实际入场日可按成交情况调整。</div>}
        {editingTrade && <div className="mt-4 rounded-lg bg-surface px-3 py-2 text-xs text-muted">{editingTrade.ts_code} · 入场 {editingTrade.entry_date} · {editingTrade.entry_shares} 股。已保存的入场信息为只读，可编辑平仓信息与备注。</div>}
        <form className="mt-5 space-y-4" onSubmit={onSubmit}>
          <div className="grid gap-4 sm:grid-cols-3">
            <StockPicker mode="entry" value={form.tsCode} onChange={changeCode} onSelect={changeCode} disabled={Boolean(editingTrade) || saving} />
            <label className="field-label">实际入场日<input className="field-input" type="date" value={form.entryDate} onChange={(event) => set('entryDate', event.target.value)} required disabled={Boolean(editingTrade)} /></label>
            <label className="field-label">入场价格<input className="field-input" type="number" min="0.01" step="0.01" value={form.entryPrice} onChange={(event) => set('entryPrice', event.target.value)} required disabled={Boolean(editingTrade)} /></label>
            <label className="field-label">入场股数<input className="field-input" type="number" min="1" step="1" value={form.entryShares} onChange={(event) => set('entryShares', event.target.value)} required disabled={Boolean(editingTrade)} /></label>
            <label className="field-label">平仓日（可选）<input className="field-input" type="date" value={form.exitDate} min={form.entryDate || undefined} onChange={(event) => set('exitDate', event.target.value)} /></label>
            <label className="field-label">平仓价格（可选）<input className="field-input" type="number" min="0.01" step="0.01" value={form.exitPrice} onChange={(event) => set('exitPrice', event.target.value)} /></label>
            <label className="field-label">平仓股数（可选）<input className="field-input" type="number" min="1" step="1" value={form.exitShares} onChange={(event) => set('exitShares', event.target.value)} /></label>
          </div>
          <label className="field-label">备注<textarea className="field-input min-h-24 resize-y py-2" value={form.note} maxLength={1000} onChange={(event) => set('note', event.target.value)} placeholder="成交背景、复盘要点或调整说明" /></label>
          {error && <p className="rounded-lg border border-rise/30 bg-rise-soft px-3 py-2 text-xs text-rise" role="alert">{error}</p>}
          {!editingTrade && <p className="text-xs text-muted">单表不支持半平仓；平仓三项须完整填写且股数等于入场股数。分批卖出请拆单记录。</p>}
          <div className="flex justify-end gap-2 border-t border-line pt-4"><button className="button-secondary" type="button" onClick={onClose}>取消</button><button className="button-primary" type="submit" disabled={saving}>{saving ? '正在保存…' : editingTrade ? '保存更改' : '保存交易'}</button></div>
        </form>
      </section>
    </div>
  );
}

function DeleteTradeDialog({ trade, deleting, onCancel, onConfirm }: {
  trade: JournalTrade;
  deleting: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-6" role="presentation">
      <section className="w-full max-w-md rounded-2xl border border-line bg-panel p-6 shadow-panel" role="alertdialog" aria-modal="true" aria-labelledby="delete-trade-title">
        <h2 className="text-base font-semibold" id="delete-trade-title">确认删除交易记录？</h2>
        <p className="mt-2 text-sm leading-6 text-muted">将删除 {trade.ts_code} 在 {trade.entry_date} 的记录。此操作无法撤销。</p>
        <div className="mt-5 flex justify-end gap-2"><button className="button-secondary" type="button" onClick={onCancel} disabled={deleting}>取消</button><button className="rounded-xl border border-rose-700 bg-rose-700 px-4 py-2.5 text-xs font-semibold text-white hover:bg-rose-800 disabled:opacity-50" type="button" onClick={onConfirm} disabled={deleting}>{deleting ? '正在删除…' : '确认删除'}</button></div>
      </section>
    </div>
  );
}
