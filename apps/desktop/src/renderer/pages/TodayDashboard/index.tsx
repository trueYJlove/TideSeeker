import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { Activity, AlertTriangle, BarChart3, CalendarDays, CheckCircle2, ChevronDown, CircleHelp, FileClock, Layers3, Play, Plus, Search, ShieldAlert, ShieldCheck, Tag, X } from 'lucide-react';
import type { EChartsOption } from 'echarts';
import type { components } from '../../../shared/api-types';
import type { ApiError } from '../../../shared/ipc-contract';
import { changeTone, formatFixedNumber, formatFixedPercent, formatNullableNumber, formatPercent, formatRatePercent } from '../../../shared/formatters';
import { RegimeBadge, regimeLabel } from '../../components/RegimeBadge';
import { factorLabel, macroRegimeLabel, shortTermStateLabel, subStrategyLabel } from '../../../shared/labels';
import { ErrorBanner } from '../../components/ErrorBanner';
import { FormDialog } from '../../components/FormDialog';
import { ApiRequestError, requireApiData } from '../../lib/api-client';
import { useECharts } from '../../lib/useECharts';
import { escapeHtml, getChartPalette } from '../../lib/chart-theme';
import { useTheme } from '../../lib/theme';
import { useJobStore } from '../../lib/job-store';
import { DEFAULT_SNAPSHOT_VIEW, type AccountFocusIntent, type SnapshotHistoryView, type JournalDraft, type StockContext } from '../../lib/navigation';
import { HistoryPager } from '../../components/HistoryPager';

const SNAPSHOT_LIMIT = 50;

type RegimeRecord = components['schemas']['RegimeRecord'];
type MacroRegimeRecord = components['schemas']['MacroRegimeRecord'];
type ShortTermSentimentRecord = components['schemas']['ShortTermSentimentRecord'];
type RoutingMode = NonNullable<components['schemas']['ScreeningSnapshotResponse']['routing_mode']>;

const BUILTIN_ROUTING_MODES: Record<string, RoutingMode> = {
  a_share_mf_focus_v3: 'macro',
  a_share_st_focus_v2: 'macro',
  cross_asset_etf_rp_v1: 'etf',
};
type Strategy = components['schemas']['StrategyMetadata'];
type SnapshotSummary = components['schemas']['ScreeningSnapshotSummary'];
type Snapshot = components['schemas']['ScreeningSnapshotResponse'];
type Candidate = components['schemas']['ScreeningSnapshotCandidate'];
type ScreeningRun = components['schemas']['ScreeningRunResponse'];
type HoldingAdvisory = components['schemas']['HoldingAdvisory'];
type ExecutionSummary = components['schemas']['ExecutionPlanSummary'];
type TradingAccount = components['schemas']['TradingAccountSummary'];
type CandidateAction = NonNullable<components['schemas']['ScreeningCandidatePatchRequest']['user_action']>;
type ManualRegime = NonNullable<components['schemas']['ScreeningRunRequest']['manual_override']>;
type ScreeningStatus = 'idle' | 'ok' | 'no_regime' | 'cash_only';

function formatMoney(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  const sign = value < 0 ? '-' : '';
  return `${sign}¥${Math.round(Math.abs(value)).toLocaleString()}`;
}

function pickAccountForStrategy(accounts: TradingAccount[], strategyId: string): number | null {
  if (accounts.length === 0) return null;
  const bound = accounts.filter((a) => a.strategy_id === strategyId);
  if (bound.length > 0) {
    return (bound.find((a) => a.is_default) ?? bound[0]!).id;
  }
  const unbound = accounts.filter((a) => !a.strategy_id);
  if (unbound.length > 0) {
    return (unbound.find((a) => a.is_default) ?? unbound[0]!).id;
  }
  return null;
}

interface StrategyGuidance {
  target_exposure: number | null;
  target_positions: number | null;
  max_position_weight: number | null;
  market_vol_20d: number | null;
  sell_rank_buffer: number | null;
  rebalance_period_days: number | null;
  exposure_mode: string | null;
}

const ADVISORY_META: Record<HoldingAdvisory['action'], { label: string; badgeClass: string }> = {
  SELL: { label: '清仓卖出', badgeClass: 'border-status-danger/30 bg-status-danger-soft text-status-danger' },
  TRIM: { label: '部分减仓', badgeClass: 'border-warning/30 bg-warning-soft text-warning-ink' },
  WATCH: { label: '暂观察', badgeClass: 'border-tide/30 bg-tide-soft text-tide-ink' },
  HOLD: { label: '继续持有', badgeClass: 'border-status-ok/30 bg-status-ok-soft text-status-ok' },
};

const SUGGESTED_ACTION_META: Record<NonNullable<Candidate['suggested_action']>, { label: string; badgeClass: string }> = {
  BUY: { label: '建议买入', badgeClass: 'border-rise/30 bg-rise-soft text-rise' },
  BACKUP: { label: '顺延替补', badgeClass: 'border-tide/30 bg-tide-soft text-tide-ink' },
  HELD: { label: '已持仓', badgeClass: 'border-status-ok/30 bg-status-ok-soft text-status-ok' },
  SKIP_INDUSTRY: { label: '行业已满', badgeClass: 'border-line bg-surface-raised text-muted' },
  SKIP_FULL: { label: '槽位已满', badgeClass: 'border-line bg-surface-raised text-muted' },
};

const RISK_WARNING_LABELS: Record<string, string> = {
  SUSPENDED: '停牌',
  LIMIT_DOWN: '跌停',
  ST: 'ST',
  DEEP_LOSS: '大额浮亏',
};

function hasGuidance(guidance: StrategyGuidance | null): guidance is StrategyGuidance {
  if (!guidance) return false;
  return (
    guidance.target_exposure !== null
    || guidance.target_positions !== null
    || guidance.max_position_weight !== null
    || guidance.market_vol_20d !== null
    || guidance.rebalance_period_days !== null
  );
}

