import { useEffect, useState } from 'react';
import { ArrowRight, ChevronDown, Plus, Scale, ShieldAlert, Trash2 } from 'lucide-react';
import { formatFixedNumber } from '../../../shared/formatters';
import { factorCategoryLabel, factorLabel, formatFactorOptionLabel } from '../../../shared/labels';
import {
  REGIMES,
  hasExcludeFilter,
  normalizeFactorWeights,
  subStrategyWeightSummary,
  type RegimeKey,
  type StrategyConfig,
  type StrategyDetail,
} from './helpers';

const REGIME_ACCENT: Record<RegimeKey, string> = {
  BULL_LARGE: 'bg-regime-bull-large',
  BULL_SMALL: 'bg-regime-bull-small',
  OSC_LARGE: 'bg-regime-osc-large',
  OSC_SMALL: 'bg-regime-osc-small',
  BEAR_RISK_OFF: 'bg-regime-bear',
};

function buildBranchConstraintLabels(subStrategy: StrategyConfig['sub_strategies'][string]): string[] {
  const items: string[] = [];
  if (subStrategy.max_industry_positions != null) {
    items.push(`同行业 ≤ ${subStrategy.max_industry_positions}`);
  }
  if (subStrategy.max_position_weight != null) {
    items.push(`单票 ≤ ${Math.round(subStrategy.max_position_weight * 100)}%`);
  }
  if (subStrategy.max_holding_days != null) {
    items.push(`最长持仓 ${subStrategy.max_holding_days} 日`);
  }
  if (subStrategy.stop_loss_pct != null) {
    items.push(`硬止损 ${Math.round(subStrategy.stop_loss_pct * 100)}%`);
  }
  if (subStrategy.trailing_stop_activate_pct != null || subStrategy.trailing_stop_drawdown_pct != null) {
    const trigger = subStrategy.trailing_stop_activate_pct != null
      ? `+${Math.round(subStrategy.trailing_stop_activate_pct * 100)}%`
      : '—';
    const drawdown = subStrategy.trailing_stop_drawdown_pct != null
      ? `${Math.round(subStrategy.trailing_stop_drawdown_pct * 100)}%`
      : '—';
    items.push(`移动止盈 ${trigger} / 回撤 ${drawdown}`);
  }
  return items;
}

function buildRiskSummaryText(config: StrategyConfig): string | null {
  const parts: string[] = [];
  if (config.macro_routes) parts.push('宏观周期路由');
  if (config.sentiment_routes) parts.push('短线情绪路由');
  if (config.exposure_overlay) parts.push(`波动率控仓 · 目标波动 ${Math.round(config.exposure_overlay.target_vol * 100)}%`);
  if (config.etf_allocation) parts.push('跨资产 ETF 配置');
  if (parts.length === 0) return null;
  return `已启用${parts.join('、')}`;
}

