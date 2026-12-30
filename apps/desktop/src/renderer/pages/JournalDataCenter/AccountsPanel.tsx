import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeftRight, CheckCircle2, History, Pencil, Plus, Scale, Trash2, Wallet } from 'lucide-react';
import type { components } from '../../../shared/api-types';
import { changeTone, formatFixedPercent } from '../../../shared/formatters';
import { ErrorBanner } from '../../components/ErrorBanner';
import { FormDialog } from '../../components/FormDialog';
import { useConfirmation } from '../../components/ConfirmationDialog';
import { ApiRequestError, requireApiData } from '../../lib/api-client';
import type { AccountFocusIntent } from '../../lib/navigation';

type Strategy = components['schemas']['StrategyMetadata'];
type TradingAccount = components['schemas']['TradingAccountSummary'];
type CashFlow = components['schemas']['AccountCashFlowItem'];

function todayIso(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
}

function formatMoney(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  const sign = value < 0 ? '-' : '';
  return `${sign}¥${Math.round(Math.abs(value)).toLocaleString()}`;
}

function formatSignedMoney(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  const sign = value > 0 ? '+' : value < 0 ? '-' : '';
  return `${sign}¥${Math.round(Math.abs(value)).toLocaleString()}`;
}

function parsePositive(value: string): number | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) && parsed > 0 && parsed <= 1e12 ? parsed : null;
}

function parseNonNegative(value: string): number | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) && parsed >= 0 && parsed <= 1e12 ? parsed : null;
}

const FLOW_LABELS: Record<CashFlow['flow_type'], { label: string; className: string }> = {
  DEPOSIT: { label: '入金', className: 'border-rise/30 bg-rise-soft text-rise' },
  WITHDRAW: { label: '出金', className: 'border-warning/30 bg-warning-soft text-warning-ink' },
  CALIBRATION: { label: '净资产校准', className: 'border-tide/30 bg-tide-soft text-tide-ink' },
};

