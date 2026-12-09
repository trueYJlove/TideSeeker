import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Activity, ArrowDownToLine, ChevronDown, ChevronRight, Database, FileClock, Plus, RefreshCw, Trash2 } from 'lucide-react';
import type { components } from '../../../shared/api-types';
import type { ApiError } from '../../../shared/ipc-contract';
import { formatDateRange, formatNullableNumber, formatPercent, changeTone } from '../../../shared/formatters';
import { ErrorBanner } from '../../components/ErrorBanner';
import { SyncForm } from '../../components/SyncForm';
import { regimeLabel } from '../../components/RegimeBadge';
import { ApiRequestError, requireApiData } from '../../lib/api-client';
import { useJobStore } from '../../lib/job-store';
import type { JournalDraft, JournalTab, StockContext } from '../../lib/navigation';

type JournalTrade = components['schemas']['JournalTradeItem'];
type Coverage = components['schemas']['DataCoverageResponse'];
type SyncRun = components['schemas']['DataSyncRunItem'];
type SyncRunDetail = components['schemas']['DataSyncRunDetailResponse'];
type TradeStatus = 'ALL' | 'OPEN' | 'CLOSED';
type FormState = {
  tsCode: string;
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
const STOCK_CODE = /^\d{6}\.(SH|SZ|BJ)$/;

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
    <div className="rounded-xl border border-line bg-white px-4 py-3">
      <div className="text-[10px] font-medium text-muted">{label}</div>
      <div className={`mt-1.5 text-lg font-semibold tabular-nums ${tone ?? 'text-ink'}`}>{value}</div>
      {note && <div className="mt-0.5 text-[10px] text-muted">{note}</div>}
    </div>
  );
}

