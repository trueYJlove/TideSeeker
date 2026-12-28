import { useEffect, useRef, useState } from 'react';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowDownToLine, Database, FileClock, Plus, RefreshCw, Trash2 } from 'lucide-react';
import type { components } from '../../../shared/api-types';
import type { ApiError } from '../../../shared/ipc-contract';
import { formatDateRange, formatFixedNumber, formatFixedPercent, formatNullableNumber, changeTone } from '../../../shared/formatters';
import { syncRunStatusLabel } from '../../../shared/labels';
import { FormDialog } from '../../components/FormDialog';
import { HistoryPager } from '../../components/HistoryPager';
import { StockPicker } from '../../components/StockPicker';
import { STOCK_CODE, stockQuery } from '../../lib/stock-search';
import { ErrorBanner } from '../../components/ErrorBanner';
import { useConfirmation } from '../../components/ConfirmationDialog';
import { AccountsPanel } from './AccountsPanel';
import { DailyRecords } from './DailyRecords';
import { PerformancePanel } from './PerformancePanel';
import { SyncHistory } from './SyncHistory';
import { WorkspaceTools } from './WorkspaceTools';
import { SyncForm } from '../../components/SyncForm';
import { regimeLabel } from '../../components/RegimeBadge';
import { ApiRequestError, requireApiData, requireDeletion } from '../../lib/api-client';
import { useJobStore } from '../../lib/job-store';
import type { AccountFocusIntent, JournalDraft, JournalTab, StockContext } from '../../lib/navigation';

const TRADE_LIMIT = 100;
const EMPTY_STRATEGIES: components['schemas']['StrategyMetadata'][] = [];
const EMPTY_ACCOUNTS: components['schemas']['TradingAccountSummary'][] = [];
const CAP_WRITE_LABELS: Record<string, string> = {
  NATIVE: '数据源直接提供',
  DERIVED_PE_TTM: '按 PE 推算',
  RETAINED: '沿用同日旧值',
  MIXED: '多种来源',
  UNKNOWN: '来源未核实',
};

type JournalTrade = components['schemas']['JournalTradeItem'];
type Coverage = components['schemas']['DataCoverageResponse'];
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
  accountId: string;
  signalDate: string;
};

interface JournalDataCenterPageProps {
  activeTab: JournalTab;
  onTabChange: (tab: JournalTab) => void;
  draft: JournalDraft | null;
  onConsumeDraft: () => void;
  accountFocus?: AccountFocusIntent | null;
  onConsumeAccountFocus?: () => void;
  onOpenStock: (context: StockContext) => void;
  onCompareBacktest?: (preset: { strategyId: string; startDate?: string; endDate?: string; initialCash?: number }) => void;
}

const EMPTY_FORM: FormState = {
  tsCode: '', entryDate: '', entryPrice: '', entryShares: '', exitDate: '', exitPrice: '',
  exitShares: '', note: '', snapshotId: null, accountId: '', signalDate: '',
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

const coverageLabels: Record<string, string> = {
  MARKET_CAP_UNAVAILABLE: '当前行情缺少市值数据，依赖市值的筛选条件或因子可能无法计算。',
  FINANCIAL_DATA_SPARSE: '财报（PIT）生效日覆盖不足 10% 的交易日。此处统计新增生效日期，不是财务因子的可用天数。',
};

function formatCoveragePercent(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) ? formatNullableNumber(value) + '%' : '—';
}

const indexNames: Record<string, string> = {
  '000300.SH': '沪深 300', '000852.SH': '中证 1000', '000985.CSI': '中证全指',
};

function IndexCoverageTile({ series }: { series: Coverage['index_daily'] }) {
  const indices = Object.entries(series);
  const loaded = indices.filter(([, item]) => item.covered_sessions > 0).length;
  // The same session can occur in every series. Aggregation by sum would
  // triple-count those dates; the summary cannot reconstruct a date union.
  return <CoverageTile label="指数行情" value={indices.length ? `${loaded} / ${indices.length} 个指数有记录` : '暂无指数记录'}
    detail={indices.map(([code, item]) => `${indexNames[code] ?? code}：${item.covered_sessions} 日`).join(' · ')} />;
}

function CoverageTile({ label, value, detail }: { label: string; value: string; detail: string }) {
  return <div className="kpi-cell"><div className="text-xs font-medium text-muted">{label}</div><div className="mt-1.5 text-base font-semibold tabular-nums text-ink">{value}</div><div className="mt-1 text-xs leading-5 text-muted">{detail}</div></div>;
}