export function FocusedRegimeEditor({
  config,
  factors,
  focusedRegime,
  readOnly,
  busy,
  hasRiskOrRouting = false,
  onSelectRegime,
  onOpenFilters,
  onOpenRisk,
  onConfigChange,
}: {
  config: StrategyConfig;
  factors: StrategyDetail['available_factors'];
  focusedRegime: RegimeKey;
  readOnly: boolean;
  busy: boolean;
  hasRiskOrRouting?: boolean;
  onSelectRegime: (regime: RegimeKey) => void;
  onOpenFilters: () => void;
  onOpenRisk?: () => void;
  onConfigChange: (update: (current: StrategyConfig) => StrategyConfig) => void;
}) {
  const subStrategies = Object.entries(config.sub_strategies);
  const filters = config.universe_filters ?? [];
  const missingStFilter = !hasExcludeFilter(filters, 'is_st');
  const missingSuspensionFilter = !hasExcludeFilter(filters, 'is_suspended');

  const focusedRegimeMeta = REGIMES.find((item) => item.key === focusedRegime) ?? REGIMES[0];
  const focusedSubKey = config.routes[focusedRegime] ?? '';
  const focusedSubStrategy = focusedSubKey ? config.sub_strategies[focusedSubKey] : undefined;
  const focusedTopK = focusedSubStrategy?.top_k;
  const [topKInput, setTopKInput] = useState(() => (focusedTopK === undefined ? '' : String(focusedTopK)));
  const [constraintsOpen, setConstraintsOpen] = useState(false);

  useEffect(() => {
    if (!focusedSubKey || focusedTopK === undefined) {
      setTopKInput('');
      return;
    }
    setTopKInput(String(focusedTopK));
  }, [focusedSubKey, focusedTopK]);

  useEffect(() => {
    setConstraintsOpen(false);
  }, [focusedSubKey]);

  const focusedSummary = subStrategyWeightSummary(focusedSubStrategy);
  const focusedRows = focusedSubStrategy?.factors ?? [];
  const sharedRegimes = focusedSubKey
    ? REGIMES.filter((item) => config.routes[item.key] === focusedSubKey)
    : [];
  const activeConstraints = focusedSubStrategy ? buildBranchConstraintLabels(focusedSubStrategy) : [];
  const riskSummary = hasRiskOrRouting ? buildRiskSummaryText(config) : null;

  const updateRoute = (regime: string, value: string) => onConfigChange((current) => ({
    ...current,
    routes: { ...current.routes, [regime]: value },
  }));

  const updateSubStrategy = (
    key: string,
    update: (current: StrategyConfig['sub_strategies'][string]) => StrategyConfig['sub_strategies'][string],
  ) => {
    onConfigChange((current) => ({
      ...current,
      sub_strategies: {
        ...current.sub_strategies,
        [key]: update(current.sub_strategies[key] ?? { top_k: 0, factors: [] }),
      },
    }));
  };

  return (
    <div className="space-y-4">
      <section aria-label="五态路由与聚焦切换">
        <div className="regime-strip-grid">
          {REGIMES.map((regime) => {
            const subKey = config.routes[regime.key] ?? '';
            const subStrategy = subKey ? config.sub_strategies[subKey] : undefined;
            const summary = subStrategyWeightSummary(subStrategy);
            const isFocused = focusedRegime === regime.key;
            const weightPct = Math.round(summary.weightTotal * 100);

            if (readOnly) {
              return (
                <button
                  key={regime.key}
                  type="button"
                  aria-pressed={isFocused}
                  onClick={() => onSelectRegime(regime.key)}
                  className={
                    'relative flex w-full flex-col p-3.5 text-left transition-colors ' +
                    (isFocused
                      ? 'bg-tide-soft/45'
                      : 'bg-panel hover:bg-surface/60')
                  }
                >
                  <span className={'absolute inset-x-0 top-0 h-[3px] ' + REGIME_ACCENT[regime.key]} aria-hidden="true" />
                  <div className="flex w-full items-center justify-between gap-1.5">
                    <span className="truncate text-xs font-semibold text-ink">{regime.label}</span>
                    {subStrategy ? (
                      summary.isCashOnly ? (
                        <span className="shrink-0 text-xs font-medium text-secondary">
                          空仓模式
                        </span>
                      ) : (
                        <span
                          className={
                            'shrink-0 text-xs font-semibold tabular-nums ' +
                            (summary.balanced ? 'text-status-ok' : 'text-warning-ink')
                          }
                        >
                          {weightPct}%
                        </span>
                      )
                    ) : (
                      <span className="shrink-0 text-xs font-medium text-status-danger">
                        未映射
                      </span>
                    )}
                  </div>
                  <div className="mt-1.5 truncate font-mono text-xs font-medium text-secondary">
                    {subKey || '未映射'}
                  </div>
                  <div className="mt-1 whitespace-nowrap text-xs tabular-nums text-muted">
                    {subStrategy
                      ? summary.isCashOnly
                        ? 'Top 0 · 空仓'
                        : `Top ${subStrategy.top_k} · ${summary.factorCount} 因子`
                      : '待配置'}
                  </div>
                </button>
              );
            }

            return (
              <div
                key={regime.key}
                className={
                  'relative p-3 transition-colors ' +
                  (isFocused
                    ? 'bg-tide-soft/45'
                    : 'bg-panel hover:bg-surface/60')
                }
              >
                <span className={'absolute inset-x-0 top-0 h-[3px] ' + REGIME_ACCENT[regime.key]} aria-hidden="true" />
                <button
                  type="button"
                  aria-pressed={isFocused}
                  onClick={() => onSelectRegime(regime.key)}
                  className="flex w-full items-center justify-between gap-1.5 text-left"
                >
                  <span className="truncate text-xs font-semibold text-ink">{regime.label}</span>
                  {subStrategy ? (
                    summary.isCashOnly ? (
                      <span className="shrink-0 text-xs font-medium text-secondary">
                        空仓模式
                      </span>
                    ) : (
                      <span
                        className={
                          'shrink-0 text-xs font-semibold tabular-nums ' +
                          (summary.balanced ? 'text-status-ok' : 'text-warning-ink')
                        }
                      >
                        {weightPct}%
                      </span>
                    )
                  ) : (
                    <span className="shrink-0 text-xs font-medium text-status-danger">
                      未映射
                    </span>
                  )}
                </button>

                <div className="mt-2">
                  <select
                    aria-label={'五态路由 ' + regime.key}
                    className="field-input !min-h-8 !rounded-md !px-2 font-mono text-xs"
                    value={subKey}
                    onChange={(event) => {
                      updateRoute(regime.key, event.target.value);
                      onSelectRegime(regime.key);
                    }}
                    disabled={busy || subStrategies.length === 0}
                  >
                    <option value="">请选择子策略</option>
                    {subStrategies.map(([key]) => (
                      <option value={key} key={key}>
                        {key}
                      </option>
                    ))}
                  </select>
                </div>

                <button
                  type="button"
                  title={regime.key}
                  onClick={() => onSelectRegime(regime.key)}
                  className="mt-1.5 flex w-full items-center justify-between gap-2 whitespace-nowrap text-xs text-muted hover:text-ink"
                >
                  <span className="tabular-nums">
                    {subStrategy
                      ? summary.isCashOnly
                        ? 'Top 0 · 空仓'
                        : `Top ${subStrategy.top_k} · ${summary.factorCount} 因子`
                      : '待配置'}
                  </span>
                </button>
              </div>
            );
          })}
        </div>
      </section>

      <section
        className="panel-surface overflow-hidden"
        aria-labelledby="focused-substrategy-title"
      >
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-line bg-surface/40 px-4 py-3">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <span className="text-xs font-semibold text-tide-ink">
              {focusedRegimeMeta.label}
            </span>
            <ArrowRight size={13} className="shrink-0 text-muted" aria-hidden="true" />
            <h3 className="truncate font-mono text-sm font-semibold text-ink" id="focused-substrategy-title">
              {focusedSubKey || '未映射子策略'}
            </h3>
            {focusedSubStrategy && focusedSummary.isCashOnly && (
              <span className="text-xs font-semibold text-secondary">
                · 空仓模式
              </span>
            )}
            {sharedRegimes.length > 1 && (
              <span className="text-xs text-muted">
                · 共用于：{sharedRegimes.map((item) => item.label).join('、')}
              </span>
            )}
          </div>

          {focusedSubKey && focusedSubStrategy && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              {readOnly ? (
                <span className="text-xs tabular-nums text-secondary">
                  目标入选 <strong className="font-semibold text-ink">{focusedSubStrategy.top_k}</strong> 只
                </span>
              ) : (
                <label className="flex items-center gap-2 text-xs font-medium text-secondary">
                  <span>目标入选数</span>
                  <input
                    aria-label={'top_k ' + focusedSubKey}
                    className="field-input !min-h-8 !w-20 !px-2 text-center text-xs tabular-nums"
                    type="number"
                    min="0"
                    step="1"
                    value={topKInput}
                    onChange={(event) => {
                      const raw = event.target.value;
                      setTopKInput(raw);
                      if (raw.trim() === '') return;
                      const parsed = Number(raw);
                      if (!Number.isFinite(parsed)) return;
                      const nextTopK = Math.max(0, Math.trunc(parsed));
                      updateSubStrategy(focusedSubKey, (current) => ({
                        ...current,
                        top_k: nextTopK,
                        ...(nextTopK === 0
                          ? {
                              sell_rank_buffer: null,
                              max_position_weight: null,
                              max_industry_positions: null,
                              exit_mode: null,
                              max_holding_days: null,
                              stop_loss_pct: null,
                              trailing_stop_activate_pct: null,
                              trailing_stop_drawdown_pct: null,
                            }
                          : {}),
                        factors: nextTopK === 0 ? [] : current.factors ?? [],
                      }));
                    }}
                    onBlur={() => {
                      if (topKInput.trim() === '') {
                        setTopKInput(String(focusedSubStrategy.top_k));
                      }
                    }}
                    disabled={busy}
                  />
                </label>
              )}

              {!focusedSummary.isCashOnly && (
                <div className="flex items-center gap-2">
                  <span
                    className={
                      'text-xs font-semibold tabular-nums ' +
                      (focusedSummary.balanced ? 'text-status-ok' : 'text-warning-ink')
                    }
                    role="status"
                  >
                    权重和 {focusedSummary.weightTotal.toFixed(4)}{' '}
                    {focusedSummary.balanced ? '· 已满足 1.0000' : '· 目标 1.0000'}
                  </span>
                  {!readOnly && !busy && !focusedSummary.balanced && focusedSummary.weightTotal > 0 && (
                    <button
                      type="button"
                      className="button-secondary button-sm"
                      onClick={() =>
                        updateSubStrategy(focusedSubKey, (current) => ({
                          ...current,
                          factors: normalizeFactorWeights(current.factors ?? []),
                        }))
                      }
                    >
                      <Scale size={13} aria-hidden="true" />
                      一键归一化
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
        </div>

        {!focusedSubKey || !focusedSubStrategy ? (
          <div className="px-4 py-8 text-center text-xs text-muted">
            当前状态尚未映射有效子策略，请在上方选择目标子策略。
          </div>
        ) : focusedSummary.isCashOnly ? (
          <div className="px-4 py-6 text-xs text-muted">
            当前分支锁定为空仓，因子列表已清空且不参与权重和校验。
          </div>
        ) : (
          <div>
            {(activeConstraints.length > 0 || !readOnly) && (
              <div className="border-b border-line bg-surface/25">
                <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-xs">
                  <span className="tabular-nums text-secondary">
                    <span className="font-medium text-ink">分支约束：</span>
                    {activeConstraints.length > 0 ? activeConstraints.join(' · ') : '默认无额外约束'}
                  </span>
                  {!readOnly && (
                    <button
                      type="button"
                      aria-expanded={constraintsOpen}
                      onClick={() => setConstraintsOpen((open) => !open)}
                      className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-tide-ink transition-colors hover:bg-tide-soft"
                    >
                      <span>{constraintsOpen ? '收起约束' : '调整约束'}</span>
                      <ChevronDown size={13} className={`transition-transform duration-150 ${constraintsOpen ? 'rotate-180' : ''}`} aria-hidden="true" />
                    </button>
                  )}
                </div>
                {!readOnly && constraintsOpen && (
                  <div className="grid grid-cols-[repeat(auto-fit,minmax(130px,1fr))] gap-3 border-t border-line/70 px-4 py-3">
                    <label className="field-label">
                      同行业上限
                      <input
                        aria-label={'同行业上限 ' + focusedSubKey}
                        className="field-input !min-h-8 text-xs tabular-nums"
                        type="number"
                        min="1"
                        step="1"
                        value={focusedSubStrategy.max_industry_positions ?? ''}
                        disabled={busy}
                        onChange={(event) => {
                          const raw = event.target.value.trim();
                          if (raw === '') {
                            updateSubStrategy(focusedSubKey, (current) => ({
                              ...current,
                              max_industry_positions: null,
                            }));
                            return;
                          }
                          const parsed = Number(raw);
                          if (!Number.isFinite(parsed)) return;
                          updateSubStrategy(focusedSubKey, (current) => ({
                            ...current,
                            max_industry_positions: Math.trunc(parsed),
                          }));
                        }}
                      />
                    </label>
                    <label className="field-label">
                      单票上限
                      <input
                        aria-label={'单票上限 ' + focusedSubKey}
                        className="field-input !min-h-8 text-xs tabular-nums"
                        type="number"
                        min="0.01"
                        max="1"
                        step="0.01"
                        value={focusedSubStrategy.max_position_weight ?? ''}
                        disabled={busy}
                        onChange={(event) => {
                          const raw = event.target.value.trim();
                          updateSubStrategy(focusedSubKey, (current) => ({
                            ...current,
                            max_position_weight: raw === '' ? null : Number(raw),
                          }));
                        }}
                      />
                    </label>
                    <label className="field-label">
                      最长持仓日
                      <input
                        aria-label={'最长持仓日 ' + focusedSubKey}
                        className="field-input !min-h-8 text-xs tabular-nums"
                        type="number"
                        min="1"
                        max="252"
                        step="1"
                        value={focusedSubStrategy.max_holding_days ?? ''}
                        disabled={busy}
                        onChange={(event) => {
                          const raw = event.target.value.trim();
                          updateSubStrategy(focusedSubKey, (current) => ({
                            ...current,
                            max_holding_days: raw === '' ? null : Math.trunc(Number(raw)),
                          }));
                        }}
                      />
                    </label>
                    <label className="field-label">
                      硬止损
                      <input
                        aria-label={'硬止损 ' + focusedSubKey}
                        className="field-input !min-h-8 text-xs tabular-nums"
                        type="number"
                        min="0.01"
                        max="0.99"
                        step="0.01"
                        value={focusedSubStrategy.stop_loss_pct ?? ''}
                        disabled={busy}
                        onChange={(event) => {
                          const raw = event.target.value.trim();
                          updateSubStrategy(focusedSubKey, (current) => ({
                            ...current,
                            stop_loss_pct: raw === '' ? null : Number(raw),
                          }));
                        }}
                      />
                    </label>
                    <label className="field-label">
                      移动止盈触发
                      <input
                        aria-label={'移动止盈触发 ' + focusedSubKey}
                        className="field-input !min-h-8 text-xs tabular-nums"
                        type="number"
                        min="0.01"
                        max="4.99"
                        step="0.01"
                        value={focusedSubStrategy.trailing_stop_activate_pct ?? ''}
                        disabled={busy}
                        onChange={(event) => {
                          const raw = event.target.value.trim();
                          updateSubStrategy(focusedSubKey, (current) => ({
                            ...current,
                            trailing_stop_activate_pct: raw === '' ? null : Number(raw),
                          }));
                        }}
                      />
                    </label>
                    <label className="field-label">
                      移动止盈回撤
                      <input
                        aria-label={'移动止盈回撤 ' + focusedSubKey}
                        className="field-input !min-h-8 text-xs tabular-nums"
                        type="number"
                        min="0.01"
                        max="0.99"
                        step="0.01"
                        value={focusedSubStrategy.trailing_stop_drawdown_pct ?? ''}
                        disabled={busy}
                        onChange={(event) => {
                          const raw = event.target.value.trim();
                          updateSubStrategy(focusedSubKey, (current) => ({
                            ...current,
                            trailing_stop_drawdown_pct: raw === '' ? null : Number(raw),
                          }));
                        }}
                      />
                    </label>
                  </div>
                )}
              </div>
            )}

            {focusedRows.length === 0 ? (
              <p className="px-4 py-6 text-center text-xs text-muted">
                尚未添加因子。{readOnly ? '' : '添加后请检查权重和与方向。'}
              </p>
            ) : readOnly ? (
              <div>
                <div className="factor-header-row factor-ro-cols items-center gap-3 border-b border-line bg-surface/60 px-4 py-2 text-xs font-semibold text-muted">
                  <span>因子</span>
                  <span className="text-right">权重</span>
                  <span>占比</span>
                  <span className="text-right">方向</span>
                </div>
                <div className="divide-y divide-line">
                  {focusedRows.map((factor, index) => {
                    const factorMeta = factors.find((item) => item.id === factor.id);
                    const displayName = factorMeta?.display_name ?? factorLabel(factor.id);
                    const directionValue = factor.direction ?? factorMeta?.default_direction ?? '';
                    const directionRequired = factorMeta?.default_direction === null;
                    const ratioPct = focusedSummary.weightTotal > 0
                      ? Math.min(100, Math.max(0, Math.round((factor.weight / focusedSummary.weightTotal) * 100)))
                      : 0;
                    const days = factorMeta?.lookback_days ?? 0;
                    const needLookback = days > 0
                      && !displayName.includes(`${days} 日`)
                      && !displayName.includes(`${days}日`);
                    const metaParts = [
                      factorMeta ? factorCategoryLabel(factorMeta.category) : null,
                      needLookback ? `${days} 日` : null,
                      factor.id,
                      factorMeta?.requires_fundamental ? '需财报' : null,
                    ].filter(Boolean);
                    return (
                      <div
                        key={focusedSubKey + '-' + factor.id + '-' + String(index)}
                        className="factor-ro-row px-4 py-3"
                      >
                        <div className="min-w-0">
                          <div className="truncate text-sm font-medium text-ink">{displayName}</div>
                          <div className="mt-0.5 truncate text-xs text-muted">
                            {metaParts.map((part, partIndex) => (
                              <span key={String(partIndex)}>
                                {partIndex > 0 && ' · '}
                                <span className={part === factor.id ? 'font-mono' : undefined}>{part}</span>
                              </span>
                            ))}
                          </div>
                        </div>
                        <div className="text-right text-sm font-medium tabular-nums text-ink">
                          {formatFixedNumber(factor.weight, 2)}
                        </div>
                        <div className="factor-ro-ratio flex items-center gap-2">
                          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-surface-raised">
                            <div
                              className={'h-full rounded-full ' + (focusedSummary.balanced ? 'bg-tide' : 'bg-warning')}
                              style={{ width: `${String(ratioPct)}%` }}
                            />
                          </div>
                          <span className="w-9 text-right text-xs tabular-nums text-secondary">{ratioPct}%</span>
                        </div>
                        <div
                          className={
                            'text-right text-xs font-medium ' +
                            (directionValue
                              ? 'text-secondary'
                              : directionRequired
                                ? 'text-warning-ink'
                                : 'text-muted')
                          }
                        >
                          {directionValue === 'asc'
                            ? '升序'
                            : directionValue === 'desc'
                              ? '降序'
                              : directionRequired
                                ? '未指定'
                                : '默认'}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            ) : (
              <div>
                <div className="factor-header-row factor-edit-cols items-center gap-2.5 border-b border-line bg-surface/60 px-4 py-2 text-xs font-semibold text-muted">
                  <span>因子与说明</span>
                  <span>权重</span>
                  <span>占比</span>
                  <span>方向</span>
                  <span className="sr-only">操作</span>
                </div>
                <div className="divide-y divide-line">
                  {focusedRows.map((factor, index) => {
                    const factorMeta = factors.find((item) => item.id === factor.id);
                    const directionValue = factor.direction ?? factorMeta?.default_direction ?? '';
                    const directionRequired = factorMeta?.default_direction === null;
                    const ratioPct = focusedSummary.weightTotal > 0
                      ? Math.min(100, Math.max(0, Math.round((factor.weight / focusedSummary.weightTotal) * 100)))
                      : 0;
                    return (
                      <div
                        key={focusedSubKey + '-' + factor.id + '-' + String(index)}
                        className="factor-edit-row px-4 py-2.5"
                      >
                        <div className="min-w-0">
                          <select
                            aria-label={'因子 ' + focusedSubKey + ' ' + String(index + 1)}
                            className="field-input !min-h-8 min-w-0 text-xs"
                            value={factor.id}
                            onChange={(event) => {
                              const selectedFactor = factors.find((item) => item.id === event.target.value);
                              updateSubStrategy(focusedSubKey, (current) => ({
                                ...current,
                                factors: (current.factors ?? []).map((item, itemIndex) =>
                                  itemIndex === index
                                    ? { ...item, id: event.target.value, direction: selectedFactor?.default_direction ?? null }
                                    : item,
                                ),
                              }));
                            }}
                            disabled={busy}
                          >
                            <option value="">请选择因子</option>
                            {factors.map((item) => (
                              <option value={item.id} key={item.id}>
                                {formatFactorOptionLabel(item)}
                              </option>
                            ))}
                          </select>
                          {factorMeta && (
                            <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs leading-4 text-muted">
                              <span className="font-mono">{factorMeta.id}</span>
                              {factorMeta.requires_fundamental && <span>· 需要财报数据</span>}
                              {directionRequired && !directionValue && <span className="font-medium text-warning-ink">· 请选择升序或降序</span>}
                            </p>
                          )}
                        </div>

                        <input
                          aria-label={'权重 ' + focusedSubKey + ' ' + String(index + 1)}
                          className="field-input !min-h-8 text-xs tabular-nums"
                          type="number"
                          min="0"
                          max="1"
                          step="0.01"
                          value={factor.weight}
                          onChange={(event) => {
                            const weight = Number(event.target.value) || 0;
                            updateSubStrategy(focusedSubKey, (current) => ({
                              ...current,
                              factors: (current.factors ?? []).map((item, itemIndex) =>
                                itemIndex === index ? { ...item, weight } : item,
                              ),
                            }));
                          }}
                          disabled={busy}
                        />

                        <div className="flex items-center gap-2">
                          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-surface-raised">
                            <div
                              className={'h-full rounded-full ' + (focusedSummary.balanced ? 'bg-tide' : 'bg-warning')}
                              style={{ width: `${String(ratioPct)}%` }}
                            />
                          </div>
                          <span className="w-9 text-right text-xs tabular-nums text-muted">{ratioPct}%</span>
                        </div>

                        <select
                          aria-label={'方向 ' + focusedSubKey + ' ' + String(index + 1)}
                          className="field-input !min-h-8 text-xs"
                          value={directionValue}
                          required={directionRequired}
                          onChange={(event) => {
                            const direction = event.target.value === '' ? null : (event.target.value as 'asc' | 'desc');
                            updateSubStrategy(focusedSubKey, (current) => ({
                              ...current,
                              factors: (current.factors ?? []).map((item, itemIndex) =>
                                itemIndex === index ? { ...item, direction } : item,
                              ),
                            }));
                          }}
                          disabled={busy}
                        >
                          {!directionRequired && <option value="">使用因子默认方向</option>}
                          {directionRequired && <option value="">请选择方向</option>}
                          <option value="asc">升序</option>
                          <option value="desc">降序</option>
                        </select>

                        <button
                          className="icon-button !min-h-8 !min-w-8 border border-line bg-panel"
                          type="button"
                          aria-label={'删除因子 ' + focusedSubKey + ' ' + String(index + 1)}
                          onClick={() =>
                            updateSubStrategy(focusedSubKey, (current) => ({
                              ...current,
                              factors: (current.factors ?? []).filter((_, itemIndex) => itemIndex !== index),
                            }))
                          }
                          disabled={busy}
                        >
                          <Trash2 size={14} aria-hidden="true" />
                        </button>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {!readOnly && (
              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line bg-surface/30 px-4 py-2.5">
                <button
                  className="button-secondary button-sm"
                  type="button"
                  onClick={() => {
                    const firstFactor = factors[0];
                    if (!firstFactor) return;
                    updateSubStrategy(focusedSubKey, (current) => ({
                      ...current,
                      factors: [
                        ...(current.factors ?? []),
                        { id: firstFactor.id, weight: 0, direction: firstFactor.default_direction },
                      ],
                    }));
                  }}
                  disabled={busy || factors.length === 0}
                >
                  <Plus size={13} aria-hidden="true" />
                  添加因子
                </button>
                <span className="text-xs text-muted">
                  共 {focusedRows.length} 个因子 · 因子目录由本地引擎提供
                </span>
              </div>
            )}
          </div>
        )}
      </section>

      {(missingStFilter || missingSuspensionFilter) && (
        <div
          className="notice-strip flex flex-wrap items-center justify-between gap-2 text-xs text-ink"
          role="alert"
        >
          <span className="inline-flex items-center gap-1.5 font-medium text-warning-ink">
            <ShieldAlert size={14} aria-hidden="true" />
            股票池过滤缺少安全排除项（ST 或停牌），可能影响回测与选股质量。
          </span>
          <button type="button" className="font-semibold text-tide-ink hover:underline" onClick={onOpenFilters}>
            前往股票池过滤修复
          </button>
        </div>
      )}

      {riskSummary && onOpenRisk && (
        <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-xs text-muted">
          <span>{riskSummary}</span>
          <button
            type="button"
            className="inline-flex items-center gap-1 font-medium text-tide-ink hover:underline"
            onClick={onOpenRisk}
          >
            <span>查看调度与风控</span>
            <ArrowRight size={13} aria-hidden="true" />
          </button>
        </div>
      )}
    </div>
  );
}
