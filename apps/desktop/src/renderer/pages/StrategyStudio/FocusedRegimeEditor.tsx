import { useEffect, useState } from 'react';
import { ArrowRight, Plus, Scale, ShieldAlert, Trash2 } from 'lucide-react';
import { shortTermStateLabel } from '../../../shared/labels';
import {
  REGIMES,
  formatFilterChip,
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

const MACRO_ROUTES = [
  { key: 'MACRO_BULL', label: '宏观偏多' },
  { key: 'MACRO_DEFENSIVE', label: '宏观防御' },
] as const;

const SENTIMENT_ORDER = [
  'ST_BULL_ACTIVE',
  'ST_OSC_ACTIVE',
  'ST_BEAR_REBOUND',
  'ST_CASH_DEFENSE',
] as const;

export function FocusedRegimeEditor({
  config,
  factors,
  focusedRegime,
  readOnly,
  busy,
  onSelectRegime,
  onOpenFilters,
  onConfigChange,
}: {
  config: StrategyConfig;
  factors: StrategyDetail['available_factors'];
  focusedRegime: RegimeKey;
  readOnly: boolean;
  busy: boolean;
  onSelectRegime: (regime: RegimeKey) => void;
  onOpenFilters: () => void;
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

  useEffect(() => {
    if (!focusedSubKey || focusedTopK === undefined) {
      setTopKInput('');
      return;
    }
    setTopKInput(String(focusedTopK));
  }, [focusedSubKey, focusedTopK]);
  const focusedSummary = subStrategyWeightSummary(focusedSubStrategy);
  const focusedRows = focusedSubStrategy?.factors ?? [];

  const updateRoute = (regime: string, value: string) => onConfigChange((current) => ({
    ...current,
    routes: { ...current.routes, [regime]: value },
  }));

  const updateMacroRoute = (macroKey: string, value: string) => onConfigChange((current) => ({
    ...current,
    macro_routes: { ...current.macro_routes, [macroKey]: value },
  }));

  const updateExposureOverlay = (
    update: (current: NonNullable<StrategyConfig['exposure_overlay']>) => NonNullable<StrategyConfig['exposure_overlay']>,
  ) => onConfigChange((current) => {
    if (!current.exposure_overlay) return current;
    return {
      ...current,
      exposure_overlay: update(current.exposure_overlay),
    };
  });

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
    <div className="space-y-3">
      <section aria-label="五态路由与聚焦切换">
        <div className="kpi-matrix grid-cols-2 sm:grid-cols-3 xl:grid-cols-5">
          {REGIMES.map((regime) => {
            const subKey = config.routes[regime.key] ?? '';
            const subStrategy = subKey ? config.sub_strategies[subKey] : undefined;
            const summary = subStrategyWeightSummary(subStrategy);
            const isFocused = focusedRegime === regime.key;
            const weightPct = Math.round(summary.weightTotal * 100);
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
                    disabled={readOnly || busy || subStrategies.length === 0}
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

      {config.macro_routes && (
        <section aria-label="宏观周期路由映射">
          <div className="kpi-matrix grid-cols-1 sm:grid-cols-2">
            {MACRO_ROUTES.map((item) => {
              const subKey = config.macro_routes?.[item.key] ?? '';
              const subStrategy = subKey ? config.sub_strategies[subKey] : undefined;
              const industryText = subStrategy?.max_industry_positions
                ? `同行业 ≤ ${subStrategy.max_industry_positions}`
                : null;
              const weightText = subStrategy?.max_position_weight
                ? `单票 ≤ ${Math.round(subStrategy.max_position_weight * 100)}%`
                : null;
              return (
                <div key={item.key} className="bg-panel p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-ink">{item.label}</span>
                    <span className="font-mono text-xs text-muted">{item.key}</span>
                  </div>
                  <div className="mt-2">
                    <select
                      aria-label={'宏观路由 ' + item.key}
                      className="field-input !min-h-8 !rounded-md !px-2 font-mono text-xs"
                      value={subKey}
                      onChange={(event) => updateMacroRoute(item.key, event.target.value)}
                      disabled={readOnly || busy || subStrategies.length === 0}
                    >
                      <option value="">请选择子策略</option>
                      {subStrategies.map(([key]) => (
                        <option value={key} key={key}>
                          {key}
                        </option>
                      ))}
                    </select>
                  </div>
                  <p className="mt-1.5 text-xs tabular-nums text-muted">
                    {!subStrategy
                      ? '待配置'
                      : subStrategy.top_k === 0
                        ? '空仓防御'
                        : [`Top ${subStrategy.top_k}`, industryText, weightText].filter(Boolean).join(' · ')}
                  </p>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {config.sentiment_routes && (
        <section aria-label="短线情绪路由映射">
          <div className="kpi-matrix grid-cols-2 xl:grid-cols-4">
            {SENTIMENT_ORDER.map((stateKey) => {
              const subKey = config.sentiment_routes?.[stateKey] ?? '';
              const subStrategy = subKey ? config.sub_strategies[subKey] : undefined;
              const weightText = subStrategy?.max_position_weight
                ? `单票 ≤ ${Math.round(subStrategy.max_position_weight * 100)}%`
                : null;
              const holdText = subStrategy?.max_holding_days
                ? `最长 ${subStrategy.max_holding_days} 日`
                : null;
              return (
                <div key={stateKey} className="bg-panel p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-ink">{shortTermStateLabel(stateKey)}</span>
                    <span className="font-mono text-xs text-muted">{subKey || '未映射'}</span>
                  </div>
                  <p className="mt-1 text-xs tabular-nums text-muted">
                    {!subStrategy
                      ? '待配置'
                      : subStrategy.top_k === 0
                        ? '空仓防御'
                        : [`Top ${subStrategy.top_k}`, weightText, holdText].filter(Boolean).join(' · ')}
                  </p>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {config.exposure_overlay && (
        <section className="panel-surface overflow-hidden" aria-label="仓位控险叠加">
          <div className="border-b border-line bg-surface/40 px-4 py-2.5">
            <h3 className="text-xs font-semibold text-ink">仓位控险叠加</h3>
          </div>
          <div className="grid grid-cols-2 gap-3 px-4 py-3 sm:grid-cols-4 lg:grid-cols-7">
            <label className="field-label">
              模式
              <select
                aria-label="控险模式"
                className="field-input !min-h-8 font-mono text-xs"
                value={config.exposure_overlay.mode}
                disabled={readOnly || busy}
                onChange={(event) =>
                  updateExposureOverlay((current) => ({
                    ...current,
                    mode: event.target.value as 'vol_prop' | 'vol_slot',
                  }))
                }
              >
                <option value="vol_prop">vol_prop</option>
                <option value="vol_slot">vol_slot</option>
              </select>
            </label>
            <label className="field-label">
              目标波动率
              <input
                aria-label="目标波动率"
                className="field-input !min-h-8 text-xs tabular-nums"
                type="number"
                min="0.06"
                max="1"
                step="0.01"
                value={config.exposure_overlay.target_vol}
                disabled={readOnly || busy}
                onChange={(event) => {
                  const raw = event.target.value.trim();
                  if (raw === '') return;
                  const parsed = Number(raw);
                  if (!Number.isFinite(parsed)) return;
                  updateExposureOverlay((current) => ({ ...current, target_vol: parsed }));
                }}
              />
            </label>
            <label className="field-label">
              最低仓位
              <input
                aria-label="最低仓位"
                className="field-input !min-h-8 text-xs tabular-nums"
                type="number"
                min="0"
                max="1"
                step="0.01"
                value={config.exposure_overlay.min_exposure ?? ''}
                disabled={readOnly || busy}
                onChange={(event) => {
                  const raw = event.target.value.trim();
                  if (raw === '') return;
                  const parsed = Number(raw);
                  if (!Number.isFinite(parsed)) return;
                  updateExposureOverlay((current) => ({ ...current, min_exposure: parsed }));
                }}
              />
            </label>
            <label className="field-label">
              防御上限
              <input
                aria-label="防御上限"
                className="field-input !min-h-8 text-xs tabular-nums"
                type="number"
                min="0.01"
                max="1"
                step="0.01"
                value={config.exposure_overlay.defensive_cap ?? ''}
                disabled={readOnly || busy}
                onChange={(event) => {
                  const raw = event.target.value.trim();
                  if (raw === '') return;
                  const parsed = Number(raw);
                  if (!Number.isFinite(parsed)) return;
                  updateExposureOverlay((current) => ({ ...current, defensive_cap: parsed }));
                }}
              />
            </label>
            <label className="field-label">
              调仓死区
              <input
                aria-label="调仓死区"
                className="field-input !min-h-8 text-xs tabular-nums"
                type="number"
                min="0"
                max="0.5"
                step="0.01"
                value={config.exposure_overlay.deadband ?? ''}
                disabled={readOnly || busy}
                onChange={(event) => {
                  const raw = event.target.value.trim();
                  if (raw === '') return;
                  const parsed = Number(raw);
                  if (!Number.isFinite(parsed)) return;
                  updateExposureOverlay((current) => ({ ...current, deadband: parsed }));
                }}
              />
            </label>
            <label className="field-label">
              最少持仓槽
              <input
                aria-label="最少持仓槽"
                className="field-input !min-h-8 text-xs tabular-nums"
                type="number"
                min="0"
                step="1"
                value={config.exposure_overlay.min_slots ?? ''}
                disabled={readOnly || busy}
                onChange={(event) => {
                  const raw = event.target.value.trim();
                  if (raw === '') return;
                  const parsed = Number(raw);
                  if (!Number.isFinite(parsed)) return;
                  updateExposureOverlay((current) => ({ ...current, min_slots: Math.trunc(parsed) }));
                }}
              />
            </label>
            <label className="field-label">
              再入场冷却日
              <input
                aria-label="再入场冷却日"
                className="field-input !min-h-8 text-xs tabular-nums"
                type="number"
                min="0"
                max="60"
                step="1"
                value={config.exposure_overlay.reentry_cooldown_days ?? ''}
                disabled={readOnly || busy}
                onChange={(event) => {
                  const raw = event.target.value.trim();
                  if (raw === '') return;
                  const parsed = Number(raw);
                  if (!Number.isFinite(parsed)) return;
                  updateExposureOverlay((current) => ({
                    ...current,
                    reentry_cooldown_days: Math.trunc(parsed),
                  }));
                }}
              />
            </label>
          </div>
        </section>
      )}

      {config.etf_allocation && (
        <section
          className="panel-surface space-y-2.5 p-4"
          aria-labelledby="etf-allocation-title"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-ink" id="etf-allocation-title">
                跨资产 ETF 配置（{config.etf_allocation.mode === 'equal_weight' ? '等权再平衡' : '反波动率风险平价'}）
              </h3>
              <p className="mt-0.5 text-xs text-muted">
                独立于 A 股日线与宏观状态机；可在「YAML 配置」中克隆自定义标的与参数。
              </p>
            </div>
            <span className="rounded bg-surface px-2 py-0.5 text-xs font-medium tabular-nums text-secondary">
              单只上限 {Math.round((config.etf_allocation.max_weight ?? 0.5) * 100)}%
            </span>
          </div>
          <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
            <div className="rounded-lg border border-line bg-surface/40 px-3 py-2">
              <div className="text-muted">配置标的</div>
              <div className="mt-1 font-mono font-semibold text-ink">
                {config.etf_allocation.symbols.join(' · ')}
              </div>
            </div>
            <div className="rounded-lg border border-line bg-surface/40 px-3 py-2">
              <div className="text-muted">波动率窗口</div>
              <div className="mt-1 font-semibold tabular-nums text-ink">
                {config.etf_allocation.vol_window_days ?? 60} 个交易日
              </div>
            </div>
            <div className="rounded-lg border border-line bg-surface/40 px-3 py-2">
              <div className="text-muted">单只权重上限</div>
              <div className="mt-1 font-semibold tabular-nums text-ink">
                {Math.round((config.etf_allocation.max_weight ?? 0.5) * 100)}%
              </div>
            </div>
            <div className="rounded-lg border border-line bg-surface/40 px-3 py-2">
              <div className="text-muted">偏离再平衡死区</div>
              <div className="mt-1 font-semibold tabular-nums text-ink">
                {Math.round((config.etf_allocation.rebalance_deadband ?? 0.05) * 100)}%
              </div>
            </div>
          </div>
        </section>
      )}

      <section
        className="panel-surface overflow-hidden"
        aria-labelledby="focused-substrategy-title"
      >
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface/40 px-4 py-3">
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
          </div>

          {focusedSubKey && focusedSubStrategy && (
            <div className="flex flex-wrap items-center gap-3">
              <label className="flex items-center gap-2 text-xs font-medium text-secondary">
                <span>目标入选数（top_k）</span>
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
                  disabled={readOnly || busy}
                />
              </label>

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
            {(focusedSubStrategy.exit_mode === 'rules'
              || focusedSubStrategy.max_position_weight != null
              || focusedSubStrategy.max_industry_positions != null
              || focusedSubStrategy.max_holding_days != null
              || focusedSubStrategy.stop_loss_pct != null
              || focusedSubStrategy.trailing_stop_activate_pct != null) && (
              <div className="grid grid-cols-2 gap-3 border-b border-line bg-surface/25 px-4 py-3 sm:grid-cols-3 lg:grid-cols-6">
                <label className="field-label">
                  同行业上限
                  <input
                    aria-label={'同行业上限 ' + focusedSubKey}
                    className="field-input !min-h-8 text-xs tabular-nums"
                    type="number"
                    min="1"
                    step="1"
                    value={focusedSubStrategy.max_industry_positions ?? ''}
                    disabled={readOnly || busy}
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
                    disabled={readOnly || busy}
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
                    disabled={readOnly || busy}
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
                    disabled={readOnly || busy}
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
                    disabled={readOnly || busy}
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
                    disabled={readOnly || busy}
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
            {focusedRows.length === 0 ? (
              <p className="px-4 py-6 text-center text-xs text-muted">
                尚未添加因子。添加后请检查权重和与方向。
              </p>
            ) : (
              <div>
                <div className="hidden grid-cols-[minmax(0,1.5fr)_104px_92px_136px_34px] items-center gap-2.5 border-b border-line bg-surface/60 px-4 py-2 text-xs font-semibold text-muted md:grid">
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
                        className="grid grid-cols-1 items-start gap-2.5 px-4 py-2.5 md:grid-cols-[minmax(0,1.5fr)_104px_92px_136px_34px] md:items-center"
                      >
                        <div className="min-w-0 2xl:grid 2xl:grid-cols-[min(54%,36rem)_minmax(0,1fr)] 2xl:items-center 2xl:gap-3">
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
                            disabled={readOnly || busy}
                          >
                            <option value="">请选择因子</option>
                            {factors.map((item) => (
                              <option value={item.id} key={item.id}>
                                {item.display_name} · {item.category} · {item.lookback_days} 日
                              </option>
                            ))}
                          </select>
                          {factorMeta && (
                            <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs leading-4 text-muted 2xl:mt-0">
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
                          disabled={readOnly || busy}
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
                          disabled={readOnly || busy}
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
                          disabled={readOnly || busy}
                        >
                          <Trash2 size={14} aria-hidden="true" />
                        </button>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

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
                disabled={readOnly || busy || factors.length === 0}
              >
                <Plus size={13} aria-hidden="true" />
                添加因子
              </button>
              <span className="text-xs text-muted">
                共 {focusedRows.length} 个因子 · 因子目录由本地引擎提供
              </span>
            </div>
          </div>
        )}
      </section>

      <section
        className="panel-surface flex flex-wrap items-center justify-between gap-2 px-4 py-3"
        aria-label="股票池过滤摘要"
      >
        <div className="meta-row min-w-0">
          <span className="font-semibold text-ink">股票池过滤 ({filters.length})</span>
          {(missingStFilter || missingSuspensionFilter) && (
            <span className="inline-flex items-center gap-1 font-semibold text-warning-ink">
              <ShieldAlert size={13} aria-hidden="true" />
              安全条件缺失
            </span>
          )}
          {filters.slice(0, 4).map((filter, index) => (
            <span
              key={filter.field + '-' + String(index)}
              className="font-mono text-xs text-secondary"
            >
              {formatFilterChip(filter)}
            </span>
          ))}
          {filters.length > 4 && (
            <span className="text-xs text-muted">+{filters.length - 4} 项</span>
          )}
        </div>
        <button type="button" className="button-secondary button-sm" onClick={onOpenFilters}>
          编辑过滤条件
        </button>
      </section>
    </div>
  );
}