function SyncRunRow({ run, selected, detail, loading, error, onToggle, onPage }: {
  run: SyncRun;
  selected: boolean;
  detail: SyncRunDetail | undefined;
  loading: boolean;
  error: unknown;
  onToggle: () => void;
  onPage: (offset: number) => void;
}) {
  return (
    <>
      <tr className="border-t border-line/70 hover:bg-slate-50/70">
        <td className="px-3 py-3">
          <button className="flex items-center gap-2 text-left font-semibold text-ink" type="button" onClick={onToggle} aria-expanded={selected}>
            {selected ? <ChevronDown size={15} aria-hidden="true" /> : <ChevronRight size={15} aria-hidden="true" />}
            <span>{run.created_at ?? '时间未知'}</span>
          </button>
        </td>
        <td className="whitespace-nowrap px-3 py-3">{run.provider}</td>
        <td className="whitespace-nowrap px-3 py-3 text-muted">{run.sync_scope}</td>
        <td className="px-3 py-3"><span className={`rounded-full px-2 py-1 text-[10px] font-semibold ${run.status === 'SUCCEEDED' ? 'bg-emerald-50 text-emerald-800' : run.status === 'FAILED' ? 'bg-rose-50 text-rose-800' : 'bg-amber-50 text-amber-900'}`}>{run.status}</span></td>
        <td className="px-3 py-3 text-right tabular-nums">{formatNullableNumber(run.checkpoints.done, 0)}/{formatNullableNumber(run.checkpoints.total, 0)} 完成{run.checkpoints.failed > 0 && <span className="ml-2 text-rose-800">{run.checkpoints.failed} 失败</span>}</td>
      </tr>
      {selected && (
        <tr className="border-t border-line/70 bg-slate-50/60">
          <td colSpan={5} className="px-4 py-4">
            {loading ? <p className="text-xs text-muted">读取分区明细…</p> : error ? <ErrorBanner error={toApiError(error, '无法读取同步分区明细。')} /> : detail?.checkpoints.length ? (
              <div className="overflow-x-auto rounded-lg border border-line bg-white">
                <table className="w-full text-left text-[11px]">
                  <thead className="bg-slate-50 text-muted"><tr><th className="px-3 py-2">数据分区</th><th className="px-3 py-2">状态</th><th className="px-3 py-2 text-right">写入行数</th><th className="px-3 py-2 text-right">重试</th><th className="px-3 py-2">错误信息</th></tr></thead>
                  <tbody>{detail.checkpoints.map((item) => <tr className="border-t border-line/70" key={`${item.sync_scope}-${item.partition_key}`}><td className="px-3 py-2">{item.sync_scope} · {item.partition_key}</td><td className="px-3 py-2">{item.status}</td><td className="px-3 py-2 text-right tabular-nums">{formatNullableNumber(item.rows_fetched, 0)}</td><td className="px-3 py-2 text-right tabular-nums">{formatNullableNumber(item.retry_count, 0)}</td><td className="max-w-[420px] px-3 py-2 text-muted">{item.error_message ?? '—'}</td></tr>)}</tbody>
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
  return <div className="rounded-xl border border-line bg-white p-4"><div className="text-[10px] font-semibold uppercase tracking-wide text-muted">{label}</div><div className="mt-2 text-sm font-semibold text-ink">{value}</div><div className="mt-1 text-[11px] leading-5 text-muted">{detail}</div></div>;
}

export function JournalDataCenterPage({ activeTab, onTabChange, draft, onConsumeDraft, onOpenStock }: JournalDataCenterPageProps) {
  const { engine, syncBlocked } = useJobStore();
  const ready = engine.status === 'READY';
  const queryClient = useQueryClient();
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
  const tradesQuery = useQuery({
    queryKey: ['journal-trades', tsCodeFilter, status, regime],
    queryFn: () => requireApiData(window.tideseeker.api.listJournalTrades({
      limit: 100,
      offset: 0,
      status,
      ...(tsCodeFilter.trim() ? { ts_code: tsCodeFilter.trim().toUpperCase() } : {}),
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
    const tsCode = form.tsCode.trim().toUpperCase();
    const entryPrice = positiveNumber(form.entryPrice);
    const entryShares = positiveInteger(form.entryShares);
    const exitDate = form.exitDate || null;
    const exitPrice = positiveNumber(form.exitPrice);
    const exitShares = form.exitShares ? positiveInteger(form.exitShares) : null;
    const hasAnyExit = Boolean(exitDate || form.exitPrice || form.exitShares);
    const hasAllExit = Boolean(exitDate && exitPrice !== null && exitShares !== null);

    if (!editingTrade && !STOCK_CODE.test(tsCode)) {
      setFormError('证券代码格式应为 6 位代码加交易所后缀，例如 000001.SZ。');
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
          ...(form.snapshotId !== null ? { snapshot_id: form.snapshotId } : {}),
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

  return (
    <div className="mx-auto max-w-[1680px]">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="mb-2 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-tide"><Database size={14} aria-hidden="true" />本地研究记录</div>
          <h1 className="page-title">交易复盘与数据中心</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-muted">记录人工交易、核对数据覆盖与同步历史；所有数据保存在本机工作区。</p>
        </div>
        <span className={`rounded-full px-3 py-2 text-xs font-semibold ${ready ? 'bg-emerald-50 text-emerald-800' : 'bg-amber-50 text-amber-900'}`} role="status">{ready ? '本地引擎就绪' : '等待本地引擎就绪'}</span>
      </div>

      <div className="mb-5 flex gap-2 border-b border-line" role="tablist" aria-label="交易与数据中心">
        <button className={`px-4 py-3 text-sm font-semibold transition-colors ${activeTab === 'trades' ? 'border-b-2 border-tide text-tide' : 'text-muted hover:text-ink'}`} type="button" role="tab" aria-selected={activeTab === 'trades'} onClick={() => onTabChange('trades')}>人工交易复盘</button>
        <button className={`px-4 py-3 text-sm font-semibold transition-colors ${activeTab === 'data' ? 'border-b-2 border-tide text-tide' : 'text-muted hover:text-ink'}`} type="button" role="tab" aria-selected={activeTab === 'data'} onClick={() => onTabChange('data')}>本地数据中心</button>
      </div>

      {!ready && <div className="mb-5 rounded-xl border border-dashed border-line bg-white p-5 text-sm text-muted" role="status">引擎就绪后会读取本地交易、覆盖度与同步历史。当前查询和写操作均已暂停。</div>}
      {pageError && <div className="mb-5"><ErrorBanner error={pageError} onDismiss={() => setPageError(null)} /></div>}

      {activeTab === 'trades' ? (
        <section aria-label="人工交易复盘">
          <div className="mb-4 rounded-xl border border-amber-200 bg-amber-50/80 px-4 py-3 text-xs leading-5 text-amber-950">税前毛收益，不含佣金与印花税；分批卖出请拆单录入。</div>
          <div className="mb-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <TradeMetric label="总记录 / 持仓中" value={`${summary?.total_trades ?? 0} / ${summary?.open_trades ?? 0}`} note="按当前筛选条件汇总" />
            <TradeMetric label="已平仓胜率" value={formatPercent(summary?.win_rate)} note={`${summary?.closed_trades ?? 0} 笔已平仓`} />
            <TradeMetric label="平均税前毛收益" value={formatPercent(summary?.avg_realized_return_pct)} note="按已平仓记录计算" tone={changeTone(summary?.avg_realized_return_pct ?? null)} />
            <TradeMetric label="相对模型 Top-K 平均超额" value={formatPercent(summary?.avg_excess_return_pct)} note="按有效模型基准记录计算" tone={changeTone(summary?.avg_excess_return_pct ?? null)} />
          </div>

          <section className="overflow-hidden rounded-2xl border border-line bg-white shadow-[0_8px_28px_rgba(29,45,50,0.035)]" aria-labelledby="journal-table-title">
            <div className="flex flex-wrap items-end justify-between gap-3 border-b border-line px-5 py-4">
              <div><div className="flex items-center gap-2"><Activity size={16} className="text-tide" aria-hidden="true" /><h2 className="text-sm font-semibold" id="journal-table-title">人工交易台账</h2></div><p className="mt-1 text-[11px] text-muted">点击证券代码查看个股归因与相关记录。</p></div>
              <button className="button-primary" type="button" onClick={openCreateForm} disabled={!ready}><Plus size={15} aria-hidden="true" />记录新交易</button>
            </div>
            <div className="flex flex-wrap items-end gap-3 border-b border-line bg-slate-50/60 px-5 py-4">
              <label className="field-label min-w-[170px] flex-1">证券代码<input className="field-input" value={tsCodeFilter} onChange={(event) => setTsCodeFilter(event.target.value)} placeholder="例如 000001.SZ" disabled={!ready} /></label>
              <label className="field-label min-w-[140px]">持仓状态<select className="field-input" value={status} onChange={(event) => setStatus(event.target.value as TradeStatus)} disabled={!ready}><option value="ALL">全部</option><option value="OPEN">持仓中</option><option value="CLOSED">已平仓</option></select></label>
              <label className="field-label min-w-[160px]">入场市场状态<select className="field-input" value={regime} onChange={(event) => setRegime(event.target.value)} disabled={!ready}><option value="">全部状态</option><option value="BULL_LARGE">大盘趋势</option><option value="BULL_SMALL">小盘趋势</option><option value="OSC_LARGE">大盘震荡</option><option value="OSC_SMALL">小盘震荡</option><option value="BEAR_RISK_OFF">风险防御</option></select></label>
              <button className="button-secondary" type="button" aria-label="刷新交易记录" onClick={() => void tradesQuery.refetch()} disabled={!ready}><RefreshCw size={15} aria-hidden="true" /></button>
            </div>
            {tradesQuery.error ? <div className="p-5"><ErrorBanner error={toApiError(tradesQuery.error, '无法读取交易复盘记录。')} /></div> : tradesQuery.isLoading && ready ? <div className="flex min-h-48 items-center justify-center text-sm text-muted">读取交易记录…</div> : trades.length === 0 ? (
              <div className="flex min-h-64 flex-col items-center justify-center px-6 text-center" role="status">
                <div className="flex size-12 items-center justify-center rounded-2xl bg-tide-soft text-tide"><FileClock size={21} aria-hidden="true" /></div>
                <h3 className="mt-3 text-sm font-semibold text-ink">还没有符合条件的交易记录</h3>
                <p className="mt-1 max-w-md text-xs leading-5 text-muted">可以从今日候选或个股详情带入信号，也可以手动记录一笔实际成交。</p>
                <button className="button-secondary mt-4" type="button" onClick={openCreateForm} disabled={!ready}>记录第一笔交易</button>
              </div>
            ) : (
              <div className="max-h-[620px] overflow-auto">
                <table className="min-w-[1240px] w-full text-left text-[11px]">
                  <thead className="sticky top-0 z-[1] bg-slate-50 text-[10px] uppercase tracking-wide text-muted"><tr>{['证券', '状态', '入场日 / 价格', '平仓日 / 价格', '税前毛收益', '相对 Top-K', '排名 / 入场状态', '复权', '备注', '操作'].map((label) => <th className="px-3 py-3" key={label}>{label}</th>)}</tr></thead>
                  <tbody>{trades.map((trade) => (
                    <tr className="border-t border-line/70 hover:bg-slate-50/60" key={trade.id}>
                      <td className="whitespace-nowrap px-3 py-3"><button className="font-mono font-semibold text-tide underline-offset-2 hover:underline" type="button" onClick={() => onOpenStock({ tsCode: trade.ts_code, ...(trade.snapshot_id !== null ? { snapshotId: trade.snapshot_id } : {}), tradeDate: trade.entry_date, source: 'journal', returnTo: 'journal' })}>{trade.ts_code}</button><div className="mt-1 text-[10px] text-muted">{trade.entry_shares} 股</div></td>
                      <td className="px-3 py-3"><span className={`rounded-full px-2 py-1 text-[10px] font-semibold ${trade.exit_date ? 'bg-slate-100 text-muted' : 'bg-emerald-50 text-emerald-800'}`}>{trade.exit_date ? '已平仓' : '持仓中'}</span></td>
                      <td className="whitespace-nowrap px-3 py-3 tabular-nums">{trade.entry_date}<div className="mt-1 text-muted">¥{formatNullableNumber(trade.entry_price, 2)}</div></td>
                      <td className="whitespace-nowrap px-3 py-3 tabular-nums">{trade.exit_date ?? '—'}<div className="mt-1 text-muted">{trade.exit_price === null ? '—' : `¥${formatNullableNumber(trade.exit_price, 2)}`}</div></td>
                      <td className={`whitespace-nowrap px-3 py-3 font-semibold tabular-nums ${changeTone(trade.realized_return_pct)}`}>{formatPercent(trade.realized_return_pct)}</td>
                      <td className={`whitespace-nowrap px-3 py-3 tabular-nums ${changeTone(trade.realized_return_pct !== null && trade.benchmark_topk_return_pct !== null ? trade.realized_return_pct - trade.benchmark_topk_return_pct : null)}`}>{trade.realized_return_pct !== null && trade.benchmark_topk_return_pct !== null ? formatPercent(trade.realized_return_pct - trade.benchmark_topk_return_pct) : '—'}</td>
                      <td className="whitespace-nowrap px-3 py-3">{trade.model_rank_at_entry === null ? '—' : `#${trade.model_rank_at_entry}`}<div className="mt-1 text-muted">{regimeLabel(trade.regime_at_entry)}</div></td>
                      <td className="px-3 py-3">{trade.is_adj_corrected ? <span className="rounded-md bg-emerald-50 px-2 py-1 text-[10px] font-semibold text-emerald-800">已复权修正</span> : <span className="text-muted">{trade.realized_return_source === 'UNKNOWN' ? '口径未知' : trade.realized_return_source === 'RAW' ? '裸价' : '—'}</span>}</td>
                      <td className="max-w-[180px] truncate px-3 py-3 text-muted" title={trade.note ?? undefined}>{trade.note ?? '—'}</td>
                      <td className="whitespace-nowrap px-3 py-2"><div className="flex gap-1"><button className="button-secondary !min-h-8 !px-2.5 text-[10px]" type="button" onClick={() => openEditForm(trade)} disabled={!ready}>{trade.exit_date ? '编辑' : '平仓 / 编辑'}</button><button className="icon-button !min-h-8 !min-w-8 text-rose-700" type="button" aria-label={`删除 ${trade.ts_code} 交易记录`} onClick={() => setDeleteTrade(trade)} disabled={!ready}><Trash2 size={14} aria-hidden="true" /></button></div></td>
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
          <section className="rounded-2xl border border-line bg-white p-5 shadow-[0_8px_28px_rgba(29,45,50,0.035)]" aria-labelledby="coverage-title">
            <div className="flex flex-wrap items-center justify-between gap-3"><div><div className="flex items-center gap-2"><Database size={16} className="text-tide" aria-hidden="true" /><h2 className="text-sm font-semibold" id="coverage-title">数据覆盖度</h2></div><p className="mt-1 text-[11px] text-muted">状态与覆盖信息来自本地引擎，不代表盘中实时数据。</p></div><div className="flex flex-wrap gap-2 text-[10px]">{latestRun && <span className="rounded-full bg-slate-100 px-2.5 py-1.5 text-muted">最近来源 · {latestRun.provider} · {latestRun.status}</span>}{latestRun?.pit_mode && <span className="rounded-full bg-slate-100 px-2.5 py-1.5 text-muted">PIT · {latestRun.pit_mode}</span>}{latestRun?.st_mode && <span className="rounded-full bg-slate-100 px-2.5 py-1.5 text-muted">ST · {latestRun.st_mode}</span>}{latestRun?.mv_mode && <span className="rounded-full bg-slate-100 px-2.5 py-1.5 text-muted">市值 · {latestRun.mv_mode}</span>}{systemQuery.data && <span className="rounded-full bg-slate-100 px-2.5 py-1.5 text-muted">Tushare Pro · {systemQuery.data.tushare_configured ? '已配置' : '未配置'}</span>}</div></div>
            {coverageQuery.isLoading && ready ? <div className="mt-4 flex min-h-24 items-center justify-center text-sm text-muted">读取本地数据覆盖…</div> : coverage ? (
              <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <CoverageTile label="交易日历" value={`${formatNullableNumber(coverage.calendar.trading_sessions, 0)} 个交易日`} detail={formatDateRange({ start: coverage.calendar.start, end: coverage.calendar.end })} />
                <CoverageTile label="日线行情" value={`${formatNullableNumber(coverage.daily_bars.valid_stock_count, 0)} 只标的`} detail={`${formatDateRange({ start: coverage.daily_bars.start, end: coverage.daily_bars.end })} · 覆盖 ${formatCoveragePercent(coverage.daily_bars.coverage_pct)}`} />
                <CoverageTile label="指数行情" value={`${Object.keys(coverage.index_daily).length} 个指数`} detail={`${formatNullableNumber(Object.values(coverage.index_daily).reduce((sum, item) => sum + item.covered_sessions, 0), 0)} 个已覆盖交易日`} />
                <CoverageTile label="估值日线" value={`${formatNullableNumber(coverage.valuation_daily.covered_sessions, 0)} 个交易日`} detail={`覆盖 ${formatCoveragePercent(coverage.valuation_daily.coverage_pct)}`} />
                <CoverageTile label="财报 PIT" value={`${formatNullableNumber(coverage.financial_pit.covered_sessions, 0)} 个交易日`} detail={`${coverage.financial_pit.pit_mode ?? '暂无 PIT 模式'} · 覆盖 ${formatCoveragePercent(coverage.financial_pit.coverage_pct)}`} />
              </div>
            ) : !ready ? <div className="mt-4 rounded-xl border border-dashed border-line bg-slate-50 p-5 text-sm text-muted">引擎连接后将显示行情、日历、指数与估值覆盖情况。</div> : <div className="mt-4 rounded-xl border border-dashed border-line bg-slate-50 p-5 text-sm text-muted">本地暂无覆盖数据。选择数据源和区间后，可在下方发起首次同步。</div>}
            {coverage && coverage.daily_bars.valid_stock_count === 0 && coverage.calendar.trading_sessions === 0 && <p className="mt-3 rounded-lg bg-tide-soft/60 px-3 py-2 text-xs text-ink" role="status">本机工作区尚无行情数据；可从“增量同步”开始建立本地数据。</p>}
            {coverage?.warnings.length ? <ul className="mt-4 space-y-2">{coverage.warnings.map((warning, index) => <li className="rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-950" key={`${warning.code}-${index}`}><strong>{warning.code}</strong> · {warning.message}</li>)}</ul> : null}
          </section>

          <section className="grid gap-5 xl:grid-cols-[minmax(340px,.8fr)_minmax(560px,1.2fr)]">
            <div className="rounded-2xl border border-line bg-white p-5 shadow-[0_8px_28px_rgba(29,45,50,0.035)]" aria-labelledby="sync-form-title">
              <div className="mb-4 flex items-center gap-2"><ArrowDownToLine size={16} className="text-tide" aria-hidden="true" /><div><h2 className="text-sm font-semibold" id="sync-form-title">增量同步</h2><p className="mt-1 text-[11px] text-muted">任务在本机后台执行，可在顶部查看进度。</p></div></div>
              <SyncForm dateBounds={systemQuery.data?.market_date_bounds ?? null} tushareConfigured={systemQuery.data?.tushare_configured} ready={ready} syncBlocked={syncBlocked} />
            </div>

            <div className="rounded-2xl border border-line bg-white p-5 shadow-[0_8px_28px_rgba(29,45,50,0.035)]" aria-labelledby="sync-history-title">
              <div className="mb-3 flex items-center justify-between gap-3"><div><div className="flex items-center gap-2"><FileClock size={16} className="text-tide" aria-hidden="true" /><h2 className="text-sm font-semibold" id="sync-history-title">同步运行历史</h2></div><p className="mt-1 text-[11px] text-muted">展开记录查看分区、写入行数、重试次数与错误信息。</p></div><button className="icon-button" type="button" aria-label="刷新同步历史" onClick={() => void syncRunsQuery.refetch()} disabled={!ready}><RefreshCw size={15} aria-hidden="true" /></button></div>
              {syncRunsQuery.isLoading && ready ? <div className="flex min-h-36 items-center justify-center text-sm text-muted">读取同步历史…</div> : runs.length === 0 ? <div className="flex min-h-36 flex-col items-center justify-center rounded-xl border border-dashed border-line bg-slate-50 px-4 text-center" role="status"><p className="text-sm font-semibold text-ink">还没有同步运行记录</p><p className="mt-1 max-w-sm text-xs leading-5 text-muted">完成首次本地同步后，运行与分区核验结果会显示在这里。</p></div> : (
                <div className="max-h-[440px] overflow-auto rounded-xl border border-line"><table className="w-full min-w-[600px] text-left text-[11px]"><thead className="sticky top-0 bg-slate-50 text-[10px] text-muted"><tr><th className="px-3 py-2.5">创建时间 / 详情</th><th className="px-3 py-2.5">来源</th><th className="px-3 py-2.5">范围</th><th className="px-3 py-2.5">状态</th><th className="px-3 py-2.5 text-right">检查点</th></tr></thead><tbody>{runs.map((run) => <SyncRunRow key={run.id} run={run} selected={selectedRunId === run.id} detail={selectedRunQuery.data} loading={selectedRunId === run.id && selectedRunQuery.isLoading} error={selectedRunId === run.id ? selectedRunQuery.error : null} onPage={setCheckpointOffset} onToggle={() => toggleRun(run.id)} />)}</tbody></table></div>
              )}
            </div>
          </section>
        </section>
      )}

      {formOpen && <TradeDialog form={form} setForm={setForm} editingTrade={editingTrade} signalDate={form.signalDate} saving={saving} error={formError} onClose={() => { setFormOpen(false); setEditingTrade(null); setFormError(null); }} onSubmit={saveTrade} />}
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
  const set = (key: keyof FormState, value: string) => setForm((current) => ({ ...current, [key]: value }));
  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/35 p-5 backdrop-blur-[2px]" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <section className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-3xl border border-white/70 bg-white p-6 shadow-2xl" role="dialog" aria-modal="true" aria-labelledby="trade-dialog-title">
        <div className="flex items-start justify-between gap-4"><div><p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-tide">人工交易记录</p><h2 className="mt-1 text-xl font-semibold" id="trade-dialog-title">{editingTrade ? '编辑 / 平仓' : '记录新交易'}</h2></div><button className="button-secondary !min-h-9 !px-3" type="button" onClick={onClose}>取消</button></div>
        {signalDate && !editingTrade && <div className="mt-4 rounded-lg bg-tide-soft/70 px-3 py-2 text-xs text-ink" role="status">来源信号日（只读）：<strong>{signalDate}</strong>。实际入场日可按成交情况调整。</div>}
        {editingTrade && <div className="mt-4 rounded-lg bg-slate-50 px-3 py-2 text-xs text-muted">{editingTrade.ts_code} · 入场 {editingTrade.entry_date} · {editingTrade.entry_shares} 股。已保存的入场信息为只读，可编辑平仓信息与备注。</div>}
        <form className="mt-5 space-y-4" onSubmit={onSubmit}>
          <div className="grid gap-4 sm:grid-cols-3">
            <label className="field-label sm:col-span-1">证券代码<input className="field-input font-mono" value={form.tsCode} onChange={(event) => set('tsCode', event.target.value)} placeholder="000001.SZ" required disabled={Boolean(editingTrade)} /></label>
            <label className="field-label">实际入场日<input className="field-input" type="date" value={form.entryDate} onChange={(event) => set('entryDate', event.target.value)} required disabled={Boolean(editingTrade)} /></label>
            <label className="field-label">入场价格<input className="field-input" type="number" min="0.01" step="0.01" value={form.entryPrice} onChange={(event) => set('entryPrice', event.target.value)} required disabled={Boolean(editingTrade)} /></label>
            <label className="field-label">入场股数<input className="field-input" type="number" min="1" step="1" value={form.entryShares} onChange={(event) => set('entryShares', event.target.value)} required disabled={Boolean(editingTrade)} /></label>
            <label className="field-label">平仓日（可选）<input className="field-input" type="date" value={form.exitDate} min={form.entryDate || undefined} onChange={(event) => set('exitDate', event.target.value)} /></label>
            <label className="field-label">平仓价格（可选）<input className="field-input" type="number" min="0.01" step="0.01" value={form.exitPrice} onChange={(event) => set('exitPrice', event.target.value)} /></label>
            <label className="field-label">平仓股数（可选）<input className="field-input" type="number" min="1" step="1" value={form.exitShares} onChange={(event) => set('exitShares', event.target.value)} /></label>
          </div>
          <label className="field-label">备注<textarea className="field-input min-h-24 resize-y py-2" value={form.note} maxLength={1000} onChange={(event) => set('note', event.target.value)} placeholder="成交背景、复盘要点或调整说明" /></label>
          {error && <p className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-900" role="alert">{error}</p>}
          {!editingTrade && <p className="text-[11px] text-muted">单表不支持半平仓；平仓三项须完整填写且股数等于入场股数。分批卖出请拆单记录。</p>}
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
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/35 p-5" role="presentation">
      <section className="w-full max-w-md rounded-2xl border border-line bg-white p-6 shadow-2xl" role="alertdialog" aria-modal="true" aria-labelledby="delete-trade-title">
        <h2 className="text-base font-semibold" id="delete-trade-title">确认删除交易记录？</h2>
        <p className="mt-2 text-sm leading-6 text-muted">将删除 {trade.ts_code} 在 {trade.entry_date} 的记录。此操作无法撤销。</p>
        <div className="mt-5 flex justify-end gap-2"><button className="button-secondary" type="button" onClick={onCancel} disabled={deleting}>取消</button><button className="rounded-xl border border-rose-700 bg-rose-700 px-4 py-2.5 text-xs font-semibold text-white hover:bg-rose-800 disabled:opacity-50" type="button" onClick={onConfirm} disabled={deleting}>{deleting ? '正在删除…' : '确认删除'}</button></div>
      </section>
    </div>
  );
}