function StrategyGuidanceStrip({
  guidance,
  summary,
  accounts,
  selectedAccountId,
  strategyId,
  routingLabel,
  onSelectAccount,
  onOpenAccounts,
}: {
  guidance: StrategyGuidance;
  summary: ExecutionSummary | null;
  accounts: TradingAccount[];
  selectedAccountId: number | null;
  strategyId: string;
  routingLabel?: string | null;
  onSelectAccount: (accountId: number | null) => void;
  onOpenAccounts?: (intent?: AccountFocusIntent) => void;
}) {
  const exposurePct = guidance.target_exposure !== null ? `${Math.round(guidance.target_exposure * 100)}%` : '—';
  const maxPos = guidance.target_positions !== null ? `${guidance.target_positions} 只` : '—';
  const singleCap = guidance.max_position_weight !== null ? `${Math.round(guidance.max_position_weight * 100)}%` : '—';
  const volText = guidance.market_vol_20d !== null ? `${formatNullableNumber(guidance.market_vol_20d * 100, 1)}%` : '—';
  const cycleText = guidance.rebalance_period_days !== null
    ? guidance.sell_rank_buffer !== null
      ? `${guidance.rebalance_period_days} 日 / #${guidance.sell_rank_buffer}`
      : `${guidance.rebalance_period_days} 日`
    : '—';
  const activeAccount = selectedAccountId !== null ? accounts.find((a) => a.id === selectedAccountId) ?? null : null;
  const effectiveNetAsset = summary?.account_capital ?? activeAccount?.current_equity ?? null;
  const currentMv = summary?.current_market_value ?? null;
  const currentCash = summary?.current_cash ?? null;
  const sellProceeds = summary?.estimated_sell_proceeds ?? null;
  const buyBudget = summary?.available_buy_budget ?? null;

  return (
    <div className="border-t border-line bg-surface/40 text-xs tabular-nums text-secondary" aria-label="策略仓位指引">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-5 py-2.5">
        <div className="meta-row">
          <span className="font-semibold text-ink">次日执行指引</span>
          {routingLabel && (
            <>
              <span className="h-3.5 w-px bg-line" aria-hidden="true" />
              <span className="inline-flex items-center rounded border border-tide/30 bg-tide-soft px-1.5 py-0.5 text-xs font-medium text-tide-ink">
                {routingLabel}
              </span>
            </>
          )}
          <span className="h-3.5 w-px bg-line" aria-hidden="true" />
          <span>建议总仓位 <strong className="ml-0.5 font-semibold text-ink">{exposurePct}</strong></span>
          <span className="h-3.5 w-px bg-line" aria-hidden="true" />
          <span>目标持股 <strong className="ml-0.5 font-semibold text-ink">{maxPos}</strong></span>
          <span className="h-3.5 w-px bg-line" aria-hidden="true" />
          <span>单票上限 <strong className="ml-0.5 font-semibold text-ink">{singleCap}</strong></span>
          <span className="h-3.5 w-px bg-line" aria-hidden="true" />
          <span>20日波动率 <strong className="ml-0.5 font-semibold text-ink">{volText}</strong></span>
          <span className="h-3.5 w-px bg-line" aria-hidden="true" />
          <span>调仓 / 缓冲 <strong className="ml-0.5 font-semibold text-ink">{cycleText}</strong></span>
          {summary && (
            <>
              <span className="h-3.5 w-px bg-line" aria-hidden="true" />
              <span>
                持仓 <strong className="font-semibold text-ink">{summary.open_holdings_count ?? 0}</strong>
                {' / '}拟卖 <strong className="font-semibold text-status-danger">{summary.sell_holdings_count ?? 0}</strong>
                {' / '}可新买 <strong className="font-semibold text-rise">{summary.available_buy_slots ?? 0}</strong> 只
              </span>
              {typeof summary.current_exposure === 'number' && Number.isFinite(summary.current_exposure) && (
                <>
                  <span className="h-3.5 w-px bg-line" aria-hidden="true" />
                  <span>
                    实际仓位 <strong className="font-semibold text-ink">{(summary.current_exposure * 100).toFixed(1)}%</strong>
                    {typeof summary.post_sell_exposure === 'number' && Number.isFinite(summary.post_sell_exposure) && summary.post_sell_exposure !== summary.current_exposure
                      ? ` → ${(summary.post_sell_exposure * 100).toFixed(1)}%`
                      : ''}
                  </span>
                </>
              )}
            </>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {accounts.length > 0 ? (
            <>
              <label className="flex items-center gap-1.5 text-xs text-muted">
                <span>执行账户</span>
                <select
                  aria-label="执行账户"
                  className="field-input field-input-compact !min-h-0 !h-7 max-w-[200px]"
                  value={selectedAccountId === null ? '' : String(selectedAccountId)}
                  onChange={(event) => onSelectAccount(event.target.value ? Number(event.target.value) : null)}
                >
                  <option value="">暂不关联账户</option>
                  {accounts.map((acc) => (
                    <option key={acc.id} value={String(acc.id)}>
                      {acc.name}{acc.strategy_id === strategyId ? ' · 已绑定' : acc.strategy_id ? ` · ${acc.strategy_id}` : ''}
                    </option>
                  ))}
                </select>
              </label>
              {activeAccount ? (
                <>
                  <span className="text-xs text-secondary">
                    实际净资产 <strong className="font-semibold text-ink">{formatMoney(effectiveNetAsset)}</strong>
                  </span>
                  {onOpenAccounts && (
                    <button
                      type="button"
                      className="button-secondary button-sm !h-7 !px-2"
                      onClick={() => onOpenAccounts({ accountId: activeAccount.id, action: 'calibrate' })}
                    >
                      账户与校准
                    </button>
                  )}
                </>
              ) : (
                onOpenAccounts && (
                  <button
                    type="button"
                    className="button-secondary button-sm !h-7 !px-2"
                    onClick={() => onOpenAccounts({ action: 'create', strategyId })}
                  >
                    前往账户区绑定
                  </button>
                )
              )}
            </>
          ) : (
            onOpenAccounts && (
              <button
                type="button"
                className="button-secondary button-sm !h-7 !px-2.5 text-tide-ink"
                onClick={() => onOpenAccounts({ action: 'create', strategyId })}
              >
                前往账户区创建账户
              </button>
            )
          )}
        </div>
      </div>

      {activeAccount && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line/60 bg-surface/60 px-5 py-2 text-xs text-secondary">
          <span>持仓市值 <strong className="font-semibold text-ink">{formatMoney(currentMv)}</strong></span>
          <span className="h-3 w-px bg-line" aria-hidden="true" />
          <span>可用现金 <strong className={`font-semibold ${currentCash !== null && currentCash < 0 ? 'text-status-danger' : 'text-ink'}`}>{formatMoney(currentCash)}</strong></span>
          {sellProceeds !== null && sellProceeds > 0 && (
            <>
              <span className="h-3 w-px bg-line" aria-hidden="true" />
              <span>拟卖回笼 <strong className="font-semibold text-status-ok">{formatMoney(sellProceeds)}</strong></span>
            </>
          )}
          <span className="h-3 w-px bg-line" aria-hidden="true" />
          <span>剩余可买预算 <strong className="font-semibold text-rise">{formatMoney(buyBudget)}</strong></span>
          {summary?.last_calibration_date && (
            <>
              <span className="h-3 w-px bg-line" aria-hidden="true" />
              <span className="text-muted">最近校准 {summary.last_calibration_date}</span>
            </>
          )}
        </div>
      )}

      {!activeAccount && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/60 bg-tide-soft/35 px-5 py-2 text-xs text-secondary">
          <span>
            {accounts.length === 0
              ? '尚未配置实盘账户，当前仅展示理论仓位占比；前往「交易复盘与数据中心 → 实盘账户」创建账户后可按实际净资产精确计算可买只数与整手股数。'
              : '当前策略未绑定执行账户，请选择上方账户或前往账户区为该策略新建专属账户。'}
          </span>
        </div>
      )}

      {summary?.capital_warning && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-warning/30 bg-warning-soft px-5 py-2 text-xs font-medium text-warning-ink" role="alert">
          <span>{summary.capital_warning}</span>
          {onOpenAccounts && activeAccount && (
            <button
              type="button"
              className="button-secondary button-sm !h-7 !px-2"
              onClick={() => onOpenAccounts({ accountId: activeAccount.id, action: 'calibrate' })}
            >
              前往校准净资产
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function HoldingAdvisoryPanel({
  advisories,
  strategyId,
  tradeDate,
  ready = true,
  onOpenStock,
  onOpenJournal,
  onRequestClose,
}: {
  advisories: HoldingAdvisory[];
  strategyId: string;
  tradeDate: string;
  ready?: boolean;
  onOpenStock?: (context: StockContext) => void;
  onOpenJournal?: () => void;
  onRequestClose?: (advisory: HoldingAdvisory) => void;
}) {
  const counts = useMemo(() => {
    const result = { SELL: 0, TRIM: 0, WATCH: 0, HOLD: 0 };
    for (const item of advisories) {
      result[item.action] += 1;
    }
    return result;
  }, [advisories]);

  return (
    <section className="panel-surface mb-3 overflow-hidden" aria-labelledby="holding-advisory-title">
      <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-line px-4 py-2.5">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <AlertTriangle size={15} className={counts.SELL > 0 ? 'text-status-danger' : counts.TRIM > 0 ? 'text-warning-ink' : 'text-tide-ink'} aria-hidden="true" />
            <h2 className="text-sm font-semibold text-ink" id="holding-advisory-title">持仓卖出与调仓提醒</h2>
            <span className="text-xs tabular-nums text-muted">{tradeDate}</span>
          </div>
          <p className="mt-0.5 sr-only">
            基于交易台账中未平仓记录与当前策略规则生成，仅供次日开盘人工参考。
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs tabular-nums">
          {counts.SELL > 0 && <span className="rounded-md border border-status-danger/30 bg-status-danger-soft px-2 py-0.5 font-semibold text-status-danger">清仓卖出 {counts.SELL}</span>}
          {counts.TRIM > 0 && <span className="rounded-md border border-warning/30 bg-warning-soft px-2 py-0.5 font-semibold text-warning-ink">部分减仓 {counts.TRIM}</span>}
          {counts.WATCH > 0 && <span className="rounded-md border border-tide/30 bg-tide-soft px-2 py-0.5 font-semibold text-tide-ink">暂观察 {counts.WATCH}</span>}
          {counts.HOLD > 0 && <span className="rounded-md border border-status-ok/30 bg-status-ok-soft px-2 py-0.5 font-semibold text-status-ok">继续持有 {counts.HOLD}</span>}
        </div>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-surface text-xs font-medium text-muted">
            <tr>
              <th className="px-4 py-2">建议</th>
              <th className="px-3 py-2">数量 / 仓位</th>
              <th className="px-3 py-2">标的</th>
              <th className="px-3 py-2 text-right">持仓进度</th>
              <th className="px-3 py-2 text-right">成本 / 现价</th>
              <th className="px-3 py-2 text-right">浮盈</th>
              <th className="px-3 py-2 text-right">排名 / 缓冲线</th>
              <th className="px-3 py-2">理由</th>
              <th className="px-4 py-2">操作</th>
            </tr>
          </thead>
          <tbody>
            {advisories.map((item) => {
              const meta = ADVISORY_META[item.action];
              const retPct = finiteNumber(item.unrealized_return_pct);
              const warnings = item.risk_warnings ?? [];
              const sellRatio = finiteNumber(item.sell_ratio);
              const curWeight = finiteNumber(item.current_weight);
              const suggestedSellShares = typeof item.suggested_sell_shares === 'number' ? item.suggested_sell_shares : null;
              const remainingShares = typeof item.remaining_shares === 'number' ? item.remaining_shares : null;
              const closeLabel = item.action === 'SELL' ? '登记清仓' : item.action === 'TRIM' ? '登记减仓' : '平仓 / 减仓';
              return (
                <tr key={item.trade_id} className="border-t border-line/70 hover:bg-surface/60">
                  <td className="whitespace-nowrap px-4 py-2">
                    <span className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-semibold ${meta.badgeClass}`}>
                      {meta.label}
                    </span>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 tabular-nums">
                    {item.action === 'SELL' ? (
                      <>
                        <div className="font-semibold text-status-danger">清仓 100%</div>
                        <div className="mt-0.5 text-xs text-muted">卖 {formatNullableNumber(item.entry_shares, 0)} 股</div>
                      </>
                    ) : item.action === 'TRIM' ? (
                      suggestedSellShares !== null ? (
                        <>
                          <div className="font-semibold text-warning-ink">
                            减仓 ~{sellRatio !== null ? Math.round(sellRatio * 100) : 0}%
                          </div>
                          <div className="mt-0.5 text-xs text-muted">
                            卖 {formatNullableNumber(suggestedSellShares, 0)} 股 · 留 {formatNullableNumber(remainingShares, 0)} 股
                          </div>
                        </>
                      ) : (
                        <>
                          <div className="font-semibold text-warning-ink">
                            满仓约减 {sellRatio !== null ? Math.round(sellRatio * 100) : 0}%
                          </div>
                          <div className="mt-0.5 text-xs text-muted">未关联账户</div>
                        </>
                      )
                    ) : (
                      <>
                        <div className="font-medium text-ink">不卖（0 股）</div>
                        <div className="mt-0.5 text-xs text-muted">
                          {curWeight !== null ? `当前占比 ${(curWeight * 100).toFixed(1)}%` : `${formatNullableNumber(item.entry_shares, 0)} 股`}
                        </div>
                      </>
                    )}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-semibold text-ink">{item.name ?? '—'}</span>
                      {!item.strategy_linked && (
                        <span className="rounded bg-surface-raised px-1.5 py-0.5 text-xs text-muted">未关联策略</span>
                      )}
                      {warnings.map((code) => (
                        <span key={code} className="rounded bg-status-danger-soft px-1.5 py-0.5 text-xs font-semibold text-status-danger">
                          {RISK_WARNING_LABELS[code] ?? code}
                        </span>
                      ))}
                    </div>
                    <div className="mt-0.5 text-xs tabular-nums text-muted"><span className="font-mono">{item.ts_code}</span> · 买入 {item.entry_date}</div>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">
                    <span className={item.is_rebalance_due ? 'font-semibold text-warning-ink' : 'text-ink'}>
                      {item.holding_trading_days} / {item.rebalance_period_days} 日
                    </span>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-ink">
                    {formatFixedNumber(item.entry_price, 2)} / {formatFixedNumber(item.current_close, 2)}
                  </td>
                  <td className={`whitespace-nowrap px-3 py-2 text-right font-semibold tabular-nums ${changeTone(retPct)}`}>
                    {formatFixedPercent(retPct)}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-ink">
                    {item.current_rank !== null ? `#${item.current_rank}` : '池外'}
                    {item.sell_rank_buffer !== null ? ` / #${item.sell_rank_buffer}` : ''}
                  </td>
                  <td className="min-w-[200px] max-w-[340px] px-3 py-2 leading-5 text-secondary">
                    {item.reason_text}
                  </td>
                  <td className="whitespace-nowrap px-4 py-2">
                    <div className="flex items-center gap-1.5">
                      {onRequestClose && (
                        <button
                          className={item.action === 'SELL' ? 'button-secondary button-sm text-status-danger' : 'button-secondary button-sm'}
                          type="button"
                          disabled={!ready}
                          onClick={() => onRequestClose(item)}
                        >
                          {closeLabel}
                        </button>
                      )}
                      {onOpenStock && (
                        <button
                          className="button-secondary button-sm"
                          type="button"
                          onClick={() => onOpenStock({
                            tsCode: item.ts_code,
                            strategyId,
                            tradeDate,
                            source: 'today',
                            returnTo: 'today',
                          })}
                        >
                          个股归因
                        </button>
                      )}
                      {onOpenJournal && (
                        <button className="button-secondary button-sm" type="button" onClick={onOpenJournal}>
                          台账
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

const MANUAL_REGIMES: Array<{ value: ManualRegime; label: string }> = [
  { value: 'BULL_LARGE', label: '大盘趋势' },
  { value: 'BULL_SMALL', label: '小盘趋势' },
  { value: 'OSC_LARGE', label: '大盘震荡' },
  { value: 'OSC_SMALL', label: '小盘震荡' },
  { value: 'BEAR_RISK_OFF', label: '风险防御' },
];

const OBSERVATIONS: Array<{ key: keyof RegimeRecord; label: string; format: 'rate' | 'percent' | 'ratio' }> = [
  { key: 'breadth_ma20', label: '个股站上 20 日均线', format: 'rate' },
  { key: 'comp_idx_dev', label: '综合指数偏离', format: 'percent' },
  { key: 'comp_ma20_slope', label: '综合指数均线斜率', format: 'percent' },
  { key: 'style_spread_20d', label: '大小盘风格差', format: 'percent' },
  { key: 'mkt_amt_ratio', label: '市场成交额比', format: 'ratio' },
  { key: 'panic_drop_ratio', label: '急跌个股占比', format: 'rate' },
];

const ACTION_PILLS: Array<{ value: CandidateAction | ''; label: string }> = [
  { value: '', label: '无' },
  { value: 'WATCH', label: '关注' },
  { value: 'BOUGHT', label: '已买入' },
  { value: 'SKIPPED', label: '跳过' },
];

const EMPTY_STRATEGIES: Strategy[] = [];
const EMPTY_SNAPSHOTS: SnapshotSummary[] = [];

function finiteNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function pctChange(value: number | null): string {
  if (value === null) return '—';
  const prefix = value > 0 ? '+' : '';
  return `${prefix}${formatFixedNumber(value, 2)}%`;
}

function MetricTile({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: string }) {
  return (
    <div className="kpi-cell">
      <div className="text-xs font-medium text-muted">{label}</div>
      <div className={`mt-1.5 text-lg font-semibold tracking-tight tabular-nums ${tone ?? 'text-ink'}`}>{value}</div>
      {note && <div className="mt-0.5 text-xs text-muted">{note}</div>}
    </div>
  );
}

function StateObservationCard({
  regime,
  macroRegime,
}: {
  regime: RegimeRecord | null;
  macroRegime?: MacroRegimeRecord | null;
}) {
  const [expanded, setExpanded] = useState(false);
  if (!regime) {
    return (
      <section className="panel-surface flex flex-wrap items-center justify-between gap-4 p-5" aria-label="市场状态暂无数据">
        <div className="flex items-start gap-4">
          <div className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-tide-soft text-tide-ink">
            <CalendarDays size={20} strokeWidth={1.6} aria-hidden="true" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-ink">暂无已确认的市场状态</h2>
            <p className="mt-1.5 max-w-xl text-sm leading-6 text-muted">
              请通过顶部栏的“增量同步”补齐本地行情与交易日历，再返回查看最新状态。也可以在生成候选清单时选择人工覆写视角。
            </p>
          </div>
        </div>
        <div className="border-l border-line pl-4 text-xs text-muted">
          <div className="font-semibold text-ink">状态数据来源</div>
          <div className="mt-0.5">本地确认态行情，不使用演示数据</div>
        </div>
      </section>
    );
  }

  return (
    <section className="panel-surface overflow-hidden" aria-labelledby="regime-card-title">
      <div className="flex flex-wrap items-center justify-between gap-2.5 px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 className="sr-only" id="regime-card-title">当前市场状态观测</h2>
          <RegimeBadge regime={regime.confirmed_regime} size="sm" />
          {macroRegime?.macro_regime && (
            <span
              className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-semibold ${
                macroRegime.macro_regime === 'MACRO_BULL'
                  ? 'border-rise/30 bg-rise-soft text-rise'
                  : 'border-warning/40 bg-warning-soft text-warning-ink'
              }`}
            >
              {macroRegimeLabel(macroRegime.macro_regime)}
            </span>
          )}
          <span className="text-xs tabular-nums text-muted">交易日 {regime.trade_date}</span>
        </div>
        <div className="meta-row tabular-nums">
          <span>
            原始判断 <strong className="ml-1 font-medium text-ink">{regimeLabel(regime.raw_regime)}</strong>
          </span>
          <span className="h-3.5 w-px bg-line" aria-hidden="true" />
          <span>
            持续 <strong className="mx-0.5 font-medium text-ink">{formatNullableNumber(regime.days_in_regime, 0)}</strong> 日
          </span>
          <span className="h-3.5 w-px bg-line" aria-hidden="true" />
          <span className={`inline-flex items-center gap-1 font-medium ${regime.is_circuit_breaker ? 'text-status-danger' : 'text-status-ok'}`}>
            <ShieldCheck size={14} strokeWidth={1.6} aria-hidden="true" />
            {regime.is_circuit_breaker ? '熔断保护' : '未触发熔断'}
          </span>
          <span className="h-3.5 w-px bg-line" aria-hidden="true" />
          <span className={`font-medium ${regime.cooldown_remaining > 0 ? 'text-warning-ink' : 'text-secondary'}`}>
            冷却倒计时 {formatNullableNumber(regime.cooldown_remaining, 0)} 日
          </span>
          <button
            type="button"
            aria-expanded={expanded}
            onClick={() => setExpanded((value) => !value)}
            className="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-medium text-tide-ink transition-colors hover:bg-tide-soft"
          >
            <span>{expanded ? '收起指标' : '观测指标 (6)'}</span>
            <ChevronDown size={14} className={`transition-transform duration-150 ${expanded ? 'rotate-180' : ''}`} aria-hidden="true" />
          </button>
        </div>
      </div>
      {expanded && (
        <div className="grid grid-cols-2 gap-px border-t border-line bg-line sm:grid-cols-3 lg:grid-cols-6">
          {OBSERVATIONS.map((item) => {
            const raw = regime[item.key];
            const numeric = finiteNumber(raw);
            const formatted = item.format === 'rate'
              ? formatRatePercent(numeric)
              : item.format === 'percent'
                ? formatPercent(numeric)
                : numeric === null ? '—' : `${formatNullableNumber(numeric, 2)}×`;
            return (
              <MetricTile
                label={item.label}
                value={formatted}
                tone={item.key === 'panic_drop_ratio' ? 'text-warning-ink' : 'text-ink'}
                key={item.key}
              />
            );
          })}
        </div>
      )}
    </section>
  );
}

function ShortTermSentimentCard({
  sentiment,
  gateActive,
}: {
  sentiment: ShortTermSentimentRecord;
  gateActive: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const lu = formatNullableNumber(sentiment.limit_up_count, 0);
  const ld = formatNullableNumber(sentiment.limit_down_count, 0);
  const ludRatio = finiteNumber(sentiment.limit_up_down_ratio);
  const amtRatio = finiteNumber(sentiment.mkt_amt_ratio);
  const maxPos = sentiment.suggested_max_positions;
  const singlePct = Math.round(sentiment.suggested_single_weight * 100);
  const totalPct = Math.round(sentiment.suggested_total_exposure * 100);
  const isCashDefense = sentiment.short_term_state === 'ST_CASH_DEFENSE';
  const stateTone = sentiment.short_term_state === 'ST_BULL_ACTIVE'
    ? 'border-rise/40 bg-rise-soft text-rise'
    : isCashDefense
      ? 'border-warning/60 bg-warning-soft px-2.5 font-bold text-warning-ink'
      : 'border-tide/40 bg-tide-soft text-tide-ink';

  return (
    <section
      className={`panel-surface overflow-hidden ${isCashDefense ? 'border-l-[3px] border-l-warning' : ''}`}
      aria-labelledby="short-term-sentiment-title"
    >
      <div className="flex flex-wrap items-center justify-between gap-2.5 px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-sm font-semibold text-ink" id="short-term-sentiment-title">
            {gateActive ? '短线情绪门控' : '短线情绪参考'}
          </h2>
          <span className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-semibold ${stateTone}`}>
            {isCashDefense && <ShieldAlert size={13} aria-hidden="true" />}
            {shortTermStateLabel(sentiment.short_term_state)}
          </span>
          {!gateActive && (
            <span className="rounded-md border border-line bg-surface px-2 py-0.5 text-xs text-muted">
              当前策略未启用 · 仅作温度参考
            </span>
          )}
          {sentiment.is_panic_veto && (
            <span className="inline-flex items-center gap-1 rounded-md border border-status-danger/30 bg-status-danger-soft px-2 py-0.5 text-xs font-semibold text-status-danger">
              <AlertTriangle size={12} aria-hidden="true" />
              恐慌一票否决
            </span>
          )}
        </div>
        <div className="meta-row tabular-nums">
          <span>
            溢价 <strong className={`font-semibold ${changeTone(finiteNumber(sentiment.prev_limit_up_premium))}`}>{formatPercent(finiteNumber(sentiment.prev_limit_up_premium))}</strong>
          </span>
          <span className="h-3.5 w-px bg-line" aria-hidden="true" />
          <span>
            涨跌停 <strong className="font-semibold text-ink">{lu} / {ld}</strong>
          </span>
          {gateActive && (
            <>
              <span className="h-3.5 w-px bg-line" aria-hidden="true" />
              <span>
                上限 <strong className="mx-0.5 font-medium text-ink">{maxPos}</strong> 只
              </span>
              <span className="h-3.5 w-px bg-line" aria-hidden="true" />
              <span>
                单票 ≤ <strong className="mx-0.5 font-medium text-ink">{singlePct}%</strong>
              </span>
              <span className="h-3.5 w-px bg-line" aria-hidden="true" />
              <span>
                总仓位 ≤ <strong className="mx-0.5 font-medium text-ink">{totalPct}%</strong>
              </span>
            </>
          )}
          <button
            type="button"
            aria-expanded={expanded}
            onClick={() => setExpanded((value) => !value)}
            className="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-medium text-tide-ink transition-colors hover:bg-tide-soft"
          >
            <span>{expanded ? '收起明细' : '情绪明细 (5)'}</span>
            <ChevronDown size={14} className={`transition-transform duration-150 ${expanded ? 'rotate-180' : ''}`} aria-hidden="true" />
          </button>
        </div>
      </div>
      {expanded && (
        <div className="grid grid-cols-2 gap-px border-t border-line bg-line sm:grid-cols-3 lg:grid-cols-5">
          <MetricTile
            label="昨日涨停溢价"
            value={formatPercent(finiteNumber(sentiment.prev_limit_up_premium))}
            tone={changeTone(finiteNumber(sentiment.prev_limit_up_premium))}
          />
          <MetricTile
            label="涨停 / 跌停"
            value={`${lu} / ${ld}`}
            {...(ludRatio === null ? {} : { note: `强弱比 ${formatNullableNumber(ludRatio, 2)}×` })}
          />
          <MetricTile
            label="全市场红盘率"
            value={formatRatePercent(finiteNumber(sentiment.up_stock_ratio))}
          />
          <MetricTile
            label="站上 5 日线"
            value={formatRatePercent(finiteNumber(sentiment.breadth_ma5))}
          />
          <MetricTile
            label="成交额比"
            value={amtRatio === null ? '—' : `${formatNullableNumber(amtRatio, 2)}×`}
          />
        </div>
      )}
    </section>
  );
}

function ContributionDock({ candidate, snapshot, onClose, onUpdateCandidate, onOpenStock, onCreateJournalDraft }: {
  candidate: Candidate;
  snapshot?: Snapshot;
  onClose: () => void;
  onUpdateCandidate: (patch: { user_action: CandidateAction | null; user_note: string | null }) => Promise<void>;
  onOpenStock?: (context: StockContext) => void;
  onCreateJournalDraft?: (draft: JournalDraft) => void;
}) {
  const { resolved } = useTheme();
  const palette = useMemo(() => getChartPalette(resolved), [resolved]);
  const dialogRef = useRef<HTMLElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const [userAction, setUserAction] = useState<CandidateAction | ''>((candidate.user_action as CandidateAction | null) ?? '');
  const [userNote, setUserNote] = useState(candidate.user_note ?? '');
  const [savingAction, setSavingAction] = useState(false);
  const [actionError, setActionError] = useState<ApiError | null>(null);

  useEffect(() => {
    setUserAction((candidate.user_action as CandidateAction | null) ?? '');
    setUserNote(candidate.user_note ?? '');
    setActionError(null);
  }, [candidate.ts_code, candidate.user_action, candidate.user_note]);

  const entries = useMemo(
    () => Object.entries(candidate.factor_breakdown).sort(
      (left, right) => (finiteNumber(right[1].contribution) ?? 0) - (finiteNumber(left[1].contribution) ?? 0),
    ),
    [candidate.factor_breakdown],
  );
  const contributions = entries.map(([, item]) => finiteNumber(item.contribution));
  const finiteContributions = contributions.filter((value): value is number => value !== null);
  const minValue = finiteContributions.length ? Math.min(0, ...finiteContributions) : -1;
  const maxValue = finiteContributions.length ? Math.max(0, ...finiteContributions) : 1;
  const padding = maxValue === minValue ? 1 : (maxValue - minValue) * 0.12;
  const chartOption = useMemo<EChartsOption>(() => ({
    animation: false,
    grid: { left: 12, right: 20, top: 14, bottom: 22, containLabel: true },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: palette.tooltipBg,
      borderColor: palette.tooltipBorder,
      textStyle: { color: palette.tooltipText, fontSize: 12 },
      extraCssText: `box-shadow: ${palette.tooltipShadow};`,
      formatter: (input: unknown) => {
        const params = Array.isArray(input) ? input as Array<{ axisValue?: unknown; dataIndex?: unknown; value?: unknown; data?: unknown }> : [];
        const first = params[0];
        const index = typeof first?.dataIndex === 'number' ? first.dataIndex : -1;
        const entry = entries[index];
        const factorId = entry?.[0] ?? String(first?.axisValue ?? '');
        const label = factorLabel(factorId);
        const header = label === factorId
          ? `<strong>${escapeHtml(factorId)}</strong>`
          : `<strong>${escapeHtml(label)}</strong> <span style="opacity:.72">(${escapeHtml(factorId)})</span>`;
        const raw = first?.value ?? (typeof first?.data === 'object' && first.data !== null && 'value' in first.data ? (first.data as { value?: unknown }).value : first?.data);
        const amount = finiteNumber(raw);
        return `${header}<br/>加权贡献：${formatNullableNumber(amount, 3)}`;
      },
    },
    xAxis: {
      type: 'value',
      min: minValue - padding,
      max: maxValue + padding,
      axisLabel: { color: palette.axisLabel, hideOverlap: true, showMinLabel: false, showMaxLabel: false },
      splitLine: { lineStyle: { color: palette.splitLine } },
    },
    yAxis: {
      type: 'category',
      data: entries.map(([factor]) => factorLabel(factor)),
      inverse: true,
      axisLabel: { color: palette.axisLabelStrong },
      axisLine: { lineStyle: { color: palette.axisLine } },
    },
    series: [{
      name: '加权贡献',
      type: 'bar',
      barMaxWidth: 20,
      data: entries.map(([, item]) => {
        const contribution = finiteNumber(item.contribution);
        return {
          value: contribution,
          itemStyle: {
            color: contribution === null ? palette.neutral : contribution >= 0 ? palette.rise : palette.fall,
            borderRadius: contribution !== null && contribution < 0 ? [4, 0, 0, 4] : [0, 4, 4, 0],
          },
        };
      }),
      markLine: {
        silent: true,
        symbol: 'none',
        label: { show: false },
        lineStyle: { color: palette.zeroLine, type: 'dashed' },
        data: [{ xAxis: 0 }],
      },
    }],
  }), [entries, maxValue, minValue, padding, palette]);
  const chartRef = useECharts(chartOption);

  const saveAction = async () => {
    if (savingAction || userNote.length > 500) return;
    setSavingAction(true);
    setActionError(null);
    try {
      await onUpdateCandidate({ user_action: userAction || null, user_note: userNote || null });
    } catch (cause) {
      setActionError(cause instanceof ApiRequestError ? cause.apiError : {
        code: 'INTERNAL_ERROR',
        message: '保存候选标记失败，请稍后重试。',
        details: null,
      });
    } finally {
      setSavingAction(false);
    }
  };

  useEffect(() => {
    closeButtonRef.current?.focus();
  }, []);

  useEffect(() => {
    const handleKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || document.querySelector('dialog[open]')) return;
      if (event.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKey);
    return () => window.removeEventListener('keydown', handleKey);
  }, [onClose]);

  return (
    <aside
      ref={dialogRef}
      className="panel-surface flex flex-col overflow-hidden lg:sticky lg:top-4 lg:max-h-[calc(100vh-92px)]"
      role="dialog"
      aria-modal="false"
      aria-labelledby="attribution-title"
    >
      <div className="flex items-start justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-baseline gap-2">
            <h2 className="text-base font-semibold text-ink" id="attribution-title">{candidate.name ?? '未命名证券'}</h2>
            <span className="font-mono text-xs text-muted">{candidate.ts_code}</span>
          </div>
          <p className="mt-0.5 text-xs tabular-nums text-muted">
            排名 #{formatNullableNumber(candidate.rank_no, 0)} · 综合分 {formatFixedNumber(candidate.total_score, 3)}
            {candidate.close !== null && candidate.close !== undefined ? ` · 收 ¥${formatFixedNumber(candidate.close, 2)}` : ''}
          </p>
        </div>
        <button ref={closeButtonRef} className="icon-button shrink-0" type="button" aria-label="关闭因子归因抽屉" onClick={onClose}>
          <X size={16} aria-hidden="true" />
        </button>
      </div>
      {snapshot && (onOpenStock || onCreateJournalDraft) && (
        <div className="flex flex-wrap items-center gap-2 border-b border-line bg-surface/40 px-4 py-2">
          {onOpenStock && (
            <button
              type="button"
              className="button-secondary button-sm"
              onClick={() => onOpenStock({
                tsCode: candidate.ts_code,
                snapshotId: snapshot.id,
                strategyId: snapshot.strategy_id,
                tradeDate: snapshot.trade_date,
                source: 'today',
                returnTo: 'today',
              })}
            >
              <Activity size={13} aria-hidden="true" />
              查看个股详情
            </button>
          )}
          {onCreateJournalDraft && (
            <button
              type="button"
              className="button-secondary button-sm"
              onClick={() => onCreateJournalDraft({
                tsCode: candidate.ts_code,
                snapshotId: snapshot.id,
                signalDate: snapshot.trade_date,
              })}
            >
              <Plus size={13} aria-hidden="true" />
              登记交易
            </button>
          )}
          <span className="ml-auto text-xs text-muted">↑ / ↓ 切换候选</span>
        </div>
      )}

      <div className="flex-1 divide-y divide-line overflow-y-auto">
        <div className="p-5">
          <div className="mb-2 flex items-center gap-2">
            <BarChart3 size={15} strokeWidth={1.6} className="text-muted" aria-hidden="true" />
            <h3 className="text-xs font-semibold text-ink">各因子加权贡献</h3>
          </div>
          {entries.length === 0 ? (
            <div className="flex h-44 items-center justify-center rounded-xl bg-surface text-xs text-muted">该候选没有因子归因记录</div>
          ) : (
            <div className="h-[260px] w-full" ref={chartRef} role="img" aria-label={`${candidate.name ?? candidate.ts_code} 因子加权贡献图`} />
          )}
        </div>

        <div className="p-5">
          <div className="mb-2.5 flex items-center gap-2">
            <Layers3 size={15} strokeWidth={1.6} className="text-muted" aria-hidden="true" />
            <h3 className="text-xs font-semibold text-ink">原始值、截面百分位与贡献</h3>
          </div>
          <div className="overflow-x-auto border-t border-line">
            <table className="w-full text-left text-xs tabular-nums">
              <thead className="bg-surface/60 text-xs text-muted">
                <tr>
                  <th className="px-2 py-2">因子</th>
                  <th className="px-2 py-2 text-right">原始值</th>
                  <th className="px-2 py-2 text-right">截面百分位</th>
                  <th className="px-2 py-2 text-right">加权贡献</th>
                </tr>
              </thead>
              <tbody>
                {entries.map(([factor, attribution]) => {
                  const label = factorLabel(factor);
                  return (
                    <tr className="border-t border-line/70" key={factor}>
                      <td className="px-2 py-2">
                        <div className="font-medium text-ink">{label}</div>
                        {label !== factor && <div className="font-mono text-xs text-muted">{factor}</div>}
                      </td>
                      <td className="px-2 py-2 text-right">{formatFixedNumber(finiteNumber(attribution.raw), 4)}</td>
                      <td className="px-2 py-2 text-right">
                        {attribution.percentile === null || attribution.percentile === undefined ? '—' : `${formatNullableNumber(finiteNumber(attribution.percentile), 1)}%`}
                      </td>
                      <td className={`px-2 py-2 text-right font-medium ${changeTone(finiteNumber(attribution.contribution))}`}>
                        {formatFixedNumber(finiteNumber(attribution.contribution), 3)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

        <section className="p-5" aria-labelledby="candidate-action-title">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-semibold text-ink" id="candidate-action-title">人工研究标记与备注</span>
            <div className="segmented" role="group" aria-label="快捷标记">
              {ACTION_PILLS.map((pill) => (
                <button
                  key={pill.value || 'none'}
                  type="button"
                  className={`segmented-btn ${userAction === pill.value ? 'segmented-btn-active' : ''}`}
                  aria-pressed={userAction === pill.value}
                  onClick={() => setUserAction(pill.value)}
                >
                  {pill.label}
                </button>
              ))}
            </div>
          </div>

          <label className="field-label mt-3">
            备注
            <textarea
              className="field-input min-h-20 resize-y py-2"
              value={userNote}
              maxLength={500}
              onChange={(event) => setUserNote(event.target.value)}
              placeholder="记录关注理由或复盘备注（最多 500 字）"
            />
          </label>
          <div className="mt-2.5 flex items-center justify-between gap-2">
            <span className="text-xs tabular-nums text-muted">
              {userNote.length > 500 ? '备注不能超过 500 字' : `${userNote.length}/500 · 保存至当前快照`}
            </span>
            <button className="button-secondary button-sm" type="button" onClick={() => void saveAction()} disabled={savingAction || userNote.length > 500}>
              {savingAction ? '正在保存…' : '保存标记'}
            </button>
          </div>
          {actionError && <div className="mt-3"><ErrorBanner error={actionError} /></div>}
        </section>

        <div className="flex items-center gap-2 bg-surface/40 px-5 py-3 text-xs leading-5 text-muted">
          <CircleHelp size={14} className="shrink-0" aria-hidden="true" />
          百分位与贡献均来自该交易日截面评分，不跨日期填充。
        </div>
      </div>
    </aside>
  );
}

function CandidateRow({
  candidate,
  snapshot,
  maxScore,
  selected,
  markOpen,
  openUpward,
  ready = true,
  activeAccountId = null,
  onToggleMark,
  onCloseMark,
  onSelect,
  onOpenStock,
  onCreateJournalDraft,
  onQuickBuy,
  onUpdateCandidate,
}: {
  candidate: Candidate;
  snapshot: Snapshot;
  maxScore: number;
  selected: boolean;
  markOpen: boolean;
  openUpward: boolean;
  ready?: boolean;
  activeAccountId?: number | null;
  onToggleMark: () => void;
  onCloseMark: () => void;
  onSelect: (row: HTMLTableRowElement) => void;
  onOpenStock?: (context: StockContext) => void;
  onCreateJournalDraft?: (draft: JournalDraft) => void;
  onQuickBuy?: (candidate: Candidate) => void;
  onUpdateCandidate: (candidate: Candidate, patch: { user_action: CandidateAction | null; user_note: string | null }) => Promise<void>;
}) {
  const overview = Object.entries(candidate.factor_breakdown).slice(0, 2);
  const stockContext: StockContext = { tsCode: candidate.ts_code, snapshotId: snapshot.id, strategyId: snapshot.strategy_id, tradeDate: snapshot.trade_date, source: 'today', returnTo: 'today' };
  const [userAction, setUserAction] = useState<CandidateAction | ''>(candidate.user_action === 'WATCH' || candidate.user_action === 'BOUGHT' || candidate.user_action === 'SKIPPED' ? candidate.user_action : '');
  const [userNote, setUserNote] = useState(candidate.user_note ?? '');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  const stopRowClick = (event: React.MouseEvent<HTMLElement>) => event.stopPropagation();

  useEffect(() => {
    setUserAction(candidate.user_action === 'WATCH' || candidate.user_action === 'BOUGHT' || candidate.user_action === 'SKIPPED' ? candidate.user_action : '');
    setUserNote(candidate.user_note ?? '');
  }, [candidate.user_action, candidate.user_note]);

  useEffect(() => {
    if (!markOpen) return;
    const handlePointerDown = (event: MouseEvent) => {
      if (popoverRef.current && !popoverRef.current.contains(event.target as Node)) {
        onCloseMark();
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        onCloseMark();
      }
    };
    document.addEventListener('mousedown', handlePointerDown);
    window.addEventListener('keydown', handleKeyDown, true);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      window.removeEventListener('keydown', handleKeyDown, true);
    };
  }, [markOpen, onCloseMark]);

  const saveInlineMark = async () => {
    setSaving(true);
    setSaveError(null);
    try {
      await onUpdateCandidate(candidate, { user_action: userAction || null, user_note: userNote || null });
      onCloseMark();
    } catch (cause) {
      setSaveError(cause instanceof ApiRequestError ? cause.apiError.message : '保存候选标记失败，请稍后重试。');
    } finally {
      setSaving(false);
    }
  };

  const scoreValue = finiteNumber(candidate.total_score);
  const scoreRatio = scoreValue !== null && maxScore > 0 ? Math.max(8, Math.min(100, (scoreValue / maxScore) * 100)) : 0;
  const actionMeta = candidate.suggested_action ? SUGGESTED_ACTION_META[candidate.suggested_action] : null;
  const suggestedWeight = finiteNumber(candidate.suggested_weight);
  const suggestedShares = typeof candidate.suggested_shares === 'number' ? candidate.suggested_shares : null;
  const suggestedAmount = finiteNumber(candidate.suggested_amount);
  const hasLimitUpTag = Array.isArray(candidate.risk_tags) && candidate.risk_tags.includes('CLOSE_LIMIT_UP');

  return (
    <tr
      data-candidate-code={candidate.ts_code}
      className={`group cursor-pointer border-t border-line/70 transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-tide ${selected ? 'bg-tide-soft/60' : 'hover:bg-surface'}`}
      onClick={(event) => onSelect(event.currentTarget)}
      onKeyDown={(event) => {
        if (event.target !== event.currentTarget) return;
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onSelect(event.currentTarget);
        } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
          event.preventDefault();
          const sibling = event.key === 'ArrowDown'
            ? event.currentTarget.nextElementSibling
            : event.currentTarget.previousElementSibling;
          if (sibling instanceof HTMLTableRowElement) {
            sibling.focus();
            if (selected) onSelect(sibling);
          }
        }
      }}
      tabIndex={0}
      aria-haspopup="dialog"
      aria-label={`查看 ${candidate.name ?? candidate.ts_code} 的因子归因`}
    >
      <td className={`px-3 py-3 ${selected ? 'border-l-[3px] border-l-tide' : ''}`}>
        <span className={`inline-flex size-6 items-center justify-center rounded-md text-xs font-semibold tabular-nums ${selected ? 'bg-tide text-tide-on' : 'bg-surface text-secondary'}`}>
          {candidate.rank_no}
        </span>
      </td>
      <td className="whitespace-nowrap px-3 py-2" title={candidate.action_reason ?? undefined}>
        <div className="flex flex-wrap items-center gap-1.5">
          {actionMeta ? (
            <span className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-semibold ${actionMeta.badgeClass}`}>
              {actionMeta.label}
            </span>
          ) : (
            <span className="text-muted">—</span>
          )}
          {hasLimitUpTag && (
            <span className="rounded bg-status-danger-soft px-1.5 py-0.5 text-xs font-semibold text-status-danger">
              收盘涨停
            </span>
          )}
        </div>
      </td>
      <td className="whitespace-nowrap px-3 py-3 text-right tabular-nums" title={candidate.action_reason ?? undefined}>
        {suggestedWeight !== null ? (
          <div className="font-semibold text-ink">{(suggestedWeight * 100).toFixed(1)}%</div>
        ) : (
          <div className="text-muted">—</div>
        )}
        {suggestedShares !== null && suggestedShares > 0 ? (
          <div className="mt-0.5 text-xs text-muted">
            约 {formatNullableNumber(suggestedShares, 0)} 股
            {suggestedAmount !== null && suggestedAmount > 0 ? ` · ¥${Math.round(suggestedAmount).toLocaleString()}` : ''}
          </div>
        ) : candidate.suggested_action === 'BUY' && suggestedShares === 0 ? (
          <div className="mt-0.5 text-xs text-warning-ink">资金不足 1 手</div>
        ) : null}
      </td>
      <td className="whitespace-nowrap px-3 py-3">
        <div className="flex items-center gap-2">
          <span className="font-semibold text-ink">{candidate.name ?? '—'}</span>
          {candidate.user_action && (
            <span className="text-xs font-medium text-tide-ink">
              {{ WATCH: '关注', BOUGHT: '已买入', SKIPPED: '跳过' }[candidate.user_action] ?? '已标记'}
            </span>
          )}
        </div>
        <div className="mt-0.5 font-mono text-xs text-muted">{candidate.ts_code}</div>
      </td>
      <td className="whitespace-nowrap px-3 py-3 text-xs text-muted">{candidate.industry_l1 ?? '—'}</td>
      <td className="whitespace-nowrap px-3 py-3 text-right tabular-nums text-ink">{formatFixedNumber(candidate.close, 2)}</td>
      <td className={`whitespace-nowrap px-3 py-3 text-right tabular-nums ${changeTone(candidate.pct_chg)}`}>{pctChange(candidate.pct_chg)}</td>
      <td className="whitespace-nowrap px-3 py-3 text-right">
        <div className="inline-flex items-center justify-end gap-2">
          <span className="score-bar hidden h-1.5 w-10 overflow-hidden rounded-full bg-surface-raised sm:inline-block" aria-hidden="true">
            <span className="block h-full rounded-full bg-tide/75" style={{ width: `${scoreRatio}%` }} />
          </span>
          <span className="font-semibold tabular-nums text-ink">{formatFixedNumber(candidate.total_score, 3)}</span>
        </div>
      </td>
      <td className="candidate-overview min-w-[160px] px-3 py-3">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs tabular-nums text-muted">
          {overview.length === 0 ? (
            <span>—</span>
          ) : (
            overview.map(([factor, attribution]) => (
              <span key={factor} title={factor}>
                {factorLabel(factor)}{' '}
                <strong className={`font-semibold ${changeTone(finiteNumber(attribution.contribution))}`}>
                  {formatNullableNumber(finiteNumber(attribution.contribution), 2)}
                </strong>
              </span>
            ))
          )}
        </div>
      </td>
      <td className="px-3 py-2">
        <div className="flex items-center gap-0.5">
          <button
            className="icon-button !min-h-7 !min-w-7 text-secondary opacity-90 transition-opacity hover:bg-surface-raised hover:text-ink hover:opacity-100 group-hover:opacity-100 group-focus-within:opacity-100"
            type="button"
            title="个股归因"
            onClick={(event) => { stopRowClick(event); onOpenStock?.(stockContext); }}
          >
            <Activity size={14} aria-hidden="true" />
            <span className="sr-only">个股归因</span>
          </button>
          <button
            className="button-secondary button-sm !h-7 !px-2 mr-1"
            type="button"
            title="登记买入"
            disabled={!ready}
            onClick={(event) => { stopRowClick(event); onQuickBuy?.(candidate); }}
          >
            登记买入
          </button>
          <button
            className="icon-button !min-h-7 !min-w-7 text-secondary opacity-90 transition-opacity hover:bg-surface-raised hover:text-ink hover:opacity-100 group-hover:opacity-100 group-focus-within:opacity-100"
            type="button"
            title="记一笔交易"
            onClick={(event) => { stopRowClick(event); onCreateJournalDraft?.({ tsCode: candidate.ts_code, snapshotId: snapshot.id, signalDate: snapshot.trade_date, ...(activeAccountId !== null ? { accountId: activeAccountId } : {}) }); }}
          >
            <Plus size={14} aria-hidden="true" />
            <span className="sr-only">记一笔交易</span>
          </button>
          <div className="relative" ref={popoverRef} onClick={stopRowClick}>
            <button
              type="button"
              title="行内标记"
              aria-expanded={markOpen}
              onClick={(event) => {
                stopRowClick(event);
                setSaveError(null);
                onToggleMark();
              }}
              className={`icon-button !min-h-7 !min-w-7 transition-opacity ${markOpen || candidate.user_action ? 'bg-tide-soft text-tide-ink opacity-100' : 'text-secondary opacity-90 hover:bg-surface-raised hover:text-ink hover:opacity-100 group-hover:opacity-100 group-focus-within:opacity-100'}`}
            >
              <Tag size={14} aria-hidden="true" />
              <span className="sr-only">行内标记</span>
            </button>
            {markOpen && (
              <div className={`absolute right-0 z-20 w-60 rounded-xl border border-line bg-panel p-3 shadow-panel ${openUpward ? 'bottom-full mb-1.5' : 'top-full mt-1.5'}`}>
                <div className="mb-2 flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-ink">快捷标记</span>
                  <button
                    type="button"
                    aria-label="关闭行内标记"
                    className="rounded p-0.5 text-muted hover:bg-surface hover:text-ink"
                    onClick={(event) => {
                      stopRowClick(event);
                      onCloseMark();
                    }}
                  >
                    <X size={14} aria-hidden="true" />
                  </button>
                </div>
                <label className="field-label">
                  个人标记
                  <select className="field-input !min-h-9" aria-label={`个人标记 ${candidate.ts_code}`} value={userAction} onChange={(event) => setUserAction(event.target.value as CandidateAction | '')} onClick={stopRowClick}>
                    <option value="">无标记</option>
                    <option value="WATCH">关注</option>
                    <option value="BOUGHT">已买入</option>
                    <option value="SKIPPED">跳过</option>
                  </select>
                </label>
                <label className="field-label mt-2">
                  备注
                  <input className="field-input !min-h-9" aria-label={`候选备注 ${candidate.ts_code}`} value={userNote} maxLength={500} onChange={(event) => setUserNote(event.target.value)} onClick={stopRowClick} />
                </label>
                {saveError && <p className="mt-2 text-xs text-status-danger" role="alert">{saveError}</p>}
                <button className="button-secondary button-sm mt-2 w-full" type="button" disabled={saving || userNote.length > 500} onClick={(event) => { stopRowClick(event); void saveInlineMark(); }}>
                  {saving ? '正在保存…' : '保存标记与备注'}
                </button>
              </div>
            )}
          </div>
        </div>
      </td>
    </tr>
  );
}

function BoundaryCard({ status, onChooseOverride }: { status: 'no_regime' | 'cash_only'; onChooseOverride: () => void }) {
  if (status === 'cash_only') {
    return (
      <div className="flex items-start gap-4 rounded-xl border border-status-ok/30 bg-status-ok-soft p-5" role="status">
        <div className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-panel text-status-ok">
          <ShieldCheck size={20} aria-hidden="true" />
        </div>
        <div>
          <h2 className="text-sm font-semibold text-ink">本次策略配置为空仓</h2>
          <p className="mt-1 text-xs leading-5 text-secondary">该策略在本次市场视角下采用空仓配置，不生成排名候选。</p>
        </div>
      </div>
    );
  }
  return (
    <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-warning/30 bg-warning-soft p-5" role="status">
      <div className="flex items-start gap-3">
        <AlertTriangle className="mt-0.5 shrink-0 text-warning" size={19} aria-hidden="true" />
        <div>
          <h2 className="text-sm font-semibold text-ink">当前日期没有有效市场状态</h2>
          <p className="mt-1 text-xs leading-5 text-secondary">检查该日的行情与状态数据是否已同步，或使用人工覆写视角继续生成候选。</p>
        </div>
      </div>
      <button className="button-secondary button-sm" type="button" onClick={onChooseOverride}>选择人工覆写视角</button>
    </div>
  );
}

export function TodayDashboardPage({
  historyView,
  onHistoryViewChange,
  selectedSnapshotId: controlledSelectedSnapshotId,
  onSelectedSnapshotIdChange,
  onOpenStock,
  onCreateJournalDraft,
  onOpenJournal,
  onOpenAccounts,
}: {
  historyView?: SnapshotHistoryView;
  onHistoryViewChange?: (view: SnapshotHistoryView) => void;
  selectedSnapshotId?: number | null;
  onSelectedSnapshotIdChange?: (snapshotId: number | null) => void;
  onOpenStock?: (context: StockContext) => void;
  onCreateJournalDraft?: (draft: JournalDraft) => void;
  onOpenJournal?: () => void;
  onOpenAccounts?: (intent?: AccountFocusIntent) => void;
} = {}) {
  const { engine } = useJobStore();
  const ready = engine.status === 'READY';
  const queryClient = useQueryClient();
  const [localView, setLocalView] = useState(DEFAULT_SNAPSHOT_VIEW);
  const { strategyId, offset } = historyView ?? localView;
  const setHistoryView = onHistoryViewChange ?? setLocalView;
  const mounted = useRef(false);
  useLayoutEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const [tradeDate, setTradeDate] = useState('');
  const [manualOverride, setManualOverride] = useState<ManualRegime | ''>('');
  const [localSelectedSnapshotId, setLocalSelectedSnapshotId] = useState<number | null>(null);
  const selectedSnapshotId = controlledSelectedSnapshotId === undefined ? localSelectedSnapshotId : controlledSelectedSnapshotId;
  const setSelectedSnapshotId = (snapshotId: number | null) => {
    if (controlledSelectedSnapshotId === undefined) setLocalSelectedSnapshotId(snapshotId);
    onSelectedSnapshotIdChange?.(snapshotId);
  };
  const [screeningStatus, setScreeningStatus] = useState<ScreeningStatus>('idle');
  const [lastRun, setLastRun] = useState<ScreeningRun | null>(null);
  const [screeningError, setScreeningError] = useState<ApiError | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [selectedCandidateCode, setSelectedCandidateCode] = useState<string | null>(null);
  const [openMarkCode, setOpenMarkCode] = useState<string | null>(null);
  const [selectedAccountId, setSelectedAccountId] = useState<number | null>(null);
  const manualAccountChoiceRef = useRef<Record<string, number | null>>({});
  const [quickCloseTarget, setQuickCloseTarget] = useState<HoldingAdvisory | null>(null);
  const [quickBuyTarget, setQuickBuyTarget] = useState<Candidate | null>(null);
  const [quickFormDate, setQuickFormDate] = useState('');
  const [quickFormPrice, setQuickFormPrice] = useState('');
  const [quickFormShares, setQuickFormShares] = useState('');
  const [quickFormNote, setQuickFormNote] = useState('');
  const [quickFormError, setQuickFormError] = useState<string | null>(null);
  const [quickFormSaving, setQuickFormSaving] = useState(false);
  const [batchBuyOpen, setBatchBuyOpen] = useState(false);
  const [batchBuyDate, setBatchBuyDate] = useState('');
  const [batchBuyRows, setBatchBuyRows] = useState<Array<{ ts_code: string; name: string | null; checked: boolean; price: string; shares: string }>>([]);
  const [batchBuyError, setBatchBuyError] = useState<string | null>(null);
  const [batchBuySaving, setBatchBuySaving] = useState(false);
  const candidateTriggerRef = useRef<HTMLTableRowElement | null>(null);
  const didPrefillDate = useRef(false);

  const accountsQuery = useQuery({
    queryKey: ['trading-accounts'],
    queryFn: () => requireApiData(window.tideseeker.api.listTradingAccounts()),
    enabled: ready && typeof window.tideseeker?.api?.listTradingAccounts === 'function',
    retry: false,
  });
  const accounts = useMemo(() => accountsQuery.data?.items ?? [], [accountsQuery.data?.items]);

  useEffect(() => {
    if (!accounts.length) {
      if (selectedAccountId !== null) setSelectedAccountId(null);
      return;
    }
    if (Object.prototype.hasOwnProperty.call(manualAccountChoiceRef.current, strategyId)) {
      const chosen = manualAccountChoiceRef.current[strategyId] ?? null;
      if (chosen === null || accounts.some((a) => a.id === chosen)) {
        if (selectedAccountId !== chosen) setSelectedAccountId(chosen);
        return;
      }
    }
    const autoId = pickAccountForStrategy(accounts, strategyId);
    if (selectedAccountId !== autoId) setSelectedAccountId(autoId);
  }, [accounts, selectedAccountId, strategyId]);

  const refreshCashOnlySnapshot = useCallback(async (snapshotId: number, accountId: number | null) => {
    try {
      const fresh = await requireApiData(
        accountId !== null
          ? window.tideseeker.api.getScreeningSnapshot(snapshotId, { account_id: accountId })
          : window.tideseeker.api.getScreeningSnapshot(snapshotId),
      );
      if (!mounted.current) return;
      setLastRun((prev) => (prev && prev.snapshot_id === snapshotId ? {
        ...prev,
        holding_advisories: fresh.holding_advisories ?? [],
        execution_summary: fresh.execution_summary ?? null,
      } : prev));
    } catch {
      // Keep the prior cash_only snapshot view when background refresh fails.
    }
  }, []);

  const selectAccount = (accountId: number | null) => {
    manualAccountChoiceRef.current[strategyId] = accountId;
    setSelectedAccountId(accountId);
    if (ready && screeningStatus === 'cash_only' && lastRun?.snapshot_id !== null && lastRun?.snapshot_id !== undefined) {
      void refreshCashOnlySnapshot(lastRun.snapshot_id, accountId);
    }
  };

  const system = useQuery({ queryKey: ['system-status'], queryFn: () => requireApiData(window.tideseeker.api.getSystemStatus()), enabled: ready, retry: false });
  const regimeQuery = useQuery({ queryKey: ['latest-regime'], queryFn: () => requireApiData(window.tideseeker.api.getLatestRegime()), enabled: ready, retry: false });
  const strategiesQuery = useQuery({ queryKey: ['strategies'], queryFn: () => requireApiData(window.tideseeker.api.listStrategies()), enabled: ready, retry: false });
  const strategies = strategiesQuery.data?.items ?? EMPTY_STRATEGIES;
  const strategyAvailable = strategies.some((item) => item.id === strategyId);
  const snapshotsQuery = useQuery({
    queryKey: ['screening-snapshots', strategyId, offset],
    queryFn: () => requireApiData(window.tideseeker.api.listScreeningSnapshots({ strategy_id: strategyId, limit: SNAPSHOT_LIMIT, offset })),
    enabled: ready,
    retry: false,
  });
  const snapshots = snapshotsQuery.data?.items ?? EMPTY_SNAPSHOTS;
  const snapshotQuery = useQuery({
    queryKey: selectedAccountId !== null ? ['screening-snapshot', selectedSnapshotId, selectedAccountId] : ['screening-snapshot', selectedSnapshotId],
    queryFn: () => requireApiData(
      selectedAccountId !== null
        ? window.tideseeker.api.getScreeningSnapshot(selectedSnapshotId ?? 0, { account_id: selectedAccountId })
        : window.tideseeker.api.getScreeningSnapshot(selectedSnapshotId ?? 0),
    ),
    enabled: ready && selectedSnapshotId !== null,
    placeholderData: keepPreviousData,
    retry: false,
  });
  const snapshot: Snapshot | undefined = snapshotQuery.isError ? undefined : snapshotQuery.data;
  const selectedCandidate = useMemo(
    () => (selectedCandidateCode && snapshot ? snapshot.candidates.find((item) => item.ts_code === selectedCandidateCode) ?? null : null),
    [selectedCandidateCode, snapshot],
  );
  const regime = regimeQuery.data?.regime ?? null;
  const macroRegime = regimeQuery.data?.macro_regime ?? null;
  const shortTermSentiment = regimeQuery.data?.short_term_sentiment ?? null;
  const error = screeningError
    ?? (regimeQuery.error instanceof ApiRequestError ? regimeQuery.error.apiError : null)
    ?? (strategiesQuery.error instanceof ApiRequestError ? strategiesQuery.error.apiError : null)
    ?? (snapshotsQuery.error instanceof ApiRequestError ? snapshotsQuery.error.apiError : null)
    ?? (snapshotQuery.error instanceof ApiRequestError ? snapshotQuery.error.apiError : null);

  useEffect(() => {
    if (didPrefillDate.current || !system.data?.market_date_bounds?.end) return;
    didPrefillDate.current = true;
    setTradeDate((current) => current || system.data?.market_date_bounds?.end || '');
  }, [system.data?.market_date_bounds?.end]);

  useEffect(() => {
    if (selectedSnapshotId === null || screeningStatus !== 'idle' || snapshotQuery.isLoading || !snapshot) return;
    // Only a new run returns a decision status. An empty snapshot is not a cash-only instruction.
    setScreeningStatus('ok');
  }, [screeningStatus, selectedSnapshotId, snapshot, snapshotQuery.isLoading]);

  useEffect(() => {
    if (!selectedCandidate) candidateTriggerRef.current?.focus();
  }, [selectedCandidate]);

  useEffect(() => {
    if (!selectedCandidate || !snapshot?.candidates.length) return;
    const handleArrow = (event: KeyboardEvent) => {
      if (event.defaultPrevented || (event.key !== 'ArrowDown' && event.key !== 'ArrowUp')) return;
      if (document.querySelector('dialog[open]')) return;
      const target = event.target as HTMLElement | null;
      if (target && (
        target.tagName === 'INPUT'
        || target.tagName === 'TEXTAREA'
        || target.tagName === 'SELECT'
        || target.isContentEditable
      )) return;
      if (target?.tagName === 'TR') return;
      const list = snapshot.candidates;
      const idx = list.findIndex((item) => item.ts_code === selectedCandidate.ts_code);
      if (idx < 0) return;
      const nextIdx = event.key === 'ArrowDown'
        ? Math.min(list.length - 1, idx + 1)
        : Math.max(0, idx - 1);
      const nextCandidate = list[nextIdx];
      if (!nextCandidate || nextIdx === idx) return;
      event.preventDefault();
      setOpenMarkCode(null);
      setSelectedCandidateCode(nextCandidate.ts_code);
      const row = Array.from(document.querySelectorAll<HTMLTableRowElement>('tr[data-candidate-code]'))
        .find((item) => item.dataset.candidateCode === nextCandidate.ts_code);
      if (row) candidateTriggerRef.current = row;
    };
    window.addEventListener('keydown', handleArrow);
    return () => window.removeEventListener('keydown', handleArrow);
  }, [selectedCandidate, snapshot?.candidates]);

  const closeCandidate = useCallback(() => setSelectedCandidateCode(null), []);
  const closeMark = useCallback(() => setOpenMarkCode(null), []);
  const changeHistory = (strategyId: string, offset: number) => {
    setHistoryView({ strategyId, offset });
    setScreeningError(null);
    setSelectedSnapshotId(null);
    setScreeningStatus('idle');
    setLastRun(null);
    setSelectedCandidateCode(null);
    setOpenMarkCode(null);
  };

  const runScreening = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!ready || submitting || !tradeDate || !strategyAvailable) return;
    setSubmitting(true);
    setScreeningError(null);
    try {
      const response = await requireApiData(window.tideseeker.api.runScreening({
        strategy_id: strategyId,
        trade_date: tradeDate,
        ...(manualOverride ? { manual_override: manualOverride } : {}),
        ...(selectedAccountId !== null ? { account_id: selectedAccountId } : {}),
      }));
      // The write still happened when a user left this page. Refresh caches
      // but never overwrite the next dashboard instance's selection.
      if (response.snapshot_id !== null) {
        void queryClient.invalidateQueries({ queryKey: ['stock-attribution'] });
        await queryClient.invalidateQueries({
          queryKey: ['screening-snapshot', response.snapshot_id], refetchType: 'all',
        }, { throwOnError: response.status === 'ok' });
      }
      await queryClient.invalidateQueries({ queryKey: ['screening-snapshots', strategyId] });
      if (!mounted.current) return;
      setLastRun(response);
      setScreeningStatus(response.status);
      setSelectedCandidateCode(null);
      setOpenMarkCode(null);
      setSelectedSnapshotId(response.status === 'ok' ? response.snapshot_id : null);
    } catch (cause) {
      const apiError = cause instanceof ApiRequestError ? cause.apiError : null;
      setScreeningError(apiError ?? {
        code: 'INTERNAL_ERROR', message: cause instanceof Error ? cause.message : '生成候选清单失败。', details: null,
      });
      if (apiError?.code === 'ENGINE_TIMEOUT') {
        void queryClient.invalidateQueries({ queryKey: ['screening-snapshots', strategyId] });
      }
    } finally {
      setSubmitting(false);
    }
  };

  const selectSnapshot = (value: string) => {
    if (!value) {
      setSelectedSnapshotId(null);
      setScreeningStatus('idle');
      return;
    }
    const id = Number(value);
    if (!Number.isSafeInteger(id)) return;
    setLastRun(null);
    setSelectedSnapshotId(id);
    setScreeningStatus('ok');
    setSelectedCandidateCode(null);
    setOpenMarkCode(null);
  };

  const chooseManualOverride = () => {
    setManualOverride('BULL_LARGE');
    document.getElementById('screening-controls')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  };

  const openQuickClose = (advisory: HoldingAdvisory) => {
    setQuickBuyTarget(null);
    setQuickCloseTarget(advisory);
    setQuickFormDate(advisoryTradeDate || tradeDate);
    setQuickFormPrice(advisory.current_close !== null && advisory.current_close !== undefined ? String(advisory.current_close) : '');
    const defaultShares = typeof advisory.suggested_sell_shares === 'number' && advisory.suggested_sell_shares > 0
      ? advisory.suggested_sell_shares
      : advisory.entry_shares;
    setQuickFormShares(String(defaultShares));
    setQuickFormNote(advisory.action === 'TRIM' ? '按波动率控仓减仓' : advisory.action === 'SELL' ? '按策略提醒清仓' : '');
    setQuickFormError(null);
  };

  const openQuickBuy = (candidate: Candidate) => {
    setQuickCloseTarget(null);
    setQuickBuyTarget(candidate);
    setQuickFormDate(snapshot?.trade_date ?? tradeDate);
    setQuickFormPrice(candidate.close !== null && candidate.close !== undefined ? String(candidate.close) : '');
    const defaultShares = typeof candidate.suggested_shares === 'number' && candidate.suggested_shares > 0
      ? candidate.suggested_shares
      : 100;
    setQuickFormShares(String(defaultShares));
    setQuickFormNote('');
    setQuickFormError(null);
  };

  const submitQuickClose = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!ready || !quickCloseTarget || quickFormSaving) return;
    const exitPrice = Number(quickFormPrice);
    const exitShares = Number(quickFormShares);
    if (!quickFormDate || quickFormDate < quickCloseTarget.entry_date) {
      setQuickFormError('卖出日期不能早于买入日期。');
      return;
    }
    if (!Number.isFinite(exitPrice) || exitPrice <= 0) {
      setQuickFormError('卖出价格必须为正数。');
      return;
    }
    if (!Number.isSafeInteger(exitShares) || exitShares <= 0 || exitShares > quickCloseTarget.entry_shares) {
      setQuickFormError(`卖出股数必须是 1 到 ${quickCloseTarget.entry_shares} 之间的整数。`);
      return;
    }
    setQuickFormSaving(true);
    setQuickFormError(null);
    try {
      await requireApiData(window.tideseeker.api.partialCloseJournalTrade(quickCloseTarget.trade_id, {
        exit_date: quickFormDate,
        exit_price: exitPrice,
        exit_shares: exitShares,
        note: quickFormNote.trim() || null,
      }));
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['trading-accounts'] }),
        queryClient.invalidateQueries({ queryKey: ['screening-snapshot'] }),
        queryClient.invalidateQueries({ queryKey: ['journal-trades'] }),
        queryClient.invalidateQueries({ queryKey: ['journal-performance'] }),
        queryClient.invalidateQueries({ queryKey: ['stock-attribution', quickCloseTarget.ts_code] }),
      ]);
      if (screeningStatus === 'cash_only' && lastRun?.snapshot_id !== null && lastRun?.snapshot_id !== undefined) {
        await refreshCashOnlySnapshot(lastRun.snapshot_id, selectedAccountId);
      }
      setQuickCloseTarget(null);
    } catch (cause) {
      setQuickFormError(cause instanceof ApiRequestError ? cause.apiError.message : '登记卖出失败，请稍后重试。');
    } finally {
      setQuickFormSaving(false);
    }
  };

  const submitQuickBuy = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!ready || !quickBuyTarget || !snapshot || quickFormSaving) return;
    const entryPrice = Number(quickFormPrice);
    const entryShares = Number(quickFormShares);
    if (!quickFormDate || quickFormDate < snapshot.trade_date) {
      setQuickFormError('买入日期不能早于信号快照日。');
      return;
    }
    if (!Number.isFinite(entryPrice) || entryPrice <= 0) {
      setQuickFormError('买入价格必须为正数。');
      return;
    }
    if (!Number.isSafeInteger(entryShares) || entryShares <= 0) {
      setQuickFormError('买入股数必须是正整数。');
      return;
    }
    setQuickFormSaving(true);
    setQuickFormError(null);
    try {
      await requireApiData(window.tideseeker.api.batchCreateJournalTrades({
        items: [{
          ts_code: quickBuyTarget.ts_code,
          entry_date: quickFormDate,
          entry_price: entryPrice,
          entry_shares: entryShares,
          snapshot_id: snapshot.id,
          ...(selectedAccountId !== null ? { account_id: selectedAccountId } : {}),
          note: quickFormNote.trim() || null,
        }],
        mark_candidates_bought: true,
      }));
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['trading-accounts'] }),
        queryClient.invalidateQueries({ queryKey: ['screening-snapshot'] }),
        queryClient.invalidateQueries({ queryKey: ['journal-trades'] }),
        queryClient.invalidateQueries({ queryKey: ['journal-performance'] }),
        queryClient.invalidateQueries({ queryKey: ['stock-attribution', quickBuyTarget.ts_code] }),
      ]);
      setQuickBuyTarget(null);
    } catch (cause) {
      setQuickFormError(cause instanceof ApiRequestError ? cause.apiError.message : '登记买入失败，请稍后重试。');
    } finally {
      setQuickFormSaving(false);
    }
  };

  const buyCandidates = useMemo(
    () => (snapshot?.candidates ?? []).filter((c) => c.suggested_action === 'BUY'),
    [snapshot?.candidates],
  );

  const openBatchBuy = () => {
    if (!snapshot || buyCandidates.length === 0) return;
    setBatchBuyDate(snapshot.trade_date);
    setBatchBuyRows(
      buyCandidates.map((c) => ({
        ts_code: c.ts_code,
        name: c.name ?? null,
        checked: true,
        price: c.close !== null && c.close !== undefined ? String(c.close) : '',
        shares: typeof c.suggested_shares === 'number' && c.suggested_shares > 0 ? String(c.suggested_shares) : '100',
      })),
    );
    setBatchBuyError(null);
    setBatchBuyOpen(true);
  };

  const submitBatchBuy = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!ready || !snapshot || batchBuySaving) return;
    const selected = batchBuyRows.filter((r) => r.checked);
    if (selected.length === 0) {
      setBatchBuyError('请至少勾选一只标的。');
      return;
    }
    if (!batchBuyDate || batchBuyDate < snapshot.trade_date) {
      setBatchBuyError('买入日期不能早于信号快照日。');
      return;
    }
    const items: Array<components['schemas']['JournalTradeCreateRequest']> = [];
    for (const row of selected) {
      const price = Number(row.price);
      const shares = Number(row.shares);
      if (!Number.isFinite(price) || price <= 0 || !Number.isSafeInteger(shares) || shares <= 0) {
        setBatchBuyError(`${row.name ?? row.ts_code} 的成交价或股数无效。`);
        return;
      }
      items.push({
        ts_code: row.ts_code,
        entry_date: batchBuyDate,
        entry_price: price,
        entry_shares: shares,
        snapshot_id: snapshot.id,
        ...(selectedAccountId !== null ? { account_id: selectedAccountId } : {}),
        note: null,
      });
    }
    setBatchBuySaving(true);
    setBatchBuyError(null);
    try {
      await requireApiData(window.tideseeker.api.batchCreateJournalTrades({
        items,
        mark_candidates_bought: true,
      }));
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['trading-accounts'] }),
        queryClient.invalidateQueries({ queryKey: ['screening-snapshot'] }),
        queryClient.invalidateQueries({ queryKey: ['journal-trades'] }),
        queryClient.invalidateQueries({ queryKey: ['journal-performance'] }),
        queryClient.invalidateQueries({ queryKey: ['stock-attribution'] }),
      ]);
      setBatchBuyOpen(false);
    } catch (cause) {
      setBatchBuyError(cause instanceof ApiRequestError ? cause.apiError.message : '批量登记买入失败，请稍后重试。');
    } finally {
      setBatchBuySaving(false);
    }
  };

  const persistCandidate = async (candidate: Candidate, patch: { user_action: CandidateAction | null; user_note: string | null }) => {
    if (!ready || selectedSnapshotId === null) return;
    await requireApiData(window.tideseeker.api.updateScreeningCandidate(
      selectedSnapshotId,
      candidate.ts_code,
      patch,
    ));
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['screening-snapshot', selectedSnapshotId] }),
      queryClient.invalidateQueries({ queryKey: ['stock-attribution', candidate.ts_code] }),
    ]);
  };
  const updateCandidate = (patch: { user_action: CandidateAction | null; user_note: string | null }) =>
    selectedCandidate ? persistCandidate(selectedCandidate, patch) : Promise.resolve();

  const manualLabel = manualOverride ? MANUAL_REGIMES.find((item) => item.value === manualOverride)?.label : null;
  const emptyRegime = ready && !regime && !regimeQuery.isLoading && !regimeQuery.error;
  const maxScore = useMemo(() => {
    if (!snapshot?.candidates.length) return 100;
    return Math.max(1, ...snapshot.candidates.map((item) => finiteNumber(item.total_score) ?? 0));
  }, [snapshot?.candidates]);
  const activeGuidance: StrategyGuidance | null = useMemo(() => {
    const source = screeningStatus === 'ok' && snapshot ? snapshot : screeningStatus === 'cash_only' ? lastRun : null;
    if (!source) return null;
    return {
      target_exposure: finiteNumber(source.target_exposure),
      target_positions: finiteNumber(source.target_positions),
      max_position_weight: finiteNumber(source.max_position_weight),
      market_vol_20d: finiteNumber(source.market_vol_20d),
      sell_rank_buffer: finiteNumber(source.sell_rank_buffer),
      rebalance_period_days: finiteNumber(source.rebalance_period_days),
      exposure_mode: typeof source.exposure_mode === 'string' ? source.exposure_mode : null,
    };
  }, [lastRun, screeningStatus, snapshot]);
  const executionSummary: ExecutionSummary | null = useMemo(() => {
    if (screeningStatus === 'ok' && snapshot) return snapshot.execution_summary ?? null;
    if (screeningStatus === 'cash_only' && lastRun) return lastRun.execution_summary ?? null;
    return null;
  }, [lastRun, screeningStatus, snapshot]);
  const holdingAdvisories: HoldingAdvisory[] = useMemo(() => {
    if (screeningStatus === 'ok' && snapshot) return snapshot.holding_advisories ?? [];
    if (screeningStatus === 'cash_only' && lastRun) return lastRun.holding_advisories ?? [];
    return [];
  }, [lastRun, screeningStatus, snapshot]);
  const advisoryStrategyId = (screeningStatus === 'ok' && snapshot ? snapshot.strategy_id : lastRun?.strategy_id) ?? strategyId;
  const advisoryTradeDate = (screeningStatus === 'ok' && snapshot ? snapshot.trade_date : lastRun?.trade_date) ?? tradeDate;
  const effectiveRoutingMode: RoutingMode | null = useMemo(() => {
    const fromRun = screeningStatus === 'ok'
      ? snapshot?.routing_mode
      : screeningStatus === 'cash_only'
        ? lastRun?.routing_mode
        : null;
    if (fromRun) return fromRun;
    return BUILTIN_ROUTING_MODES[strategyId] ?? null;
  }, [lastRun?.routing_mode, screeningStatus, snapshot?.routing_mode, strategyId]);
  const isSentimentGateActive = effectiveRoutingMode === 'sentiment' || effectiveRoutingMode === null;
  const activeMacroRegime = (screeningStatus === 'ok' ? snapshot?.macro_regime : screeningStatus === 'cash_only' ? lastRun?.macro_regime : null)
    ?? (!snapshot || snapshot.trade_date === macroRegime?.trade_date ? macroRegime?.macro_regime : null)
    ?? null;
  const activeBranch = (screeningStatus === 'ok' ? snapshot?.active_sub_strategy : screeningStatus === 'cash_only' ? lastRun?.active_sub_strategy : null) ?? null;
  const activeIsManualOverride = screeningStatus === 'ok' ? Boolean(snapshot?.is_manual_override) : screeningStatus === 'cash_only' ? Boolean(lastRun?.is_manual_override) : false;
  const activeRoutingLabel = useMemo(() => {
    if (activeIsManualOverride) {
      return activeBranch ? `人工覆写 · ${subStrategyLabel(activeBranch)}` : '人工覆写';
    }
    if (effectiveRoutingMode === 'macro' && activeMacroRegime) {
      return activeBranch
        ? `${macroRegimeLabel(activeMacroRegime)} · ${subStrategyLabel(activeBranch)}`
        : macroRegimeLabel(activeMacroRegime);
    }
    if (effectiveRoutingMode === 'etf') {
      return activeBranch ? subStrategyLabel(activeBranch) : '全天候风险平价';
    }
    return activeBranch ? subStrategyLabel(activeBranch) : null;
  }, [activeBranch, activeIsManualOverride, activeMacroRegime, effectiveRoutingMode]);

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h1 className="page-title">今日决策看板</h1>
        <p className="text-sm text-muted">确认市场状态，生成候选快照，再逐只查看因子贡献。</p>
      </div>

      {error && (
        <div className="mb-3">
          <ErrorBanner error={error} {...(screeningError ? { onDismiss: () => setScreeningError(null) } : {})} />
        </div>
      )}
      {regimeQuery.isLoading ? (
        <div className="panel-surface mb-3 flex min-h-16 items-center justify-center text-sm text-muted">读取最新市场状态…</div>
      ) : regimeQuery.error || !regime ? null : (
        <div className="mb-3 space-y-2">
          <StateObservationCard regime={regime} macroRegime={macroRegime} />
          {shortTermSentiment && <ShortTermSentimentCard sentiment={shortTermSentiment} gateActive={isSentimentGateActive} />}
        </div>
      )}

      <section className="panel-surface mb-3 p-3.5 min-[1400px]:grid min-[1400px]:grid-cols-[1.35fr_1fr] min-[1400px]:gap-x-5" id="screening-controls" aria-labelledby="screening-title">
        <div className="col-span-full flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Search size={15} strokeWidth={1.6} className="text-muted" aria-hidden="true" />
            <h2 className="text-sm font-semibold text-ink" id="screening-title">选股控制</h2>
            <span className="text-muted" title="策略、交易日和实际市场状态相同时，重新运行会更新已有快照。">
              <CircleHelp size={13} aria-hidden="true" />
            </span>
          </div>
          {manualLabel && (
            <span className="inline-flex items-center gap-1.5 border-l-2 border-warning pl-2.5 text-xs font-semibold text-warning-ink">
              <AlertTriangle size={14} aria-hidden="true" />
              人工覆写视角 · {manualLabel}
            </span>
          )}
        </div>
        <form className="mt-2.5 grid grid-cols-1 items-end gap-2.5 lg:grid-cols-[minmax(170px,1.2fr)_minmax(140px,.8fr)_minmax(170px,1fr)_auto]" onSubmit={(event) => void runScreening(event)}>
          <label className="field-label">
            策略
            <select className="field-input !min-h-9" value={strategyId} onChange={(event) => changeHistory(event.target.value, 0)} disabled={submitting || strategies.length === 0}>
              {!strategyAvailable && <option value={strategyId} disabled>
                {strategiesQuery.isLoading ? '读取策略列表…' : strategyId + ' · 当前不可用'}
              </option>}
              {strategies.map((item) => <option value={item.id} key={item.id}>{item.id}{item.is_builtin ? ' · 内置' : ''} · {item.version}</option>)}
            </select>
          </label>
          <label className="field-label">
            目标交易日
            <input className="field-input !min-h-9 tabular-nums" type="date" disabled={submitting} value={tradeDate} max={system.data?.market_date_bounds?.end ?? undefined} min={system.data?.market_date_bounds?.start ?? undefined} onChange={(event) => setTradeDate(event.target.value)} />
          </label>
          <label className="field-label">
            市场视角
            <select className="field-input !min-h-9" value={manualOverride} disabled={submitting} onChange={(event) => setManualOverride(event.target.value as ManualRegime | '')}>
              <option value="">跟随自动状态</option>
              {MANUAL_REGIMES.map((item) => <option value={item.value} key={item.value}>人工覆写 · {item.label}</option>)}
            </select>
          </label>
          <button className="button-primary min-w-[144px]" type="submit" disabled={!ready || !tradeDate || submitting || !strategyAvailable}>
            <Play size={15} strokeWidth={1.6} aria-hidden="true" />
            {submitting ? '正在生成…' : '生成候选清单'}
          </button>
        </form>
        <div className="mt-3 flex flex-wrap items-end gap-2.5 border-t border-line pt-3 min-[1400px]:mt-2.5 min-[1400px]:border-l min-[1400px]:border-t-0 min-[1400px]:pl-5 min-[1400px]:pt-0">
          <label className="flex min-w-[180px] flex-1 flex-col gap-1.5 text-xs font-medium text-secondary">
            历史快照
            <select aria-label="历史快照" disabled={submitting || snapshotsQuery.isLoading} className="field-input !min-h-9" value={selectedSnapshotId === null ? '' : String(selectedSnapshotId)} onChange={(event) => selectSnapshot(event.target.value)}>
              <option value="">选择历史快照…</option>
              {snapshot && !snapshots.some((item) => item.id === snapshot.id) && (
                <option value={snapshot.id}>{snapshot.trade_date} · {snapshot.strategy_id} · 当前快照 #{snapshot.id}</option>
              )}
              {snapshots.map((item) => <option value={item.id} key={item.id}>{item.trade_date} · {item.strategy_id} · {regimeLabel(item.effective_regime)}{item.is_manual_override ? ' · 人工覆写' : ''}</option>)}
            </select>
          </label>
          <div className="flex min-h-9 items-center gap-2 text-xs tabular-nums text-muted">
            <FileClock size={14} className="shrink-0" aria-hidden="true" />
            <span>{snapshotsQuery.isLoading ? '正在读取历史快照…' : !offset && snapshotsQuery.data && snapshotsQuery.data.total <= SNAPSHOT_LIMIT
              ? `当前策略有 ${formatNullableNumber(snapshotsQuery.data.total, 0)} 条历史记录` : null}</span>
            <HistoryPager label="快照" offset={offset} total={snapshotsQuery.data?.total} limit={SNAPSHOT_LIMIT}
              busy={submitting || snapshotsQuery.isFetching} onChange={(next) => changeHistory(strategyId, next)} />
          </div>
        </div>
      </section>

      {emptyRegime && <div className="mb-5"><StateObservationCard regime={null} /></div>}
      {screeningStatus === 'no_regime' && <div className="mb-5"><BoundaryCard status="no_regime" onChooseOverride={chooseManualOverride} /></div>}
      {screeningStatus === 'cash_only' && (
        <div className="mb-5 space-y-3">
          <BoundaryCard status="cash_only" onChooseOverride={chooseManualOverride} />
          {hasGuidance(activeGuidance) && (
            <div className="panel-surface overflow-hidden">
              <StrategyGuidanceStrip
                guidance={activeGuidance}
                summary={executionSummary}
                accounts={accounts}
                selectedAccountId={selectedAccountId}
                strategyId={strategyId}
                routingLabel={activeRoutingLabel}
                onSelectAccount={selectAccount}
                {...(onOpenAccounts ? { onOpenAccounts } : {})}
              />
            </div>
          )}
          {holdingAdvisories.length > 0 && (
            <HoldingAdvisoryPanel
              advisories={holdingAdvisories}
              strategyId={advisoryStrategyId}
              tradeDate={advisoryTradeDate}
              ready={ready}
              onRequestClose={openQuickClose}
              {...(onOpenStock ? { onOpenStock } : {})}
              {...(onOpenJournal ? { onOpenJournal } : {})}
            />
          )}
        </div>
      )}
      {screeningStatus === 'ok' && selectedSnapshotId !== null && snapshotQuery.isLoading && (
        <div className="panel-surface mb-5 flex min-h-24 items-center justify-center text-sm text-muted">已保存快照，正在读取候选与归因…</div>
      )}

      {screeningStatus === 'ok' && selectedSnapshotId !== null && snapshot && (
        <>
          {holdingAdvisories.length > 0 && (
            <HoldingAdvisoryPanel
              advisories={holdingAdvisories}
              strategyId={advisoryStrategyId}
              tradeDate={advisoryTradeDate}
              ready={ready}
              onRequestClose={openQuickClose}
              {...(onOpenStock ? { onOpenStock } : {})}
              {...(onOpenJournal ? { onOpenJournal } : {})}
            />
          )}
          <div className={`grid items-start gap-4 transition-opacity duration-150 ${snapshotQuery.isPlaceholderData ? 'opacity-80' : 'opacity-100'} ${selectedCandidate ? 'lg:grid-cols-[minmax(0,1.25fr)_minmax(340px,0.85fr)] xl:grid-cols-[minmax(0,1.35fr)_minmax(380px,0.85fr)] 2xl:grid-cols-[minmax(0,1fr)_min(34vw,46rem)]' : 'grid-cols-1'}`}>
            <section className="panel-surface min-w-0 overflow-hidden" aria-labelledby="candidate-title">
              <div className="panel-header">
                <div>
                  <div className="flex flex-wrap items-center gap-2.5">
                    <CheckCircle2 size={16} className="text-status-ok" aria-hidden="true" />
                    <h2 className="text-base font-semibold text-ink" id="candidate-title">候选清单</h2>
                    <span className="text-xs font-semibold tabular-nums text-tide-ink">{snapshot.trade_date}</span>
                    {snapshot.is_manual_override && <span className="border-l-2 border-warning pl-2 text-xs font-semibold text-warning-ink">人工覆写视角</span>}
                  </div>
                  <p className="mt-0.5 text-xs tabular-nums text-muted">
                    {snapshot.strategy_id} · {activeRoutingLabel ?? regimeLabel(snapshot.effective_regime)} · {formatNullableNumber(snapshot.candidates.length, 0)} 只候选 · 快照 #{snapshot.id}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2.5">
                  {buyCandidates.length >= 2 && (
                    <button
                      type="button"
                      className="button-secondary button-sm"
                      onClick={openBatchBuy}
                      disabled={!ready}
                    >
                      批量登记买入 ({buyCandidates.length})
                    </button>
                  )}
                  <span className="inline-flex items-center gap-1.5 text-xs text-muted">
                    <Layers3 size={14} aria-hidden="true" />
                    点击一行或按回车查看因子贡献
                  </span>
                </div>
              </div>
              {hasGuidance(activeGuidance) && (
                <StrategyGuidanceStrip
                  guidance={activeGuidance}
                  summary={executionSummary}
                  accounts={accounts}
                  selectedAccountId={selectedAccountId}
                  strategyId={strategyId}
                  routingLabel={activeRoutingLabel}
                  onSelectAccount={selectAccount}
                  {...(onOpenAccounts ? { onOpenAccounts } : {})}
                />
              )}

              {snapshot.candidates.length === 0 ? (
                <div className="flex min-h-[220px] flex-col items-center justify-center px-6 text-center">
                  <div className="flex size-11 items-center justify-center rounded-xl bg-surface-raised text-muted"><Layers3 size={20} /></div>
                  <h3 className="mt-3 text-sm font-semibold text-ink">当前策略没有排名候选</h3>
                  <p className="mt-1 max-w-lg text-xs leading-5 text-muted">本次快照没有候选记录。请核对当时的策略配置、股票池与数据覆盖；仅凭空列表不能判断是否为空仓策略。</p>
                </div>
              ) : (
                <>
                  <div className="candidate-list workspace-table overflow-auto">
                    <table className="candidate-list-table w-full text-left text-xs">
                      <thead className="sticky top-0 z-[1] bg-surface text-xs font-medium text-muted">
                        <tr>
                          <th className="px-3 py-3">#</th>
                          <th className="px-3 py-3">次日建议</th>
                          <th className="px-3 py-3 text-right">推荐仓位 / 股数</th>
                          <th className="px-3 py-3">标的</th>
                          <th className="px-3 py-3">行业</th>
                          <th className="px-3 py-3 text-right">收盘价</th>
                          <th className="px-3 py-3 text-right">涨跌幅</th>
                          <th className="px-3 py-3 text-right">综合评分</th>
                          <th className="candidate-overview px-3 py-3">因子贡献概览</th>
                          <th className="px-3 py-3">操作</th>
                        </tr>
                      </thead>
                      <tbody>
                        {snapshot.candidates.map((candidate, index) => (
                          <CandidateRow
                            candidate={candidate}
                            snapshot={snapshot}
                            maxScore={maxScore}
                            selected={selectedCandidate?.ts_code === candidate.ts_code && selectedCandidate?.rank_no === candidate.rank_no}
                            markOpen={openMarkCode === candidate.ts_code}
                            openUpward={snapshot.candidates.length >= 3 && index >= snapshot.candidates.length - 2}
                            ready={ready}
                            activeAccountId={selectedAccountId}
                            onToggleMark={() => setOpenMarkCode((current) => (current === candidate.ts_code ? null : candidate.ts_code))}
                            onCloseMark={closeMark}
                            onQuickBuy={openQuickBuy}
                            {...(onOpenStock ? { onOpenStock } : {})}
                            {...(onCreateJournalDraft ? { onCreateJournalDraft } : {})}
                            onUpdateCandidate={persistCandidate}
                            onSelect={(row) => {
                              candidateTriggerRef.current = row;
                              setOpenMarkCode(null);
                              setSelectedCandidateCode(candidate.ts_code);
                            }}
                            key={`${candidate.ts_code}-${candidate.rank_no}`}
                          />
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {holdingAdvisories.length === 0 && (
                    <div className="border-t border-line bg-surface/40 px-5 py-2.5 text-xs text-muted">
                      实盘跟买后点击每行“登记买入”（+）记录持仓，后续盘后生成候选清单时会自动提示清仓卖出、部分减仓、暂观察或继续持有。
                    </div>
                  )}
                </>
              )}
            </section>

            {selectedCandidate && (
              <ContributionDock
                candidate={selectedCandidate}
                snapshot={snapshot}
                onClose={closeCandidate}
                onUpdateCandidate={updateCandidate}
                {...(onOpenStock ? { onOpenStock } : {})}
                {...(onCreateJournalDraft ? { onCreateJournalDraft } : {})}
              />
            )}
          </div>
        </>
      )}

      {quickCloseTarget && (
        <FormDialog
          titleId="quick-close-dialog-title"
          onDismiss={() => setQuickCloseTarget(null)}
          busy={quickFormSaving}
          dismissOnBackdrop
        >
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 className="text-lg font-semibold text-ink" id="quick-close-dialog-title">
                {quickCloseTarget.action === 'SELL' ? '登记清仓卖出' : quickCloseTarget.action === 'TRIM' ? '登记部分减仓' : '登记卖出 / 减仓'}
              </h2>
              <p className="mt-0.5 text-xs text-muted">
                {quickCloseTarget.name ?? quickCloseTarget.ts_code}（{quickCloseTarget.ts_code}）· 当前持有 {formatNullableNumber(quickCloseTarget.entry_shares, 0)} 股 · 成本 ¥{formatFixedNumber(quickCloseTarget.entry_price, 2)}
              </p>
            </div>
            <button className="button-secondary button-sm" type="button" onClick={() => setQuickCloseTarget(null)} disabled={quickFormSaving}>取消</button>
          </div>
          <form className="mt-4 space-y-3" onSubmit={(event) => void submitQuickClose(event)}>
            <fieldset disabled={quickFormSaving} className="grid gap-3 sm:grid-cols-3">
              <label className="field-label">
                卖出日期
                <input className="field-input" type="date" min={quickCloseTarget.entry_date} value={quickFormDate} onChange={(event) => setQuickFormDate(event.target.value)} required />
              </label>
              <label className="field-label">
                成交价格
                <input className="field-input" type="number" min="0.01" step="0.01" value={quickFormPrice} onChange={(event) => setQuickFormPrice(event.target.value)} required />
              </label>
              <label className="field-label">
                卖出股数
                <input className="field-input" type="number" min="1" max={quickCloseTarget.entry_shares} step="1" value={quickFormShares} onChange={(event) => setQuickFormShares(event.target.value)} required />
              </label>
            </fieldset>
            {(() => {
              const parsed = Number(quickFormShares);
              if (Number.isSafeInteger(parsed) && parsed > 0 && parsed < quickCloseTarget.entry_shares) {
                return (
                  <p className="rounded-lg bg-tide-soft/70 px-3 py-2 text-xs text-ink" role="status">
                    将自动拆单：结清已卖出的 <strong>{formatNullableNumber(parsed, 0)}</strong> 股，保留 <strong>{formatNullableNumber(quickCloseTarget.entry_shares - parsed, 0)}</strong> 股继续跟踪。
                  </p>
                );
              }
              return null;
            })()}
            <label className="field-label">
              备注
              <input className="field-input" value={quickFormNote} maxLength={2000} onChange={(event) => setQuickFormNote(event.target.value)} placeholder="可选：记录实际成交背景" />
            </label>
            {quickFormError && <p className="rounded-lg border border-status-danger/30 bg-status-danger-soft px-3 py-2 text-xs text-status-danger" role="alert">{quickFormError}</p>}
            <div className="flex justify-end gap-2 border-t border-line pt-3">
              <button className="button-secondary" type="button" onClick={() => setQuickCloseTarget(null)} disabled={quickFormSaving}>取消</button>
              <button className="button-primary" type="submit" disabled={quickFormSaving}>{quickFormSaving ? '正在保存…' : '确认登记'}</button>
            </div>
          </form>
        </FormDialog>
      )}

      {batchBuyOpen && snapshot && (
        <FormDialog
          titleId="batch-buy-dialog-title"
          onDismiss={() => setBatchBuyOpen(false)}
          busy={batchBuySaving}
          wide
          dismissOnBackdrop
        >
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 className="text-lg font-semibold text-ink" id="batch-buy-dialog-title">批量登记买入</h2>
              <p className="mt-0.5 text-xs text-muted">
                关联快照 #{snapshot.id}（{snapshot.trade_date}）· 确认后同步写入交易台账并标为“已买入”，自动生成实盘净值曲线。
              </p>
            </div>
            <button className="button-secondary button-sm" type="button" onClick={() => setBatchBuyOpen(false)} disabled={batchBuySaving}>取消</button>
          </div>
          <form className="mt-4 space-y-3" onSubmit={(event) => void submitBatchBuy(event)}>
            <label className="field-label max-w-[200px]">
              统一买入日期
              <input className="field-input" type="date" min={snapshot.trade_date} value={batchBuyDate} onChange={(e) => setBatchBuyDate(e.target.value)} disabled={batchBuySaving} required />
            </label>
            <div className="overflow-x-auto rounded-lg border border-line">
              <table className="w-full text-left text-xs tabular-nums">
                <thead className="bg-surface text-muted">
                  <tr>
                    <th className="px-3 py-2">选</th>
                    <th className="px-3 py-2">标的</th>
                    <th className="px-3 py-2">成交价格</th>
                    <th className="px-3 py-2">买入股数</th>
                  </tr>
                </thead>
                <tbody>
                  {batchBuyRows.map((row, idx) => (
                    <tr key={row.ts_code} className="border-t border-line/70">
                      <td className="px-3 py-2">
                        <input
                          type="checkbox"
                          checked={row.checked}
                          disabled={batchBuySaving}
                          aria-label={`勾选 ${row.ts_code}`}
                          onChange={(e) => setBatchBuyRows((prev) => prev.map((r, i) => i === idx ? { ...r, checked: e.target.checked } : r))}
                        />
                      </td>
                      <td className="whitespace-nowrap px-3 py-2">
                        <span className="font-semibold text-ink">{row.name ?? row.ts_code}</span>
                        {row.name && <span className="ml-1.5 font-mono text-muted">{row.ts_code}</span>}
                      </td>
                      <td className="px-3 py-1.5">
                        <input
                          type="number"
                          min="0.01"
                          step="0.01"
                          aria-label={`${row.ts_code} 成交价格`}
                          value={row.price}
                          disabled={batchBuySaving || !row.checked}
                          onChange={(e) => setBatchBuyRows((prev) => prev.map((r, i) => i === idx ? { ...r, price: e.target.value } : r))}
                          className="field-input field-input-compact !w-28 tabular-nums"
                        />
                      </td>
                      <td className="px-3 py-1.5">
                        <input
                          type="number"
                          min="1"
                          step="1"
                          aria-label={`${row.ts_code} 买入股数`}
                          value={row.shares}
                          disabled={batchBuySaving || !row.checked}
                          onChange={(e) => setBatchBuyRows((prev) => prev.map((r, i) => i === idx ? { ...r, shares: e.target.value } : r))}
                          className="field-input field-input-compact !w-28 tabular-nums"
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {batchBuyError && <p className="rounded-lg border border-status-danger/30 bg-status-danger-soft px-3 py-2 text-xs text-status-danger" role="alert">{batchBuyError}</p>}
            <div className="flex justify-end gap-2 border-t border-line pt-3">
              <button className="button-secondary" type="button" onClick={() => setBatchBuyOpen(false)} disabled={batchBuySaving}>取消</button>
              <button className="button-primary" type="submit" disabled={batchBuySaving}>{batchBuySaving ? '正在保存…' : '确认批量登记'}</button>
            </div>
          </form>
        </FormDialog>
      )}

      {quickBuyTarget && snapshot && (
        <FormDialog
          titleId="quick-buy-dialog-title"
          onDismiss={() => setQuickBuyTarget(null)}
          busy={quickFormSaving}
          dismissOnBackdrop
        >
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 className="text-lg font-semibold text-ink" id="quick-buy-dialog-title">登记买入并加入持仓跟踪</h2>
              <p className="mt-0.5 text-xs text-muted">
                {quickBuyTarget.name ?? quickBuyTarget.ts_code}（{quickBuyTarget.ts_code}）· 关联快照 #{snapshot.id}（{snapshot.trade_date}）
              </p>
            </div>
            <button className="button-secondary button-sm" type="button" onClick={() => setQuickBuyTarget(null)} disabled={quickFormSaving}>取消</button>
          </div>
          <form className="mt-4 space-y-3" onSubmit={(event) => void submitQuickBuy(event)}>
            <fieldset disabled={quickFormSaving} className="grid gap-3 sm:grid-cols-3">
              <label className="field-label">
                买入日期
                <input className="field-input" type="date" min={snapshot.trade_date} value={quickFormDate} onChange={(event) => setQuickFormDate(event.target.value)} required />
              </label>
              <label className="field-label">
                成交价格
                <input className="field-input" type="number" min="0.01" step="0.01" value={quickFormPrice} onChange={(event) => setQuickFormPrice(event.target.value)} required />
              </label>
              <label className="field-label">
                买入股数
                <input className="field-input" type="number" min="1" step="1" value={quickFormShares} onChange={(event) => setQuickFormShares(event.target.value)} required />
              </label>
            </fieldset>
            <label className="field-label">
              备注
              <input className="field-input" value={quickFormNote} maxLength={2000} onChange={(event) => setQuickFormNote(event.target.value)} placeholder="可选：记录实际成交价与理由" />
            </label>
            <p className="text-xs text-muted">保存后将同时写入人工交易台账，并将该候选标记为“已买入”，立即扣减剩余可买名额。</p>
            {quickFormError && <p className="rounded-lg border border-status-danger/30 bg-status-danger-soft px-3 py-2 text-xs text-status-danger" role="alert">{quickFormError}</p>}
            <div className="flex justify-end gap-2 border-t border-line pt-3">
              <button className="button-secondary" type="button" onClick={() => setQuickBuyTarget(null)} disabled={quickFormSaving}>取消</button>
              <button className="button-primary" type="submit" disabled={quickFormSaving}>{quickFormSaving ? '正在保存…' : '确认登记买入'}</button>
            </div>
          </form>
        </FormDialog>
      )}

      {screeningStatus === 'ok' && selectedSnapshotId === null && (
        <div className="rounded-xl border border-warning/30 bg-warning-soft p-4 text-sm text-ink" role="status">
          引擎返回了有效状态，但没有快照编号，因此不会从扁平响应渲染候选行。
        </div>
      )}
      {screeningStatus === 'idle' && !emptyRegime && (
        <div className="panel-surface flex min-h-56 flex-col items-center justify-center px-6 text-center">
          <div className="flex size-12 items-center justify-center rounded-2xl bg-tide-soft text-tide-ink">
            <BarChart3 size={21} aria-hidden="true" />
          </div>
          <h2 className="mt-3 text-sm font-semibold text-ink">生成候选快照以开始分析</h2>
          <p className="mt-1 max-w-md text-xs leading-5 text-muted">运行结果会从本地快照接口重新读取，确保列表、中文名称和白盒归因来自同一份已保存数据。</p>
        </div>
      )}
    </div>
  );
}
