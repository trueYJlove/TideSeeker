import { useEffect, useState } from 'react';
import { ArrowRight, Plus, Scale, ShieldAlert, Trash2 } from 'lucide-react';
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
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-5">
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
                  'rounded-xl border p-2.5 transition-colors ' +
                  (isFocused
                    ? 'border-tide bg-tide-soft/50 shadow-card'
                    : 'border-line bg-panel hover:border-line-strong hover:bg-surface/60')
                }
              >
                <button
                  type="button"
                  aria-pressed={isFocused}
                  onClick={() => onSelectRegime(regime.key)}
                  className="flex w-full items-center justify-between gap-1.5 text-left"
                >
                  <span className="truncate text-xs font-semibold text-ink">{regime.label}</span>
                  {subStrategy ? (
                    summary.isCashOnly ? (
                      <span className="shrink-0 rounded bg-surface-raised px-1.5 py-0.5 text-[11px] font-medium text-secondary">
                        空仓模式
                      </span>
                    ) : (
                      <span
                        className={
                          'shrink-0 rounded px-1.5 py-0.5 font-mono text-[11px] font-semibold ' +
                          (summary.balanced ? 'bg-fall-soft text-fall' : 'bg-warning-soft text-warning')
                        }
                      >
                        {weightPct}%
                      </span>
                    )
                  ) : (
                    <span className="shrink-0 rounded bg-rise-soft px-1.5 py-0.5 text-[11px] font-medium text-rise">
                      未映射
                    </span>
                  )}
                </button>

                <div className="mt-2">
                  <select
                    aria-label={'五态路由 ' + regime.key}
                    className="field-input !min-h-7 !rounded-md !px-2 font-mono text-[11px]"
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
                  onClick={() => onSelectRegime(regime.key)}
                  className="mt-1.5 flex w-full items-center justify-between text-[11px] text-muted hover:text-ink"
                >
                  <span className="font-mono">{regime.key}</span>
                  <span>
                    {subStrategy
                      ? summary.isCashOnly
                        ? 'Top 0'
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
        className="overflow-hidden rounded-2xl border border-line bg-panel shadow-card"
        aria-labelledby="focused-substrategy-title"
      >
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface/40 px-4 py-3">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <span className="rounded-md bg-tide-soft px-2 py-0.5 text-xs font-semibold text-tide-ink">
              {focusedRegimeMeta.label}
            </span>
            <ArrowRight size={13} className="shrink-0 text-muted" aria-hidden="true" />
            <h3 className="truncate font-mono text-sm font-semibold text-ink" id="focused-substrategy-title">
              {focusedSubKey || '未映射子策略'}
            </h3>
            {focusedSubStrategy && focusedSummary.isCashOnly && (
              <span className="rounded-md bg-surface-raised px-2 py-0.5 text-xs font-semibold text-secondary">
                空仓模式
              </span>
            )}
          </div>

          {focusedSubKey && focusedSubStrategy && (
            <div className="flex flex-wrap items-center gap-3">
              <label className="flex items-center gap-2 text-xs font-medium text-secondary">
                <span>目标入选数（top_k）</span>
                <input
                  aria-label={'top_k ' + focusedSubKey}
                  className="field-input !min-h-8 !w-20 !px-2 text-center font-mono text-xs"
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
                      'rounded-md px-2 py-1 font-mono text-xs font-semibold ' +
                      (focusedSummary.balanced ? 'bg-fall-soft text-fall' : 'bg-warning-soft text-warning')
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
            {focusedRows.length === 0 ? (
              <p className="px-4 py-6 text-center text-xs text-muted">
                尚未添加因子。添加后请检查权重和与方向。
              </p>
            ) : (
              <div>
                <div className="hidden grid-cols-[minmax(0,1.5fr)_104px_92px_136px_34px] items-center gap-2.5 border-b border-line bg-surface/60 px-4 py-2 text-[11px] font-semibold text-muted md:grid">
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
                            <p className="mt-1 truncate text-[11px] leading-4 text-muted 2xl:mt-0 2xl:whitespace-normal">
                              {factorMeta.display_name} · {factorMeta.category} · 回看 {factorMeta.lookback_days} 日
                              {factorMeta.requires_fundamental ? ' · 需要财报数据' : ''}
                              {directionRequired && !directionValue ? ' · 请选择升序或降序' : ''}
                            </p>
                          )}
                        </div>

                        <input
                          aria-label={'权重 ' + focusedSubKey + ' ' + String(index + 1)}
                          className="field-input !min-h-8 font-mono text-xs"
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
                          <span className="w-8 text-right font-mono text-[11px] text-muted">{ratioPct}%</span>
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
              <span className="text-[11px] text-muted">
                共 {focusedRows.length} 个因子 · 因子目录由本地引擎提供
              </span>
            </div>
          </div>
        )}
      </section>

      <section
        className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-panel px-4 py-2.5"
        aria-label="股票池过滤摘要"
      >
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          <span className="text-xs font-semibold text-ink">股票池过滤 ({filters.length})</span>
          {(missingStFilter || missingSuspensionFilter) && (
            <span className="inline-flex items-center gap-1 rounded bg-warning-soft px-1.5 py-0.5 text-[11px] font-medium text-warning">
              <ShieldAlert size={12} aria-hidden="true" />
              安全条件缺失
            </span>
          )}
          {filters.slice(0, 4).map((filter, index) => (
            <span
              key={filter.field + '-' + String(index)}
              className="rounded bg-surface px-2 py-0.5 font-mono text-[11px] text-secondary"
            >
              {formatFilterChip(filter)}
            </span>
          ))}
          {filters.length > 4 && (
            <span className="text-[11px] text-muted">+{filters.length - 4} 项</span>
          )}
        </div>
        <button type="button" className="button-secondary button-sm" onClick={onOpenFilters}>
          编辑过滤条件
        </button>
      </section>
    </div>
  );
}