export function JournalDataCenterPage({ activeTab, onTabChange, draft, onConsumeDraft, accountFocus, onConsumeAccountFocus, onOpenStock, onCompareBacktest }: JournalDataCenterPageProps) {
  const { engine, syncBlocked } = useJobStore();
  const ready = engine.status === 'READY';
  const queryClient = useQueryClient();
  const [dailyOpen, setDailyOpen] = useState(false);
  const [tradeOffset, setTradeOffset] = useState(0);
  const [filterInput, setFilterInput] = useState('');
  const [tsCodeFilter, setTsCodeFilter] = useState('');
  const [strategyFilter, setStrategyFilter] = useState('');
  const [selectedAccountId, setSelectedAccountId] = useState<number | null>(null);
  const userChoseAllRef = useRef(false);
  const [status, setStatus] = useState<TradeStatus>('ALL');
  const [regime, setRegime] = useState('');
  const [formOpen, setFormOpen] = useState(false);
  const [editingTrade, setEditingTrade] = useState<JournalTrade | null>(null);
  const [editingFromPosition, setEditingFromPosition] = useState(false);
  const { confirmation, requestConfirmation } = useConfirmation();
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const [pageError, setPageError] = useState<ApiError | null>(null);
  const [saving, setSaving] = useState(false);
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
    if (code !== tsCodeFilter && (!code || STOCK_CODE.test(code))) {
      setTradeOffset(0);
      setTsCodeFilter(code);
    }
  };
  const strategiesQuery = useQuery({
    queryKey: ['strategies'],
    queryFn: () => requireApiData(window.tideseeker.api.listStrategies()),
    enabled: ready && activeTab === 'trades' && typeof window.tideseeker?.api?.listStrategies === 'function',
    retry: false,
  });
  const accountsQuery = useQuery({
    queryKey: ['trading-accounts'],
    queryFn: () => requireApiData(window.tideseeker.api.listTradingAccounts()),
    enabled: ready && activeTab === 'trades' && typeof window.tideseeker?.api?.listTradingAccounts === 'function',
    retry: false,
  });
  const accounts = accountsQuery.data?.items ?? EMPTY_ACCOUNTS;
  const selectedAccount = selectedAccountId !== null ? accounts.find((a) => a.id === selectedAccountId) ?? null : null;

  useEffect(() => {
    if (!accounts.length) {
      if (selectedAccountId !== null) setSelectedAccountId(null);
      return;
    }
    if (selectedAccountId !== null && accounts.some((a) => a.id === selectedAccountId)) return;
    if (userChoseAllRef.current && selectedAccountId === null) return;
    const defaultAcc = accounts.find((a) => a.is_default) ?? accounts[0]!;
    setSelectedAccountId(defaultAcc.id);
  }, [accounts, selectedAccountId]);

  const tradesQuery = useQuery({
    queryKey: ['journal-trades', selectedAccountId, tsCodeFilter, strategyFilter, status, regime, tradeOffset],
    queryFn: () => requireApiData(window.tideseeker.api.listJournalTrades({
      limit: TRADE_LIMIT,
      offset: tradeOffset,
      status,
      ...(selectedAccountId !== null ? { account_id: selectedAccountId } : {}),
      ...(tsCodeFilter ? { ts_code: tsCodeFilter } : {}),
      ...(strategyFilter && selectedAccountId === null ? { strategy_id: strategyFilter } : {}),
      ...(regime ? { regime } : {}),
    })),
    enabled: ready && activeTab === 'trades',
    placeholderData: keepPreviousData,
    retry: false,
  });
  useEffect(() => {
    if (!draft || consumedDraftRef.current === draft) return;
    consumedDraftRef.current = draft;
    setEditingTrade(null);
    setEditingFromPosition(false);
    setForm({
      ...EMPTY_FORM,
      tsCode: draft.tsCode,
      signalCode: draft.tsCode,
      entryDate: draft.signalDate ?? '',
      entryPrice: typeof draft.entryPrice === 'number' && Number.isFinite(draft.entryPrice) && draft.entryPrice > 0 ? String(draft.entryPrice) : '',
      entryShares: typeof draft.entryShares === 'number' && Number.isSafeInteger(draft.entryShares) && draft.entryShares > 0 ? String(draft.entryShares) : '',
      snapshotId: draft.snapshotId ?? null,
      accountId: draft.accountId ? String(draft.accountId) : (selectedAccountId !== null ? String(selectedAccountId) : ''),
      signalDate: draft.signalDate ?? '',
    });
    setFormError(null);
    setFormOpen(true);
    onConsumeDraft();
  }, [draft, onConsumeDraft, selectedAccountId]);

  const tradeTotal = tradesQuery.data?.total;
  useEffect(() => {
    if (tradeTotal === undefined || tradesQuery.isFetching || tradesQuery.isError) return;
    // Removing or closing the last matching trade can make this page disappear.
    const last = Math.max(0, Math.ceil(tradeTotal / TRADE_LIMIT) - 1) * TRADE_LIMIT;
    if (tradeOffset > last) setTradeOffset(last);
  }, [tradeTotal, tradeOffset, tradesQuery.isFetching, tradesQuery.isError]);

  const trades = tradesQuery.data?.items ?? [];
  const coverage: Coverage | undefined = coverageQuery.data;
  const latestRun = coverage?.latest_sync;

  const openCreateForm = () => {
    setEditingTrade(null);
    setEditingFromPosition(false);
    setForm({
      ...EMPTY_FORM,
      entryDate: today(),
      accountId: selectedAccountId !== null ? String(selectedAccountId) : '',
    });
    setFormError(null);
    setFormOpen(true);
  };
  const openEditForm = (trade: JournalTrade) => {
    setEditingTrade(trade);
    setEditingFromPosition(false);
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
      accountId: trade.account_id ? String(trade.account_id) : '',
      signalDate: '',
    });
    setFormError(null);
    setFormOpen(true);
  };

  const invalidateTrades = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['trading-accounts'] }),
      queryClient.invalidateQueries({ queryKey: ['journal-trades'] }),
      queryClient.invalidateQueries({ queryKey: ['journal-performance'] }),
      queryClient.invalidateQueries({ queryKey: ['stock-attribution'] }),
      queryClient.invalidateQueries({ queryKey: ['screening-snapshot'] }),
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
    const isOpenEdit = Boolean(editingTrade && !editingTrade.exit_date);
    if (hasAllExit && exitShares !== null) {
      if (isOpenEdit) {
        if (exitShares > entryShares) {
          setFormError('平仓股数不能超过当前持仓股数。');
          return;
        }
      } else if (exitShares !== entryShares) {
        setFormError('单表不支持半平仓；平仓股数必须等于入场股数。分批卖出请拆单记录。');
        return;
      }
    }
    if (form.note.length > 2000) {
      setFormError('备注不能超过 2000 字。');
      return;
    }

    const parsedAccountId = form.accountId ? positiveInteger(form.accountId) : null;
    setSaving(true);
    try {
      if (editingTrade) {
        if (isOpenEdit && hasAllExit && exitDate && exitPrice !== null && exitShares !== null && exitShares < entryShares) {
          await requireApiData(window.tideseeker.api.partialCloseJournalTrade(editingTrade.id, {
            exit_date: exitDate,
            exit_price: exitPrice,
            exit_shares: exitShares,
            note: form.note.trim() || null,
          }));
        } else {
          const trimmedNote = form.note.trim();
          await requireApiData(window.tideseeker.api.updateJournalTrade(editingTrade.id, {
            exit_date: exitDate,
            exit_price: hasAllExit ? exitPrice : null,
            exit_shares: hasAllExit ? exitShares : null,
            ...(parsedAccountId !== null || editingTrade.account_id ? { account_id: parsedAccountId } : {}),
            ...(!editingFromPosition || trimmedNote.length > 0 ? { note: trimmedNote || null } : {}),
          }));
        }
      } else {
        await requireApiData(window.tideseeker.api.createJournalTrade({
          ts_code: tsCode,
          entry_date: form.entryDate,
          entry_price: entryPrice,
          entry_shares: entryShares,
          ...(hasAllExit ? { exit_date: exitDate, exit_price: exitPrice, exit_shares: exitShares } : {}),
          ...(form.snapshotId !== null && form.signalCode === tsCode ? { snapshot_id: form.snapshotId } : {}),
          ...(parsedAccountId !== null ? { account_id: parsedAccountId } : {}),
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

  const requestDeleteTrade = (trade: JournalTrade) => {
    if (!ready) return;
    requestConfirmation({
      title: '确认删除交易记录？',
      subject: `${trade.ts_code} · ${trade.entry_date}`,
      description: '将永久删除这条人工交易记录，无法撤销。',
      confirmLabel: '确认删除',
      destructive: true,
      onConfirm: async () => {
        setPageError(null);
        try {
          await requireDeletion(trade.id, window.tideseeker.api.deleteJournalTrade(trade.id));
          await invalidateTrades();
        } catch (error) {
          setPageError(toApiError(error, '删除交易记录失败，请稍后重试。'));
        }
      },
    });
  };

  return (
    <div>
      {confirmation}
      <div className="mb-5 flex flex-wrap items-baseline gap-x-4 gap-y-2">
        <h1 className="page-title">交易复盘与数据中心</h1>
        <p className="max-w-3xl text-sm leading-6 text-muted">记录人工交易、核对数据覆盖与同步历史；所有数据保存在本机工作区。</p>
        {activeTab === 'data' && <WorkspaceTools ready={ready} />}
      </div>

      <div className="tab-bar mb-5" role="tablist" aria-label="交易与数据中心">
        <button className={`tab-item ${activeTab === 'trades' ? 'tab-item-active' : ''}`} type="button" role="tab" aria-selected={activeTab === 'trades'} onClick={() => onTabChange('trades')}>人工交易复盘</button>
        <button className={`tab-item ${activeTab === 'data' ? 'tab-item-active' : ''}`} type="button" role="tab" aria-selected={activeTab === 'data'} onClick={() => onTabChange('data')}>本地数据中心</button>
      </div>

      {!ready && <div className="panel-surface mb-5 border-dashed p-5 text-sm text-muted" role="status">引擎就绪后会读取本地交易、覆盖度与同步历史。当前查询和写操作均已暂停。</div>}
      {pageError && <div className="mb-5"><ErrorBanner error={pageError} onDismiss={() => setPageError(null)} /></div>}

      {activeTab === 'trades' ? (
        <section aria-label="人工交易复盘">
          <AccountsPanel
            ready={ready}
            accounts={accounts}
            loading={accountsQuery.isLoading && ready}
            errorMessage={accountsQuery.error ? (toApiError(accountsQuery.error, '无法读取实盘账户列表。')?.message ?? null) : null}
            strategies={strategiesQuery.data?.items ?? EMPTY_STRATEGIES}
            selectedAccountId={selectedAccountId}
            onSelectAccount={(id) => {
              userChoseAllRef.current = id === null;
              setTradeOffset(0);
              setSelectedAccountId(id);
            }}
            unassignedCount={accountsQuery.data?.unassigned_trades_count ?? 0}
            unassignedOpenCount={accountsQuery.data?.unassigned_open_trades_count ?? 0}
            accountFocus={accountFocus ?? null}
            {...(onConsumeAccountFocus ? { onConsumeAccountFocus } : {})}
          />
          <PerformancePanel
            ready={ready}
            selectedAccount={selectedAccount}
            strategyId={strategyFilter}
            onStrategyChange={(value) => { setTradeOffset(0); setStrategyFilter(value); }}
            strategies={strategiesQuery.data?.items ?? EMPTY_STRATEGIES}
            tradesTotal={tradeTotal ?? trades.length}
            onOpenStock={onOpenStock}
            onClosePosition={(pos) => {
              const found = trades.find((t) => t.id === pos.trade_id);
              if (found) {
                openEditForm(found);
              } else {
                setEditingFromPosition(true);
                setEditingTrade({
                  id: pos.trade_id,
                  ts_code: pos.ts_code,
                  entry_date: pos.entry_date,
                  entry_price: pos.entry_price,
                  entry_shares: pos.entry_shares,
                  exit_date: null,
                  exit_price: null,
                  exit_shares: null,
                  model_rank_at_entry: null,
                  regime_at_entry: null,
                  realized_return_pct: null,
                  benchmark_topk_return_pct: null,
                  snapshot_id: null,
                  note: null,
                  created_at: null,
                  updated_at: null,
                  is_adj_corrected: false,
                  realized_return_source: 'PENDING',
                  benchmark_source: 'AUTO',
                });
                setForm({
                  ...EMPTY_FORM,
                  tsCode: pos.ts_code,
                  entryDate: pos.entry_date,
                  entryPrice: String(pos.entry_price),
                  entryShares: String(pos.entry_shares),
                  exitPrice: String(pos.current_close),
                  exitShares: String(pos.entry_shares),
                });
                setFormError(null);
                setFormOpen(true);
              }
            }}
            {...(onCompareBacktest ? { onCompareBacktest } : {})}
            tradesTabContent={(
              <div>
                <div className="flex flex-wrap items-end justify-between gap-3 border-b border-line bg-surface/30 px-5 py-3">
                  <div className="flex flex-wrap items-end gap-3">
                    <StockPicker mode="filter" value={filterInput} onChange={changeFilter} onSelect={changeFilter} disabled={!ready} />
                    <label className="field-label min-w-[120px]">持仓状态<select className="field-input !min-h-9" value={status} onChange={(event) => { setTradeOffset(0); setStatus(event.target.value as TradeStatus); }} disabled={!ready}><option value="ALL">全部</option><option value="OPEN">持仓中</option><option value="CLOSED">已平仓</option></select></label>
                    <label className="field-label min-w-[140px]">入场市场状态<select className="field-input !min-h-9" value={regime} onChange={(event) => { setTradeOffset(0); setRegime(event.target.value); }} disabled={!ready}><option value="">全部状态</option><option value="BULL_LARGE">大盘趋势</option><option value="BULL_SMALL">小盘趋势</option><option value="OSC_LARGE">大盘震荡</option><option value="OSC_SMALL">小盘震荡</option><option value="BEAR_RISK_OFF">风险防御</option></select></label>
                    <button className="button-secondary !min-h-9" type="button" aria-label="刷新交易记录" onClick={() => void tradesQuery.refetch()} disabled={!ready}><RefreshCw size={15} aria-hidden="true" /></button>
                    <HistoryPager label="交易" offset={tradeOffset} total={tradeTotal} limit={TRADE_LIMIT}
                      busy={!ready || tradesQuery.isFetching} onChange={setTradeOffset} />
                  </div>
                  <button className="button-primary" type="button" onClick={openCreateForm} disabled={!ready}><Plus size={15} aria-hidden="true" />记录新交易</button>
                </div>
                {stockQuery(filterInput) !== tsCodeFilter && (
                  <p className="px-5 pt-3 text-xs text-muted" role="status">当前显示：{tsCodeFilter || '全部证券'}。选择候选后应用新筛选。</p>
                )}
                {tradesQuery.error ? <div className="p-5"><ErrorBanner error={toApiError(tradesQuery.error, '无法读取交易复盘记录。')} /></div> : tradesQuery.isLoading && ready ? <div className="flex min-h-40 items-center justify-center text-sm text-muted">读取交易记录…</div> : trades.length === 0 ? (
                  <div className="flex min-h-52 flex-col items-center justify-center px-6 text-center" role="status">
                    <div className="flex size-11 items-center justify-center rounded-2xl bg-tide-soft text-tide-ink"><FileClock size={20} aria-hidden="true" /></div>
                    <h3 className="mt-3 text-sm font-semibold text-ink">还没有符合条件的交易记录</h3>
                    <p className="mt-1 max-w-md text-xs leading-5 text-muted">可以从今日候选或个股详情带入信号，也可以手动记录一笔实际成交。</p>
                    <button className="button-secondary mt-4" type="button" onClick={openCreateForm} disabled={!ready}>记录第一笔交易</button>
                  </div>
                ) : (
                  <div className={`workspace-table overflow-auto transition-opacity duration-150 ${tradesQuery.isPlaceholderData ? 'opacity-80' : 'opacity-100'}`}>
                    <table className="min-w-[820px] w-full text-left text-xs">
                      <thead className="sticky top-0 z-[1] bg-surface text-xs font-medium text-muted"><tr>{(['证券', '入场日 / 价格', '平仓日 / 价格', '税前毛收益', '相对 Top-K', '排名 / 入场状态', '备注', '操作'] as const).map((label, index) => <th className={`px-3 py-2.5 ${index >= 1 && index <= 4 ? 'text-right' : ''}`} key={label}>{label}</th>)}</tr></thead>
                      <tbody>{trades.map((trade) => (
                        <tr className="border-t border-line/70 hover:bg-surface" key={trade.id}>
                          <td className="whitespace-nowrap px-3 py-2.5">
                            <div className="flex items-center gap-2">
                              <button className="font-mono font-semibold text-tide-ink underline-offset-2 hover:underline" type="button" onClick={() => onOpenStock({ tsCode: trade.ts_code, ...(trade.snapshot_id !== null ? { snapshotId: trade.snapshot_id } : {}), tradeDate: trade.entry_date, source: 'journal', returnTo: 'journal' })}>{trade.ts_code}</button>
                              {trade.name && <span className="text-ink">{trade.name}</span>}
                              <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${trade.exit_date ? 'bg-surface-raised text-muted' : 'bg-status-ok-soft text-status-ok'}`}>{trade.exit_date ? '已平仓' : '持仓中'}</span>
                            </div>
                            <div className="mt-0.5 text-xs tabular-nums text-muted">
                              {formatNullableNumber(trade.entry_shares, 0)} 股
                              {trade.strategy_id ? ` · ${trade.strategy_id}` : ''}
                              {selectedAccountId === null && trade.account_name ? ` · ${trade.account_name}` : ''}
                            </div>
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5 text-right tabular-nums">{trade.entry_date}<div className="mt-0.5 text-muted">¥{formatFixedNumber(trade.entry_price, 2)}</div></td>
                          <td className="whitespace-nowrap px-3 py-2.5 text-right tabular-nums">{trade.exit_date ?? '—'}<div className="mt-0.5 text-muted">{trade.exit_price === null ? '—' : `¥${formatFixedNumber(trade.exit_price, 2)}`}</div></td>
                          <td className="whitespace-nowrap px-3 py-2.5 text-right tabular-nums">
                            <div className={`font-semibold ${changeTone(trade.realized_return_pct)}`}>{formatFixedPercent(trade.realized_return_pct)}</div>
                            <div className="mt-0.5 text-xs">
                              {trade.is_adj_corrected ? (
                                <span className="font-semibold text-status-ok">已复权修正</span>
                              ) : (
                                <span className="text-muted">{trade.realized_return_source === 'UNKNOWN' ? '口径未知' : trade.realized_return_source === 'RAW' ? '裸价' : '—'}</span>
                              )}
                            </div>
                          </td>
                          <td className={`whitespace-nowrap px-3 py-2.5 text-right tabular-nums ${changeTone(trade.realized_return_pct !== null && trade.benchmark_topk_return_pct !== null ? trade.realized_return_pct - trade.benchmark_topk_return_pct : null)}`}>{trade.realized_return_pct !== null && trade.benchmark_topk_return_pct !== null ? formatFixedPercent(trade.realized_return_pct - trade.benchmark_topk_return_pct) : '—'}</td>
                          <td className="whitespace-nowrap px-3 py-2.5 tabular-nums">{trade.model_rank_at_entry === null ? '—' : `#${trade.model_rank_at_entry}`}<div className="mt-0.5 text-muted">{regimeLabel(trade.regime_at_entry)}</div></td>
                          <td className="max-w-[160px] truncate px-3 py-2.5 text-muted" title={trade.note ?? undefined}>{trade.note ?? '—'}</td>
                          <td className="whitespace-nowrap px-3 py-2"><div className="flex gap-1"><button className="button-secondary button-sm" type="button" onClick={() => openEditForm(trade)} disabled={!ready}>{trade.exit_date ? '编辑' : '平仓 / 编辑'}</button><button className="icon-button !min-h-8 !min-w-8 text-status-danger" type="button" aria-label={`删除 ${trade.ts_code} 交易记录`} onClick={() => requestDeleteTrade(trade)} disabled={!ready}><Trash2 size={14} aria-hidden="true" /></button></div></td>
                        </tr>
                      ))}</tbody>
                    </table>
                  </div>
                )}
              </div>
            )}
          />
        </section>
      ) : (
        <section className="space-y-5" aria-label="本地数据中心">
          {(coverageQuery.error || systemQuery.error) && <ErrorBanner error={toApiError(coverageQuery.error ?? systemQuery.error, '无法读取本地数据中心信息。')} />}
          <section className="panel-surface overflow-hidden" aria-labelledby="coverage-title">
            <div className="panel-header">
              <div>
                <div className="flex items-center gap-2">
                  <Database size={16} strokeWidth={1.6} className="text-muted" aria-hidden="true" />
                  <h2 className="text-base font-semibold text-ink" id="coverage-title">数据覆盖度</h2>
                </div>
                <p className="mt-0.5 text-xs text-muted">本地日历中，任一标的有记录即计作当日覆盖，不代表全部个股数据齐全。</p>
              </div>
              <div className="meta-row">
                {latestRun && <span>最近来源 · {latestRun.provider} · {syncRunStatusLabel(latestRun.status)}</span>}
                {latestRun?.pit_mode && <span>PIT · {latestRun.pit_mode}</span>}
                {latestRun?.st_mode && <span>ST · {latestRun.st_mode}</span>}
                {latestRun?.mv_mode && (
                  <span
                    title="仅说明最近一次成功同步写入的非空市值。沿用值不是本次数据源提供，可能包含估算值或来源未核实的旧记录。">
                    本次市值 · {CAP_WRITE_LABELS[latestRun.mv_mode] ?? '来源未核实'}
                  </span>
                )}
                {systemQuery.data && <span>Tushare Pro · {systemQuery.data.tushare_configured ? '已配置' : '未配置'}</span>}
              </div>
            </div>
            {coverageQuery.isLoading && ready ? <div className="flex min-h-24 items-center justify-center p-5 text-sm text-muted">读取本地数据覆盖…</div> : coverage ? (
              <div className="grid gap-px bg-line sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
                <CoverageTile label="交易日历" value={`${formatNullableNumber(coverage.calendar.trading_sessions, 0)} 个交易日`} detail={formatDateRange({ start: coverage.calendar.start, end: coverage.calendar.end })} />
                <button type="button" aria-expanded={dailyOpen} aria-controls={dailyOpen ? 'daily-records' : undefined}
                  onClick={() => setDailyOpen((value) => !value)}
                  className={`kpi-cell flex flex-col text-left transition-colors hover:bg-surface ${dailyOpen ? '!bg-tide-soft/55' : ''}`}>
                  <span className="flex w-full flex-wrap justify-between gap-1 text-xs font-medium text-muted">
                    日线行情<span className="font-semibold text-tide-ink">{dailyOpen ? '收起明细' : '查看明细'}</span>
                  </span>
                  <span className="mt-1.5 block text-base font-semibold tabular-nums text-ink">{formatNullableNumber(coverage.daily_bars.valid_stock_count, 0)} 只标的</span>
                  <span className="mt-1 block text-xs leading-5 tabular-nums text-muted">{formatDateRange(coverage.daily_bars)} · 覆盖 {formatCoveragePercent(coverage.daily_bars.coverage_pct)}</span>
                </button>
                <IndexCoverageTile series={coverage.index_daily} />
                <CoverageTile label="估值日线" value={`${formatNullableNumber(coverage.valuation_daily.covered_sessions, 0)} 个交易日`} detail={`覆盖 ${formatCoveragePercent(coverage.valuation_daily.coverage_pct)}`} />
                <CoverageTile label="财报 PIT" value={`${formatNullableNumber(coverage.financial_pit.covered_sessions, 0)} 个生效日`} detail={`${coverage.financial_pit.pit_mode ?? '暂无 PIT 模式'} · 覆盖 ${formatCoveragePercent(coverage.financial_pit.coverage_pct)}`} />
              </div>
            ) : !ready ? <div className="p-5 text-sm text-muted">引擎连接后将显示行情、日历、指数与估值覆盖情况。</div> : <div className="p-5 text-sm text-muted">本地暂无覆盖数据。选择数据源和区间后，可在下方发起首次同步。</div>}
            {dailyOpen && coverage && <div className="border-t border-line px-5 pb-5"><DailyRecords bounds={coverage.daily_bars} ready={ready} /></div>}
            {coverage && coverage.daily_bars.valid_stock_count === 0 && coverage.calendar.trading_sessions === 0 && <p className="border-t border-line bg-tide-soft/40 px-5 py-2.5 text-xs text-ink" role="status">本机工作区尚无行情数据；可从“增量同步”开始建立本地数据。</p>}
            {coverage?.warnings.length ? (
              <ul className="space-y-2 border-t border-line p-5">
                {coverage.warnings.map((warning, index) => (
                  <li key={`${warning.code}-${index}`} className="notice-strip text-xs leading-5 text-ink [overflow-wrap:anywhere]">
                    <details>
                      <summary className="cursor-pointer">{Object.hasOwn(coverageLabels, warning.code) ? coverageLabels[warning.code] : warning.message}</summary>
                      <p className="mt-1 text-secondary"><code>{warning.code}</code> · {warning.message}</p>
                    </details>
                  </li>
                ))}
              </ul>
            ) : null}
          </section>

          <div className="datacenter-split">
            <section className="datacenter-split-grid">
              <div className="panel-surface p-5" aria-labelledby="sync-form-title">
                <div className="mb-4 flex items-center gap-2"><ArrowDownToLine size={16} strokeWidth={1.6} className="text-muted" aria-hidden="true" /><div><h2 className="text-base font-semibold text-ink" id="sync-form-title">增量同步</h2><p className="mt-0.5 text-xs text-muted">任务在本机后台执行，可在顶部查看进度。</p></div></div>
                <SyncForm dateBounds={systemQuery.data?.market_date_bounds} tushareConfigured={systemQuery.data?.tushare_configured} ready={ready} syncBlocked={syncBlocked} />
              </div>

              <SyncHistory tushareConfigured={systemQuery.data?.tushare_configured} />
            </section>
          </div>
        </section>
      )}

      {formOpen && <TradeDialog form={form} setForm={setForm} accounts={accounts} editingTrade={editingTrade} signalDate={form.signalCode === stockQuery(form.tsCode) ? form.signalDate : ''} saving={saving} error={formError} onClose={() => { setFormOpen(false); setEditingTrade(null); setFormError(null); }} onSubmit={saveTrade} />}
    </div>
  );
}

function TradeDialog({ form, setForm, accounts, editingTrade, signalDate, saving, error, onClose, onSubmit }: {
  form: FormState;
  setForm: React.Dispatch<React.SetStateAction<FormState>>;
  accounts: components['schemas']['TradingAccountSummary'][];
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
    <FormDialog titleId="trade-dialog-title" onDismiss={onClose} busy={saving} wide dismissOnBackdrop>
        <div className="flex items-start justify-between gap-4"><div><h2 className="text-lg font-semibold text-ink" id="trade-dialog-title">{editingTrade ? '编辑 / 平仓' : '记录新交易'}</h2></div><button className="button-secondary button-sm" type="button" onClick={onClose} disabled={saving}>取消</button></div>
        {signalDate && !editingTrade && <div className="mt-4 rounded-lg bg-tide-soft/70 px-3 py-2 text-xs text-ink" role="status">来源信号日（只读）：<strong>{signalDate}</strong>。实际入场日可按成交情况调整。</div>}
        {editingTrade && <div className="mt-4 rounded-lg bg-surface px-3 py-2 text-xs text-muted">{editingTrade.ts_code} · 入场 {editingTrade.entry_date} · {formatNullableNumber(editingTrade.entry_shares, 0)} 股。已保存的入场信息为只读，可编辑平仓信息与备注。</div>}
        <form className="mt-5 space-y-4" onSubmit={onSubmit}>
          <fieldset disabled={saving} className="grid gap-4 sm:grid-cols-3">
            <StockPicker mode="entry" value={form.tsCode} onChange={changeCode} onSelect={changeCode} disabled={Boolean(editingTrade) || saving} />
            <label className="field-label">实际入场日<input className="field-input" type="date" value={form.entryDate} onChange={(event) => set('entryDate', event.target.value)} required disabled={Boolean(editingTrade)} /></label>
            <label className="field-label">入场价格<input className="field-input" type="number" min="0.01" step="0.01" value={form.entryPrice} onChange={(event) => set('entryPrice', event.target.value)} required disabled={Boolean(editingTrade)} /></label>
            <label className="field-label">入场股数<input className="field-input" type="number" min="1" step="1" value={form.entryShares} onChange={(event) => set('entryShares', event.target.value)} required disabled={Boolean(editingTrade)} /></label>
            <label className="field-label">平仓日（可选）<input className="field-input" type="date" value={form.exitDate} min={form.entryDate || undefined} onChange={(event) => set('exitDate', event.target.value)} /></label>
            <label className="field-label">平仓价格（可选）<input className="field-input" type="number" min="0.01" step="0.01" value={form.exitPrice} onChange={(event) => set('exitPrice', event.target.value)} /></label>
            <label className="field-label">平仓股数（可选）<input className="field-input" type="number" min="1" step="1" value={form.exitShares} onChange={(event) => set('exitShares', event.target.value)} /></label>
            {accounts.length > 0 && (
              <label className="field-label sm:col-span-3">
                归属账户
                <select className="field-input" value={form.accountId} onChange={(event) => set('accountId', event.target.value)}>
                  <option value="">不归属特定账户</option>
                  {accounts.map((acc) => (
                    <option key={acc.id} value={String(acc.id)}>
                      {acc.name}{acc.strategy_id ? ` · ${acc.strategy_id}` : ''}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </fieldset>
          <label className="field-label">备注<textarea disabled={saving} className="field-input min-h-24 resize-y py-2" value={form.note} maxLength={2000} onChange={(event) => set('note', event.target.value)} placeholder="成交背景、复盘要点或调整说明" /></label>
          {error && <p className="rounded-lg border border-status-danger/30 bg-status-danger-soft px-3 py-2 text-xs text-status-danger" role="alert">{error}</p>}
          {editingTrade && !editingTrade.exit_date && (() => {
            const parsedExit = form.exitShares ? positiveInteger(form.exitShares) : null;
            if (parsedExit !== null && parsedExit > 0 && parsedExit < editingTrade.entry_shares) {
              const remain = editingTrade.entry_shares - parsedExit;
              return (
                <p className="rounded-lg bg-tide-soft/70 px-3 py-2 text-xs text-ink" role="status">
                  将自动拆单：结清已卖出的 <strong>{formatNullableNumber(parsedExit, 0)}</strong> 股，剩余 <strong>{formatNullableNumber(remain, 0)}</strong> 股继续保持未平仓跟踪。
                </p>
              );
            }
            return (
              <p className="text-xs text-muted">支持部分减仓：填写小于当前持仓股数的平仓股数将自动拆单，剩余仓位继续跟踪。</p>
            );
          })()}
          {!editingTrade && <p className="text-xs text-muted">新建时平仓三项须完整填写且股数等于入场股数；未平仓记录后续支持部分减仓自动拆单。</p>}
          <div className="flex justify-end gap-2 border-t border-line pt-4"><button className="button-secondary" type="button" onClick={onClose} disabled={saving}>取消</button><button className="button-primary" type="submit" disabled={saving}>{saving ? '正在保存…' : editingTrade ? '保存更改' : '保存交易'}</button></div>
        </form>
    </FormDialog>
  );
}