export function AccountsPanel({
  ready,
  accounts,
  loading,
  errorMessage,
  strategies,
  selectedAccountId,
  onSelectAccount,
  unassignedCount,
  unassignedOpenCount,
  accountFocus,
  onConsumeAccountFocus,
}: {
  ready: boolean;
  accounts: TradingAccount[];
  loading: boolean;
  errorMessage: string | null;
  strategies: Strategy[];
  selectedAccountId: number | null;
  onSelectAccount: (accountId: number | null) => void;
  unassignedCount: number;
  unassignedOpenCount: number;
  accountFocus?: AccountFocusIntent | null;
  onConsumeAccountFocus?: () => void;
}) {
  const queryClient = useQueryClient();
  const { confirmation, requestConfirmation } = useConfirmation();
  const [accountModalOpen, setAccountModalOpen] = useState(false);
  const [editingAccount, setEditingAccount] = useState<TradingAccount | null>(null);
  const [accName, setAccName] = useState('');
  const [accCapital, setAccCapital] = useState('');
  const [accStrategy, setAccStrategy] = useState('');
  const [accFees, setAccFees] = useState(true);
  const [accDefault, setAccDefault] = useState(false);
  const [accClaim, setAccClaim] = useState(false);
  const [accNote, setAccNote] = useState('');
  const [accError, setAccError] = useState<string | null>(null);
  const [accSaving, setAccSaving] = useState(false);

  const [flowModalOpen, setFlowModalOpen] = useState(false);
  const [flowType, setFlowType] = useState<'DEPOSIT' | 'WITHDRAW'>('DEPOSIT');
  const [flowDate, setFlowDate] = useState(todayIso());
  const [flowAmount, setFlowAmount] = useState('');
  const [flowNote, setFlowNote] = useState('');
  const [flowError, setFlowError] = useState<string | null>(null);
  const [flowSaving, setFlowSaving] = useState(false);

  const [calModalOpen, setCalModalOpen] = useState(false);
  const [calMode, setCalMode] = useState<'equity' | 'cash'>('equity');
  const [calDate, setCalDate] = useState(todayIso());
  const [calTarget, setCalTarget] = useState('');
  const [calNote, setCalNote] = useState('');
  const [calError, setCalError] = useState<string | null>(null);
  const [calSaving, setCalSaving] = useState(false);

  const [historyOpen, setHistoryOpen] = useState(false);
  const [panelError, setPanelError] = useState<string | null>(null);
  const [claiming, setClaiming] = useState(false);
  const consumedFocusRef = useRef<AccountFocusIntent | null>(null);

  const selectedAccount = useMemo(
    () => (selectedAccountId !== null ? accounts.find((a) => a.id === selectedAccountId) ?? null : null),
    [accounts, selectedAccountId],
  );

  const flowsQuery = useQuery({
    queryKey: ['account-cash-flows', selectedAccountId],
    queryFn: () => requireApiData(window.tideseeker.api.listAccountCashFlows(selectedAccountId ?? 0)),
    enabled: ready && historyOpen && selectedAccountId !== null,
    retry: false,
  });

  const invalidateAll = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['trading-accounts'] }),
      queryClient.invalidateQueries({ queryKey: ['account-cash-flows'] }),
      queryClient.invalidateQueries({ queryKey: ['journal-performance'] }),
      queryClient.invalidateQueries({ queryKey: ['journal-trades'] }),
      queryClient.invalidateQueries({ queryKey: ['screening-snapshot'] }),
    ]);
  };

  const openCreateModal = (presetStrategyId?: string) => {
    setEditingAccount(null);
    setAccName('');
    setAccCapital('100000');
    setAccStrategy(presetStrategyId ?? '');
    setAccFees(true);
    setAccDefault(accounts.length === 0);
    setAccClaim(accounts.length === 0 && unassignedCount > 0);
    setAccNote('');
    setAccError(null);
    setAccountModalOpen(true);
  };

  const openEditModal = (account: TradingAccount) => {
    setEditingAccount(account);
    setAccName(account.name);
    setAccCapital(String(account.initial_capital));
    setAccStrategy(account.strategy_id ?? '');
    setAccFees(account.include_fees);
    setAccDefault(account.is_default);
    setAccClaim(false);
    setAccNote(account.note ?? '');
    setAccError(null);
    setAccountModalOpen(true);
  };

  const openCalibrateModal = (account: TradingAccount) => {
    setCalMode('equity');
    setCalDate(account.as_of_date ?? todayIso());
    setCalTarget(String(Math.round(account.current_equity * 100) / 100));
    setCalNote('');
    setCalError(null);
    setCalModalOpen(true);
  };

  const openFlowModal = () => {
    setFlowType('DEPOSIT');
    setFlowDate(todayIso());
    setFlowAmount('');
    setFlowNote('');
    setFlowError(null);
    setFlowModalOpen(true);
  };

  useEffect(() => {
    if (!accountFocus || consumedFocusRef.current === accountFocus || loading) return;
    consumedFocusRef.current = accountFocus;
    if (accountFocus.accountId !== undefined && accountFocus.accountId !== null) {
      const target = accounts.find((a) => a.id === accountFocus.accountId);
      if (target) {
        onSelectAccount(target.id);
        if (accountFocus.action === 'calibrate') {
          openCalibrateModal(target);
        }
      }
    } else if (accountFocus.action === 'create') {
      openCreateModal(accountFocus.strategyId);
    } else if (accountFocus.action === 'calibrate' && selectedAccount) {
      openCalibrateModal(selectedAccount);
    }
    onConsumeAccountFocus?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accountFocus, loading, accounts]);

  const submitAccount = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (accSaving) return;
    const trimmedName = accName.trim();
    const cap = parsePositive(accCapital);
    if (!trimmedName) {
      setAccError('请输入账户名称。');
      return;
    }
    if (cap === null) {
      setAccError('初始本金必须是大于 0 的数字。');
      return;
    }
    setAccSaving(true);
    setAccError(null);
    try {
      if (editingAccount) {
        await requireApiData(window.tideseeker.api.updateTradingAccount(editingAccount.id, {
          name: trimmedName,
          initial_capital: cap,
          strategy_id: accStrategy || null,
          include_fees: accFees,
          is_default: accDefault,
          note: accNote.trim() || null,
        }));
      } else {
        const res = await requireApiData(window.tideseeker.api.createTradingAccount({
          name: trimmedName,
          initial_capital: cap,
          strategy_id: accStrategy || null,
          include_fees: accFees,
          is_default: accDefault,
          claim_unassigned_trades: accClaim,
          note: accNote.trim() || null,
        }));
        onSelectAccount(res.account.id);
      }
      await invalidateAll();
      setAccountModalOpen(false);
    } catch (cause) {
      setAccError(cause instanceof ApiRequestError ? cause.apiError.message : '保存账户失败，请稍后重试。');
    } finally {
      setAccSaving(false);
    }
  };

  const requestDeleteAccount = (account: TradingAccount) => {
    requestConfirmation({
      title: '确认删除实盘账户？',
      subject: account.name,
      description: '删除后关联的出入金与校准流水会被清理，历史交易记录保留但变为“未归属账户”。',
      confirmLabel: '确认删除',
      destructive: true,
      onConfirm: async () => {
        setPanelError(null);
        try {
          await requireApiData(window.tideseeker.api.deleteTradingAccount(account.id));
          if (selectedAccountId === account.id) {
            onSelectAccount(null);
          }
          await invalidateAll();
        } catch (cause) {
          setPanelError(cause instanceof ApiRequestError ? cause.apiError.message : '删除账户失败。');
        }
      },
    });
  };

  const submitFlow = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedAccount || flowSaving) return;
    const amt = parsePositive(flowAmount);
    if (amt === null) {
      setFlowError('请输入大于 0 的出入金金额。');
      return;
    }
    setFlowSaving(true);
    setFlowError(null);
    try {
      await requireApiData(window.tideseeker.api.createAccountCashFlow(selectedAccount.id, {
        flow_date: flowDate,
        flow_type: flowType,
        amount: amt,
        note: flowNote.trim() || null,
      }));
      await invalidateAll();
      setFlowModalOpen(false);
    } catch (cause) {
      setFlowError(cause instanceof ApiRequestError ? cause.apiError.message : '登记出入金失败。');
    } finally {
      setFlowSaving(false);
    }
  };

  const submitCalibrate = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedAccount || calSaving) return;
    const target = calMode === 'equity' ? parsePositive(calTarget) : parseNonNegative(calTarget);
    if (target === null) {
      setCalError(calMode === 'equity' ? '实际账户净资产必须大于 0。' : '实际可用现金不能为负数。');
      return;
    }
    if (calMode === 'equity' && target < selectedAccount.current_market_value - 0.01) {
      setCalError(`实际账户净资产不能低于当前持仓市值（${formatMoney(selectedAccount.current_market_value)}）。`);
      return;
    }
    setCalSaving(true);
    setCalError(null);
    try {
      await requireApiData(window.tideseeker.api.calibrateTradingAccount(selectedAccount.id, {
        as_of_date: calDate,
        mode: calMode,
        target_value: target,
        note: calNote.trim() || null,
      }));
      await invalidateAll();
      setCalModalOpen(false);
    } catch (cause) {
      setCalError(cause instanceof ApiRequestError ? cause.apiError.message : '校准净资产失败。');
    } finally {
      setCalSaving(false);
    }
  };

  const deleteFlow = (flow: CashFlow) => {
    if (!selectedAccount) return;
    requestConfirmation({
      title: '确认删除资金流水？',
      subject: `${flow.flow_date} · ${FLOW_LABELS[flow.flow_type].label} ${formatSignedMoney(flow.amount)}`,
      description: '删除后将按剩余账本重新推导账户净资产与可用现金。',
      confirmLabel: '确认删除',
      destructive: true,
      onConfirm: async () => {
        setPanelError(null);
        try {
          await requireApiData(window.tideseeker.api.deleteAccountCashFlow(selectedAccount.id, flow.id));
          await invalidateAll();
        } catch (cause) {
          setPanelError(cause instanceof ApiRequestError ? cause.apiError.message : '删除流水失败。');
        }
      },
    });
  };

  const claimUnassigned = async () => {
    if (!selectedAccount || claiming) return;
    setClaiming(true);
    setPanelError(null);
    try {
      await requireApiData(window.tideseeker.api.claimUnassignedTrades(selectedAccount.id, {}));
      await invalidateAll();
    } catch (cause) {
      setPanelError(cause instanceof ApiRequestError ? cause.apiError.message : '归集历史交易失败。');
    } finally {
      setClaiming(false);
    }
  };

  const calPreview = useMemo(() => {
    if (!selectedAccount) return null;
    const parsed = calMode === 'equity' ? parsePositive(calTarget) : parseNonNegative(calTarget);
    if (parsed === null) return null;
    const delta = calMode === 'equity'
      ? parsed - selectedAccount.current_equity
      : parsed - selectedAccount.current_cash;
    const resultingEquity = selectedAccount.current_equity + delta;
    const resultingCash = selectedAccount.current_cash + delta;
    return { delta, resultingEquity, resultingCash };
  }, [calMode, calTarget, selectedAccount]);

  return (
    <section className="panel-surface mb-4 overflow-hidden" aria-labelledby="trading-accounts-title">
      {confirmation}
      <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-line px-5 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <Wallet size={16} strokeWidth={1.6} className="text-tide-ink" aria-hidden="true" />
          <h2 className="text-base font-semibold text-ink" id="trading-accounts-title">实盘账户与净资产</h2>
          <span className="text-xs text-muted">全应用唯一净资产设置入口 · 由初始本金、出入金、交易盯市与校准实时推导</span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {selectedAccount && (
            <>
              <button type="button" className="button-secondary button-sm" onClick={() => openCalibrateModal(selectedAccount)} disabled={!ready}>
                <Scale size={13} aria-hidden="true" />
                校准净资产
              </button>
              <button type="button" className="button-secondary button-sm" onClick={openFlowModal} disabled={!ready}>
                <ArrowLeftRight size={13} aria-hidden="true" />
                出入金
              </button>
              <button type="button" className="button-secondary button-sm" onClick={() => setHistoryOpen(true)} disabled={!ready}>
                <History size={13} aria-hidden="true" />
                资金流水
              </button>
              <button type="button" className="icon-button !min-h-8 !min-w-8" title="编辑账户" aria-label="编辑当前账户" onClick={() => openEditModal(selectedAccount)} disabled={!ready}>
                <Pencil size={14} aria-hidden="true" />
              </button>
              <button type="button" className="icon-button !min-h-8 !min-w-8 text-status-danger" title="删除账户" aria-label="删除当前账户" onClick={() => requestDeleteAccount(selectedAccount)} disabled={!ready}>
                <Trash2 size={14} aria-hidden="true" />
              </button>
            </>
          )}
          <button type="button" className="button-primary button-sm" onClick={() => openCreateModal()} disabled={!ready}>
            <Plus size={14} aria-hidden="true" />
            新建账户
          </button>
        </div>
      </div>

      {(errorMessage || panelError) && (
        <div className="p-4">
          <ErrorBanner error={{ code: 'INTERNAL_ERROR', message: panelError ?? errorMessage ?? '', details: null }} {...(panelError ? { onDismiss: () => setPanelError(null) } : {})} />
        </div>
      )}

      {loading ? (
        <div className="p-5 text-center text-xs text-muted">读取实盘账户…</div>
      ) : accounts.length === 0 ? (
        <div className="flex flex-wrap items-center justify-between gap-4 px-5 py-4">
          <div>
            <p className="text-sm font-semibold text-ink">尚未建立实盘账户</p>
            <p className="mt-1 text-xs text-muted">
              创建账户并设置初始本金后，今日决策看板将严格按「实际账户净资产」给出可买只数、整手股数和减仓幅度。
              {unassignedCount > 0 ? ` 当前有 ${unassignedCount} 笔未归属历史交易，创建时可一键归入。` : ''}
            </p>
          </div>
          <button type="button" className="button-primary" onClick={() => openCreateModal()} disabled={!ready}>
            <Plus size={15} aria-hidden="true" />
            创建第一个账户
          </button>
        </div>
      ) : (
        <div className="space-y-3 p-4">
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            {accounts.map((acc) => {
              const active = selectedAccountId === acc.id;
              return (
                <button
                  key={acc.id}
                  type="button"
                  onClick={() => onSelectAccount(acc.id)}
                  aria-pressed={active}
                  className={`flex flex-col rounded-xl border p-3.5 text-left transition-colors ${
                    active ? 'border-tide bg-tide-soft/40 shadow-sm' : 'border-line bg-surface/40 hover:border-line-strong hover:bg-surface'
                  }`}
                >
                  <div className="flex w-full items-center justify-between gap-2">
                    <span className="truncate text-sm font-semibold text-ink">{acc.name}</span>
                    <div className="flex shrink-0 items-center gap-1">
                      {acc.is_default && <span className="rounded bg-tide-soft px-1.5 py-0.5 text-[11px] font-semibold text-tide-ink">默认</span>}
                      {active && <CheckCircle2 size={14} className="text-tide-ink" aria-hidden="true" />}
                    </div>
                  </div>
                  <div className="mt-1 text-xs text-muted">
                    {acc.strategy_id ? `绑定策略：${acc.strategy_id}` : '未绑定策略（通用）'}
                  </div>
                  <div className="mt-2.5 flex items-baseline justify-between gap-2 tabular-nums">
                    <div>
                      <div className="text-[11px] text-muted">实际账户净资产</div>
                      <div className="text-lg font-semibold tracking-tight text-ink">{formatMoney(acc.current_equity)}</div>
                    </div>
                    <div className="text-right">
                      <div className="text-[11px] text-muted">累计盈亏</div>
                      <div className={`text-xs font-semibold ${changeTone(acc.total_pnl)}`}>
                        {formatSignedMoney(acc.total_pnl)} ({formatFixedPercent(acc.total_return)})
                      </div>
                    </div>
                  </div>
                  <div className="mt-auto grid grid-cols-3 gap-2 border-t border-line/70 pt-2 text-[11px] tabular-nums text-secondary">
                    <div className="min-w-0">
                      <div className="text-muted">持仓</div>
                      <div className="truncate font-medium text-ink">{formatMoney(acc.current_market_value)} ({(acc.current_exposure * 100).toFixed(1)}%)</div>
                    </div>
                    <div className="min-w-0">
                      <div className="text-muted">现金</div>
                      <div className="truncate font-medium text-ink">{formatMoney(acc.current_cash)}</div>
                    </div>
                    <div className="min-w-0">
                      <div className="text-muted">净本金</div>
                      <div className="truncate font-medium text-ink">{formatMoney(acc.net_capital)}</div>
                    </div>
                  </div>
                  {acc.last_calibration_date && (
                    <div className="mt-1 text-[11px] tabular-nums text-muted">
                      最近校准：{acc.last_calibration_date}
                    </div>
                  )}
                </button>
              );
            })}
            <button
              type="button"
              onClick={() => onSelectAccount(null)}
              aria-pressed={selectedAccountId === null}
              className={`flex flex-col justify-center rounded-xl border border-dashed p-3.5 text-left transition-colors ${
                selectedAccountId === null ? 'border-tide bg-tide-soft/30' : 'border-line bg-surface/20 hover:bg-surface/60'
              }`}
            >
              <div className="text-sm font-semibold text-ink">全部记录（跨账户汇总）</div>
              <p className="mt-1 text-xs leading-5 text-muted">
                查看所有账户与未归属历史交易的只读汇总视图；仓位与净资产管理请选中具体账户。
              </p>
            </button>
          </div>

          {unassignedCount > 0 && selectedAccount && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-warning/30 bg-warning-soft px-3.5 py-2 text-xs text-ink">
              <span>
                发现 <strong>{unassignedCount}</strong> 笔未归属账户的历史交易（其中 <strong>{unassignedOpenCount}</strong> 笔持仓中），未计入当前账户净资产。
              </span>
              <button type="button" className="button-secondary button-sm" onClick={() => void claimUnassigned()} disabled={claiming}>
                {claiming ? '归集中…' : `全部归入「${selectedAccount.name}」`}
              </button>
            </div>
          )}
        </div>
      )}

      {accountModalOpen && (
        <FormDialog titleId="account-modal-title" onDismiss={() => setAccountModalOpen(false)} busy={accSaving} dismissOnBackdrop>
          <div className="flex items-start justify-between gap-4">
            <h2 className="text-lg font-semibold text-ink" id="account-modal-title">{editingAccount ? '编辑实盘账户' : '新建实盘账户'}</h2>
            <button className="button-secondary button-sm" type="button" onClick={() => setAccountModalOpen(false)} disabled={accSaving}>取消</button>
          </div>
          <form className="mt-4 space-y-3" onSubmit={(e) => void submitAccount(e)}>
            <fieldset disabled={accSaving} className="grid gap-3 sm:grid-cols-2">
              <label className="field-label">
                账户名称
                <input className="field-input" value={accName} onChange={(e) => setAccName(e.target.value)} maxLength={64} placeholder="如：主力多因子户" required />
              </label>
              <label className="field-label">
                初始本金（元）
                <input className="field-input tabular-nums" type="number" min="1" step="0.01" value={accCapital} onChange={(e) => setAccCapital(e.target.value)} required />
              </label>
              <label className="field-label sm:col-span-2">
                绑定策略（可选）
                <select className="field-input" value={accStrategy} onChange={(e) => setAccStrategy(e.target.value)}>
                  <option value="">不绑定特定策略（通用）</option>
                  {strategies.map((s) => (
                    <option key={s.id} value={s.id}>{s.id}{s.is_builtin ? ' · 内置' : ''}</option>
                  ))}
                </select>
              </label>
            </fieldset>
            <div className="flex flex-wrap gap-4 text-xs text-secondary">
              <label className="inline-flex cursor-pointer items-center gap-1.5">
                <input type="checkbox" checked={accFees} onChange={(e) => setAccFees(e.target.checked)} />
                默认扣除估算佣金与印花税
              </label>
              <label className="inline-flex cursor-pointer items-center gap-1.5">
                <input type="checkbox" checked={accDefault} onChange={(e) => setAccDefault(e.target.checked)} />
                设为默认账户
              </label>
              {!editingAccount && unassignedCount > 0 && (
                <label className="inline-flex cursor-pointer items-center gap-1.5 text-ink font-medium">
                  <input type="checkbox" checked={accClaim} onChange={(e) => setAccClaim(e.target.checked)} />
                  一键归入现有 {unassignedCount} 笔未归属历史交易
                </label>
              )}
            </div>
            <label className="field-label">
              备注（可选）
              <input className="field-input" value={accNote} maxLength={500} onChange={(e) => setAccNote(e.target.value)} placeholder="如：券商账户尾号、资金用途等" />
            </label>
            {accError && <p className="rounded-lg border border-status-danger/30 bg-status-danger-soft px-3 py-2 text-xs text-status-danger" role="alert">{accError}</p>}
            <div className="flex justify-end gap-2 border-t border-line pt-3">
              <button className="button-secondary" type="button" onClick={() => setAccountModalOpen(false)} disabled={accSaving}>取消</button>
              <button className="button-primary" type="submit" disabled={accSaving}>{accSaving ? '保存中…' : '确认保存'}</button>
            </div>
          </form>
        </FormDialog>
      )}

      {flowModalOpen && selectedAccount && (
        <FormDialog titleId="cashflow-modal-title" onDismiss={() => setFlowModalOpen(false)} busy={flowSaving} dismissOnBackdrop>
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 className="text-lg font-semibold text-ink" id="cashflow-modal-title">登记出入金</h2>
              <p className="mt-0.5 text-xs text-muted">{selectedAccount.name} · 出入金按时间加权份额法折算，不扭曲策略收益率。</p>
            </div>
            <button className="button-secondary button-sm" type="button" onClick={() => setFlowModalOpen(false)} disabled={flowSaving}>取消</button>
          </div>
          <form className="mt-4 space-y-3" onSubmit={(e) => void submitFlow(e)}>
            <div className="segmented" role="group" aria-label="流水类型">
              <button type="button" className={`segmented-btn ${flowType === 'DEPOSIT' ? 'segmented-btn-active' : ''}`} onClick={() => setFlowType('DEPOSIT')}>入金（转入资金）</button>
              <button type="button" className={`segmented-btn ${flowType === 'WITHDRAW' ? 'segmented-btn-active' : ''}`} onClick={() => setFlowType('WITHDRAW')}>出金（转出资金）</button>
            </div>
            <fieldset disabled={flowSaving} className="grid gap-3 sm:grid-cols-2">
              <label className="field-label">
                发生日期
                <input className="field-input" type="date" value={flowDate} onChange={(e) => setFlowDate(e.target.value)} required />
              </label>
              <label className="field-label">
                金额（元）
                <input className="field-input tabular-nums" type="number" min="0.01" step="0.01" value={flowAmount} onChange={(e) => setFlowAmount(e.target.value)} required />
              </label>
            </fieldset>
            <label className="field-label">
              备注（可选）
              <input className="field-input" value={flowNote} maxLength={500} onChange={(e) => setFlowNote(e.target.value)} placeholder="如：银证转账补充本金" />
            </label>
            {flowError && <p className="rounded-lg border border-status-danger/30 bg-status-danger-soft px-3 py-2 text-xs text-status-danger" role="alert">{flowError}</p>}
            <div className="flex justify-end gap-2 border-t border-line pt-3">
              <button className="button-secondary" type="button" onClick={() => setFlowModalOpen(false)} disabled={flowSaving}>取消</button>
              <button className="button-primary" type="submit" disabled={flowSaving}>{flowSaving ? '保存中…' : '确认登记'}</button>
            </div>
          </form>
        </FormDialog>
      )}

      {calModalOpen && selectedAccount && (
        <FormDialog titleId="calibrate-modal-title" onDismiss={() => setCalModalOpen(false)} busy={calSaving} dismissOnBackdrop>
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 className="text-lg font-semibold text-ink" id="calibrate-modal-title">校准实际净资产</h2>
              <p className="mt-0.5 text-xs text-muted">
                {selectedAccount.name} · 修正分红、结息与券商真实费率零头（不影响外部出入金本金）。
              </p>
            </div>
            <button className="button-secondary button-sm" type="button" onClick={() => setCalModalOpen(false)} disabled={calSaving}>取消</button>
          </div>
          <form className="mt-4 space-y-3" onSubmit={(e) => void submitCalibrate(e)}>
            <div className="segmented" role="group" aria-label="校准方式">
              <button
                type="button"
                className={`segmented-btn ${calMode === 'equity' ? 'segmented-btn-active' : ''}`}
                onClick={() => {
                  setCalMode('equity');
                  setCalTarget(String(Math.round(selectedAccount.current_equity * 100) / 100));
                }}
              >
                按实际账户净资产
              </button>
              <button
                type="button"
                className={`segmented-btn ${calMode === 'cash' ? 'segmented-btn-active' : ''}`}
                onClick={() => {
                  setCalMode('cash');
                  setCalTarget(String(Math.round(selectedAccount.current_cash * 100) / 100));
                }}
              >
                按实际可用现金
              </button>
            </div>
            <div className="rounded-lg bg-surface px-3 py-2 text-xs tabular-nums text-secondary">
              当前账本推导：净资产 <strong className="text-ink">{formatMoney(selectedAccount.current_equity)}</strong> ·
              持仓市值 <strong className="text-ink">{formatMoney(selectedAccount.current_market_value)}</strong> ·
              可用现金 <strong className="text-ink">{formatMoney(selectedAccount.current_cash)}</strong>
            </div>
            <fieldset disabled={calSaving} className="grid gap-3 sm:grid-cols-2">
              <label className="field-label">
                校准日期
                <input className="field-input" type="date" value={calDate} onChange={(e) => setCalDate(e.target.value)} required />
              </label>
              <label className="field-label">
                {calMode === 'equity' ? '券商实际总净资产（元）' : '券商实际可用现金（元）'}
                <input className="field-input tabular-nums" type="number" min={calMode === 'equity' ? '0.01' : '0'} step="0.01" value={calTarget} onChange={(e) => setCalTarget(e.target.value)} required />
              </label>
            </fieldset>
            {calPreview && (
              <p className="rounded-lg bg-tide-soft/70 px-3 py-2 text-xs tabular-nums text-ink" role="status">
                将生成校准调整：<strong>{formatSignedMoney(calPreview.delta)}</strong>；
                校准后净资产 <strong>{formatMoney(calPreview.resultingEquity)}</strong>，可用现金 <strong>{formatMoney(calPreview.resultingCash)}</strong>。
              </p>
            )}
            <label className="field-label">
              备注（可选）
              <input className="field-input" value={calNote} maxLength={500} onChange={(e) => setCalNote(e.target.value)} placeholder="如：盘后与券商 App 对账，含分红结息" />
            </label>
            {calError && <p className="rounded-lg border border-status-danger/30 bg-status-danger-soft px-3 py-2 text-xs text-status-danger" role="alert">{calError}</p>}
            <div className="flex justify-end gap-2 border-t border-line pt-3">
              <button className="button-secondary" type="button" onClick={() => setCalModalOpen(false)} disabled={calSaving}>取消</button>
              <button className="button-primary" type="submit" disabled={calSaving}>{calSaving ? '保存中…' : '确认校准'}</button>
            </div>
          </form>
        </FormDialog>
      )}

      {historyOpen && selectedAccount && (
        <FormDialog titleId="cashflow-history-title" onDismiss={() => setHistoryOpen(false)} busy={false} wide dismissOnBackdrop>
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 className="text-lg font-semibold text-ink" id="cashflow-history-title">资金流水与校准记录</h2>
              <p className="mt-0.5 text-xs text-muted">{selectedAccount.name} · 初始本金 {formatMoney(selectedAccount.initial_capital)}</p>
            </div>
            <button className="button-secondary button-sm" type="button" onClick={() => setHistoryOpen(false)}>关闭</button>
          </div>
          <div className="mt-4 max-h-80 overflow-auto rounded-lg border border-line">
            {flowsQuery.isLoading ? (
              <div className="p-6 text-center text-xs text-muted">读取资金流水…</div>
            ) : !flowsQuery.data?.items.length ? (
              <div className="p-6 text-center text-xs text-muted">暂无出入金或校准记录。</div>
            ) : (
              <table className="w-full text-left text-xs tabular-nums">
                <thead className="bg-surface text-muted">
                  <tr>
                    <th className="px-3 py-2">日期</th>
                    <th className="px-3 py-2">类型</th>
                    <th className="px-3 py-2 text-right">金额</th>
                    <th className="px-3 py-2">备注</th>
                    <th className="px-3 py-2">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {flowsQuery.data.items.map((cf) => {
                    const meta = FLOW_LABELS[cf.flow_type];
                    const displayAmount = cf.flow_type === 'WITHDRAW' ? -cf.amount : cf.amount;
                    return (
                      <tr key={cf.id} className="border-t border-line/70">
                        <td className="whitespace-nowrap px-3 py-2 text-ink">{cf.flow_date}</td>
                        <td className="whitespace-nowrap px-3 py-2">
                          <span className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[11px] font-semibold ${meta.className}`}>{meta.label}</span>
                        </td>
                        <td className={`whitespace-nowrap px-3 py-2 text-right font-semibold ${changeTone(displayAmount)}`}>
                          {formatSignedMoney(displayAmount)}
                        </td>
                        <td className="px-3 py-2 text-secondary">{cf.note ?? '—'}</td>
                        <td className="whitespace-nowrap px-3 py-2">
                          <button type="button" className="icon-button !min-h-7 !min-w-7 text-status-danger" aria-label={`删除 ${cf.flow_date} 流水`} onClick={() => deleteFlow(cf)}>
                            <Trash2 size={13} aria-hidden="true" />
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </FormDialog>
      )}
    </section>
  );
}
