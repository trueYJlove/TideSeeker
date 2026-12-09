import { useCallback, useEffect, useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, ChevronRight, Copy, FilePlus2, Play, Plus, RefreshCw, Save, Search, ShieldAlert, ShieldCheck, Trash2, X } from 'lucide-react';
import type { components } from '../../../shared/api-types';
import type { ApiError } from '../../../shared/ipc-contract';
import { ErrorBanner } from '../../components/ErrorBanner';
import { ApiRequestError, requireApiData } from '../../lib/api-client';
import { useJobStore } from '../../lib/job-store';
import type { Page } from '../../lib/navigation';

type StrategyConfig = components['schemas']['StrategyConfig'];
type StrategyMetadata = components['schemas']['StrategyMetadata'];
type StrategyDetail = components['schemas']['StrategyDetailResponse'];
type StrategyValidation = components['schemas']['StrategyValidationResponse'];
type ValidatedStrategy = StrategyValidation & {
  parsed_config: StrategyConfig;
  normalized_yaml: string;
};
type ValidationIssue = components['schemas']['StrategyValidationError'];
type UniverseFilter = components['schemas']['UniverseFilter'];
type FilterSchema = components['schemas']['UniverseFilterSchema'];
type FilterOperator = UniverseFilter['op'];
type NavigationGuard = (target: Page) => boolean;
const EMPTY_STRATEGY_ITEMS: StrategyMetadata[] = [];

const REGIMES = [
  { key: 'BULL_LARGE', label: '大盘趋势' },
  { key: 'BULL_SMALL', label: '小盘趋势' },
  { key: 'OSC_LARGE', label: '大盘震荡' },
  { key: 'OSC_SMALL', label: '小盘震荡' },
  { key: 'BEAR_RISK_OFF', label: '风险防御' },
] as const;

const REASON_MESSAGES: Record<string, string> = {
  STRATEGY_ALREADY_EXISTS: '策略 ID 已存在，请换一个 ID。',
  BUILTIN_STRATEGY_IMMUTABLE: '内置策略受保护，请先复制为自定义策略后再编辑。',
  STRATEGY_INACTIVE: '该策略已停用，请先启用后再发起回测。',
};

function cloneConfig(config: StrategyConfig): StrategyConfig {
  return {
    ...config,
    universe_filters: (config.universe_filters ?? []).map((item) => ({
      ...item,
      value: Array.isArray(item.value) ? [...item.value] : item.value,
    })),
    sub_strategies: Object.fromEntries(Object.entries(config.sub_strategies).map(([key, value]) => [
      key,
      { ...value, factors: (value.factors ?? []).map((factor) => ({ ...factor })) },
    ])),
    routes: { ...config.routes },
  };
}

function apiErrorReason(details: unknown): string | null {
  if (typeof details !== 'object' || details === null || !('reason' in details)) return null;
  return typeof details.reason === 'string' ? details.reason : null;
}

function displayApiError(error: unknown): ApiError {
  if (error instanceof ApiRequestError) {
    const reason = apiErrorReason(error.apiError.details);
    return {
      ...error.apiError,
      message: reason ? REASON_MESSAGES[reason] ?? error.apiError.message : error.apiError.message,
    };
  }
  return {
    code: 'API_ERROR',
    message: error instanceof Error ? error.message : '策略请求失败，请稍后重试。',
    details: null,
  };
}

function validationPath(issue: ValidationIssue): string {
  return issue.loc.map((part) => String(part)).join(' › ') || '配置';
}

function ValidationIssues({ issues, invalid = false }: { issues: ValidationIssue[]; invalid?: boolean }) {
  if (!invalid && issues.length === 0) return null;
  return (
    <section className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-950" role="alert" aria-live="assertive">
      <h3 className="font-semibold">配置未通过校验</h3>
      {issues.length === 0 ? (
        <p className="mt-1">引擎未返回具体字段错误，请检查配置后重试。</p>
      ) : (
        <ul className="mt-2 space-y-1.5">
          {issues.map((issue, index) => (
            <li className="break-words" key={validationPath(issue) + issue.code + String(index)}>
              <code className="rounded bg-rose-100 px-1 py-0.5">{validationPath(issue)}</code>
              <span className="ml-2 font-semibold">{issue.code}</span>
              <span className="ml-2">{issue.message}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function fieldKind(schema: FilterSchema, field: string): 'boolean' | 'text' | 'number' | null {
  if (schema.boolean_fields.includes(field)) return 'boolean';
  if (schema.text_fields.includes(field)) return 'text';
  if (schema.numeric_fields.includes(field)) return 'number';
  return null;
}

function allowedOperators(schema: FilterSchema, field: string): FilterOperator[] {
  const kind = fieldKind(schema, field);
  const fieldOperators = kind === 'boolean'
    ? ['eq', 'ne']
    : kind === 'number'
      ? ['eq', 'ne', 'gt', 'gte', 'lt', 'lte']
      : ['eq', 'ne', 'in', 'not_in'];
  return schema.operators.filter((operator): operator is FilterOperator => fieldOperators.includes(operator));
}

function defaultFilter(field: string, schema: FilterSchema): UniverseFilter {
  const kind = fieldKind(schema, field);
  const operator = allowedOperators(schema, field)[0] ?? 'eq';
  if (kind === 'boolean') return { field, op: operator, value: false };
  if (kind === 'number') return { field, op: operator, value: 0 };
  if (operator === 'in' || operator === 'not_in') {
    return { field, op: operator, value: [field === 'board' ? schema.boards[0] ?? 'MAIN' : ''] };
  }
  return { field, op: operator, value: field === 'board' ? schema.boards[0] ?? '' : '' };
}

function switchFilterOperator(filter: UniverseFilter, operator: FilterOperator, schema: FilterSchema): UniverseFilter {
  const kind = fieldKind(schema, filter.field);
  let value = filter.value;
  if (kind === 'boolean') {
    value = typeof value === 'boolean' ? value : false;
  } else if (kind === 'number') {
    value = typeof value === 'number' ? value : 0;
  } else if (operator === 'in' || operator === 'not_in') {
    value = Array.isArray(value) ? value : [typeof value === 'string' && value ? value : filter.field === 'board' ? schema.boards[0] ?? 'MAIN' : ''];
  } else if (Array.isArray(value)) {
    value = value[0] ?? '';
  } else if (typeof value !== 'string') {
    value = '';
  }
  return { ...filter, op: operator, value };
}

function hasExcludeFilter(filters: UniverseFilter[], field: string): boolean {
  return filters.some((item) => item.field === field && item.op === 'eq' && item.value === false);
}

function filterValueText(value: UniverseFilter['value']): string {
  return Array.isArray(value) ? value.join(', ') : String(value);
}

function ValidationErrorBanner({ error }: { error: ApiError }) {
  return <ErrorBanner error={error} />;
}

function StrategyListItem({
  strategy,
  selected,
  onSelect,
}: {
  strategy: StrategyMetadata;
  selected: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      className={'w-full rounded-xl border px-3 py-3 text-left transition-colors ' + (selected ? 'border-tide/30 bg-tide-soft/70' : 'border-transparent hover:border-line hover:bg-slate-50')}
      type="button"
      aria-current={selected ? 'true' : undefined}
      onClick={onSelect}
    >
      <span className="flex min-w-0 items-center gap-2">
        <span className="min-w-0 flex-1 truncate text-sm font-semibold text-ink">{strategy.id}</span>
        {selected && <ChevronRight size={15} className="shrink-0 text-tide" aria-hidden="true" />}
      </span>
      <span className="mt-2 flex flex-wrap items-center gap-1.5">
        <span className={'rounded-full px-2 py-0.5 text-[10px] font-semibold ' + (strategy.is_builtin ? 'bg-slate-100 text-slate-600' : 'bg-sky-50 text-sky-800')}>
          {strategy.is_builtin ? '内置只读' : '自定义'}
        </span>
        <span className={'rounded-full px-2 py-0.5 text-[10px] font-semibold ' + (strategy.is_active ? 'bg-emerald-50 text-fall' : 'bg-amber-50 text-warning')}>
          {strategy.is_active ? '已启用' : '已停用'}
        </span>
        <span className="text-[10px] text-muted">v{strategy.version}</span>
      </span>
    </button>
  );
}

function StructuredEditor({
  config,
  schema,
  factors,
  readOnly,
  busy,
  onConfigChange,
}: {
  config: StrategyConfig;
  schema: FilterSchema;
  factors: StrategyDetail['available_factors'];
  readOnly: boolean;
  busy: boolean;
  onConfigChange: (update: (current: StrategyConfig) => StrategyConfig) => void;
}) {
  const subStrategies = Object.entries(config.sub_strategies);
  const filters = config.universe_filters ?? [];
  const fields = [...schema.boolean_fields, ...schema.text_fields, ...schema.numeric_fields];
  const missingStFilter = !hasExcludeFilter(filters, 'is_st');
  const missingSuspensionFilter = !hasExcludeFilter(filters, 'is_suspended');

  const updateRoute = (regime: string, value: string) => onConfigChange((current) => ({
    ...current,
    routes: { ...current.routes, [regime]: value },
  }));
  const updateSubStrategy = (key: string, update: (current: StrategyConfig['sub_strategies'][string]) => StrategyConfig['sub_strategies'][string]) => {
    onConfigChange((current) => ({
      ...current,
      sub_strategies: { ...current.sub_strategies, [key]: update(current.sub_strategies[key] ?? { top_k: 0, factors: [] }) },
    }));
  };
  const updateFilter = (index: number, filter: UniverseFilter) => onConfigChange((current) => ({
    ...current,
    universe_filters: (current.universe_filters ?? []).map((item, itemIndex) => itemIndex === index ? filter : item),
  }));

  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-line bg-white p-5" aria-labelledby="route-title">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-ink" id="route-title">五态路由映射</h3>
            <p className="mt-1 text-xs text-muted">每个确认状态映射到一个子策略。</p>
          </div>
          <span className="rounded-full bg-slate-50 px-2.5 py-1 text-[10px] font-semibold text-muted">由引擎配置驱动</span>
        </div>
        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {REGIMES.map((regime) => (
            <label className="field-label" key={regime.key}>
              {regime.label}<span className="font-mono text-[10px] text-muted">{regime.key}</span>
              <select
                aria-label={'五态路由 ' + regime.key}
                className="field-input"
                value={config.routes[regime.key] ?? ''}
                onChange={(event) => updateRoute(regime.key, event.target.value)}
                disabled={readOnly || busy || subStrategies.length === 0}
              >
                <option value="">请选择子策略</option>
                {subStrategies.map(([key]) => <option value={key} key={key}>{key}</option>)}
              </select>
            </label>
          ))}
        </div>
      </section>

      <section className="space-y-3" aria-labelledby="sub-strategy-title">
        <div>
          <h3 className="text-sm font-semibold text-ink" id="sub-strategy-title">子策略配置</h3>
          <p className="mt-1 text-xs text-muted">因子、方向与权重来自本地引擎返回的目录。</p>
        </div>
        {subStrategies.length === 0 ? (
          <div className="rounded-xl border border-dashed border-line bg-white px-4 py-8 text-center text-sm text-muted">当前配置没有子策略。</div>
        ) : subStrategies.map(([key, subStrategy]) => {
          const rows = subStrategy.factors ?? [];
          const weightTotal = rows.reduce((total, factor) => total + factor.weight, 0);
          const balanced = Math.abs(weightTotal - 1) <= 1e-6;
          return (
            <article className="rounded-2xl border border-line bg-white p-5" key={key}>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h4 className="text-sm font-semibold text-ink">{key}</h4>
                  <p className="mt-1 text-[11px] text-muted">五态路由所引用的评分分支。</p>
                </div>
                {subStrategy.top_k === 0 && <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[10px] font-semibold text-slate-700">空仓模式</span>}
              </div>
              <div className="mt-4 grid gap-4 md:grid-cols-[160px_minmax(0,1fr)]">
                <label className="field-label">目标入选数（top_k）
                  <input
                    aria-label={'top_k ' + key}
                    className="field-input"
                    type="number"
                    min="0"
                    step="1"
                    value={subStrategy.top_k}
                    onChange={(event) => {
                      const nextTopK = Math.max(0, Math.trunc(Number(event.target.value) || 0));
                      updateSubStrategy(key, (current) => ({
                        ...current,
                        top_k: nextTopK,
                        factors: nextTopK === 0 ? [] : current.factors ?? [],
                      }));
                    }}
                    disabled={readOnly || busy}
                  />
                </label>
                {subStrategy.top_k === 0 ? (
                  <div className="flex min-h-16 items-center rounded-xl bg-slate-50 px-4 text-xs text-muted">
                    当前分支锁定为空仓，因子列表已清空且不参与权重和校验。
                  </div>
                ) : (
                  <div className="min-w-0">
                    <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-ink">因子权重</span>
                      <span className={'text-xs font-semibold ' + (balanced ? 'text-fall' : 'text-warning')} role="status">
                        权重和 {weightTotal.toFixed(4)} {balanced ? '· 已满足 1.0000' : '· 目标 1.0000'}
                      </span>
                    </div>
                    {rows.length === 0 && <p className="mb-3 rounded-lg bg-slate-50 px-3 py-2 text-xs text-muted">尚未添加因子。添加后请检查权重和与方向。</p>}
                    <div className="space-y-3">
                      {rows.map((factor, index) => {
                        const factorMeta = factors.find((item) => item.id === factor.id);
                        const directionValue = factor.direction ?? factorMeta?.default_direction ?? '';
                        const directionRequired = factorMeta?.default_direction === null;
                        return (
                          <div className="rounded-xl border border-line/80 bg-slate-50/70 p-3" key={key + '-' + String(index)}>
                            <div className="grid min-w-0 gap-3 md:grid-cols-[minmax(0,1fr)_112px_130px_36px]">
                              <label className="field-label min-w-0">因子
                                <select
                                  aria-label={'因子 ' + key + ' ' + String(index + 1)}
                                  className="field-input min-w-0"
                                  value={factor.id}
                                  onChange={(event) => {
                                    const selectedFactor = factors.find((item) => item.id === event.target.value);
                                    updateSubStrategy(key, (current) => ({
                                      ...current,
                                      factors: (current.factors ?? []).map((item, itemIndex) => itemIndex === index
                                        ? { ...item, id: event.target.value, direction: selectedFactor?.default_direction ?? null }
                                        : item),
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
                              </label>
                              <label className="field-label">权重
                                <input
                                  aria-label={'权重 ' + key + ' ' + String(index + 1)}
                                  className="field-input"
                                  type="number"
                                  min="0"
                                  max="1"
                                  step="0.01"
                                  value={factor.weight}
                                  onChange={(event) => {
                                    const weight = Number(event.target.value) || 0;
                                    updateSubStrategy(key, (current) => ({
                                      ...current,
                                      factors: (current.factors ?? []).map((item, itemIndex) => itemIndex === index ? { ...item, weight } : item),
                                    }));
                                  }}
                                  disabled={readOnly || busy}
                                />
                              </label>
                              <label className="field-label">方向
                                <select
                                  aria-label={'方向 ' + key + ' ' + String(index + 1)}
                                  className="field-input"
                                  value={directionValue}
                                  required={directionRequired}
                                  onChange={(event) => {
                                    const direction = event.target.value === '' ? null : event.target.value as 'asc' | 'desc';
                                    updateSubStrategy(key, (current) => ({
                                      ...current,
                                      factors: (current.factors ?? []).map((item, itemIndex) => itemIndex === index ? { ...item, direction } : item),
                                    }));
                                  }}
                                  disabled={readOnly || busy}
                                >
                                  {!directionRequired && <option value="">使用因子默认方向</option>}
                                  {directionRequired && <option value="">请选择方向</option>}
                                  <option value="asc">升序</option>
                                  <option value="desc">降序</option>
                                </select>
                              </label>
                              <button
                                className="icon-button self-end border border-line bg-white"
                                type="button"
                                aria-label={'删除因子 ' + key + ' ' + String(index + 1)}
                                onClick={() => updateSubStrategy(key, (current) => ({
                                  ...current,
                                  factors: (current.factors ?? []).filter((_, itemIndex) => itemIndex !== index),
                                }))}
                                disabled={readOnly || busy}
                              >
                                <Trash2 size={15} aria-hidden="true" />
                              </button>
                            </div>
                            {factorMeta && (
                              <p className="mt-2 text-[10px] leading-4 text-muted">
                                {factorMeta.display_name} · {factorMeta.category} · 回看 {factorMeta.lookback_days} 日
                                {factorMeta.requires_fundamental ? ' · 需要财报数据' : ''}
                                {directionRequired && !directionValue ? ' · 请选择升序或降序' : ''}
                              </p>
                            )}
                          </div>
                        );
                      })}
                    </div>
                    <button
                      className="button-secondary mt-3 !min-h-9 !px-3"
                      type="button"
                      onClick={() => {
                        const firstFactor = factors[0];
                        if (!firstFactor) return;
                        updateSubStrategy(key, (current) => ({
                          ...current,
                          factors: [...(current.factors ?? []), { id: firstFactor.id, weight: 0, direction: firstFactor.default_direction }],
                        }));
                      }}
                      disabled={readOnly || busy || factors.length === 0}
                    >
                      <Plus size={14} aria-hidden="true" />添加因子
                    </button>
                  </div>
                )}
              </div>
            </article>
          );
        })}
      </section>

      <section className="rounded-2xl border border-line bg-white p-5" aria-labelledby="universe-title">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-ink" id="universe-title">股票池过滤</h3>
            <p className="mt-1 text-xs text-muted">可用字段、运算符、单位与板块选项由本地引擎提供。</p>
          </div>
          <button
            className="button-secondary !min-h-9 !px-3"
            type="button"
            onClick={() => {
              if (fields.length === 0) return;
              onConfigChange((current) => ({
                ...current,
                universe_filters: [...(current.universe_filters ?? []), defaultFilter(schema.boolean_fields[0] ?? fields[0] ?? '', schema)],
              }));
            }}
            disabled={readOnly || busy || fields.length === 0}
          >
            <Plus size={14} aria-hidden="true" />添加过滤条件
          </button>
        </div>
        {(missingStFilter || missingSuspensionFilter) && (
          <div className="mt-4 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs leading-5 text-amber-950" role="alert">
            <p className="font-semibold">股票池安全条件已移除，请确认筛选范围。</p>
            <ul className="mt-1 list-inside list-disc">
              {missingStFilter && <li>缺少 is_st = false，可能纳入 ST 股票。</li>}
              {missingSuspensionFilter && <li>缺少 is_suspended = false，可能纳入停牌股票。</li>}
            </ul>
          </div>
        )}
        {filters.length === 0 ? (
          <div className="mt-4 rounded-xl border border-dashed border-line bg-slate-50 px-4 py-6 text-center text-xs text-muted">尚未设置股票池过滤条件。</div>
        ) : (
          <div className="mt-4 space-y-3">
            {filters.map((filter, index) => {
              const kind = fieldKind(schema, filter.field);
              const operators = allowedOperators(schema, filter.field);
              const unit = schema.units[filter.field];
              const listOperator = filter.op === 'in' || filter.op === 'not_in';
              return (
                <div className="rounded-xl border border-line/80 bg-slate-50/60 p-3" key={filter.field + '-' + String(index)}>
                  <div className="grid min-w-0 gap-3 lg:grid-cols-[minmax(145px,1fr)_150px_minmax(150px,1fr)_36px]">
                    <label className="field-label min-w-0">字段
                      <select
                        aria-label={'筛选字段 ' + String(index + 1)}
                        className="field-input min-w-0"
                        value={filter.field}
                        onChange={(event) => updateFilter(index, defaultFilter(event.target.value, schema))}
                        disabled={readOnly || busy}
                      >
                        {fields.map((field) => <option value={field} key={field}>{field}</option>)}
                      </select>
                    </label>
                    <label className="field-label">运算符
                      <select
                        aria-label={'筛选操作 ' + String(index + 1)}
                        className="field-input"
                        value={filter.op}
                        onChange={(event) => updateFilter(index, switchFilterOperator(filter, event.target.value as FilterOperator, schema))}
                        disabled={readOnly || busy}
                      >
                        {operators.map((operator) => <option value={operator} key={operator}>{operator}</option>)}
                      </select>
                    </label>
                    <label className="field-label min-w-0">
                      值{unit ? <span className="font-normal text-muted">单位：{unit}</span> : null}
                      {kind === 'boolean' ? (
                        <select
                          aria-label={'筛选值 ' + String(index + 1)}
                          className="field-input"
                          value={String(filter.value)}
                          onChange={(event) => updateFilter(index, { ...filter, value: event.target.value === 'true' })}
                          disabled={readOnly || busy}
                        >
                          <option value="false">false</option>
                          <option value="true">true</option>
                        </select>
                      ) : kind === 'number' ? (
                        <input
                          aria-label={'筛选值 ' + String(index + 1)}
                          className="field-input"
                          type="number"
                          step="any"
                          value={typeof filter.value === 'number' ? filter.value : ''}
                          onChange={(event) => updateFilter(index, { ...filter, value: Number(event.target.value) || 0 })}
                          disabled={readOnly || busy}
                        />
                      ) : filter.field === 'board' && listOperator ? (
                        <select
                          aria-label={'筛选值 ' + String(index + 1)}
                          className="field-input min-h-24 py-2"
                          multiple
                          size={Math.min(Math.max(schema.boards.length, 2), 4)}
                          value={Array.isArray(filter.value) ? filter.value : []}
                          onChange={(event) => updateFilter(index, { ...filter, value: Array.from(event.target.selectedOptions, (option) => option.value) })}
                          disabled={readOnly || busy}
                        >
                          {schema.boards.map((board) => <option value={board} key={board}>{board}</option>)}
                        </select>
                      ) : filter.field === 'board' ? (
                        <select
                          aria-label={'筛选值 ' + String(index + 1)}
                          className="field-input"
                          value={typeof filter.value === 'string' ? filter.value : ''}
                          onChange={(event) => updateFilter(index, { ...filter, value: event.target.value })}
                          disabled={readOnly || busy}
                        >
                          <option value="">请选择板块</option>
                          {schema.boards.map((board) => <option value={board} key={board}>{board}</option>)}
                        </select>
                      ) : (
                        <input
                          aria-label={'筛选值 ' + String(index + 1)}
                          className="field-input"
                          value={listOperator ? filterValueText(filter.value) : typeof filter.value === 'string' ? filter.value : ''}
                          onChange={(event) => updateFilter(index, {
                            ...filter,
                            value: listOperator
                              ? event.target.value.split(',').map((item) => item.trim()).filter(Boolean)
                              : event.target.value,
                          })}
                          placeholder={listOperator ? '多个值用逗号分隔' : '输入文本'}
                          disabled={readOnly || busy}
                        />
                      )}
                    </label>
                    <button
                      className="icon-button self-end border border-line bg-white"
                      type="button"
                      aria-label={'删除过滤条件 ' + String(index + 1)}
                      onClick={() => onConfigChange((current) => ({
                        ...current,
                        universe_filters: (current.universe_filters ?? []).filter((_, itemIndex) => itemIndex !== index),
                      }))}
                      disabled={readOnly || busy}
                    >
                      <Trash2 size={15} aria-hidden="true" />
                    </button>
                  </div>
                  {filter.field === 'industry_l1' && (
                    <p className="mt-2 text-[10px] leading-4 text-muted">行业分类基于当前最新参考表，长周期历史回测可能存在轻微行业归属偏移。</p>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}

export function StrategyStudioPage({
  onRegisterNavigationGuard,
  onGoToBacktest,
}: {
  onRegisterNavigationGuard?: (guard: NavigationGuard | null) => void;
  onGoToBacktest?: (strategyId: string) => void;
}) {
  const { engine } = useJobStore();
  const ready = engine.status === 'READY';
  const queryClient = useQueryClient();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [configDraft, setConfigDraft] = useState<StrategyConfig | null>(null);
  const [savedConfig, setSavedConfig] = useState<StrategyConfig | null>(null);
  const [yamlDraft, setYamlDraft] = useState('');
  const [savedYaml, setSavedYaml] = useState('');
  const [viewMode, setViewMode] = useState<'structured' | 'yaml'>('structured');
  const [validationIssues, setValidationIssues] = useState<ValidationIssue[]>([]);
  const [validationInvalid, setValidationInvalid] = useState(false);
  const [operationError, setOperationError] = useState<ApiError | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [yamlOverwriteNotice, setYamlOverwriteNotice] = useState(false);
  const [busy, setBusy] = useState<'validating' | 'saving' | 'toggling' | 'creating' | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [createMode, setCreateMode] = useState<'new' | 'copy'>('new');
  const [newId, setNewId] = useState('');
  const [templateId, setTemplateId] = useState('');
  const [createError, setCreateError] = useState<ApiError | null>(null);
  const [createIssues, setCreateIssues] = useState<ValidationIssue[]>([]);
  const [createInvalid, setCreateInvalid] = useState(false);

  const strategies = useQuery({
    queryKey: ['strategies'],
    queryFn: () => requireApiData(window.tideseeker.api.listStrategies()),
    enabled: ready,
    retry: false,
  });
  const strategyItems = strategies.data?.items ?? EMPTY_STRATEGY_ITEMS;
  const selectedFromList = strategyItems.find((item) => item.id === selectedId);

  useEffect(() => {
    if (selectedId === null && strategyItems.length > 0) setSelectedId(strategyItems[0]?.id ?? null);
  }, [selectedId, strategyItems]);

  const detail = useQuery({
    queryKey: ['strategy-detail', selectedId],
    queryFn: () => requireApiData(window.tideseeker.api.getStrategyDetail(selectedId ?? '')),
    enabled: ready && Boolean(selectedId),
    retry: false,
  });
  const templateDetail = useQuery({
    queryKey: ['strategy-detail', templateId],
    queryFn: () => requireApiData(window.tideseeker.api.getStrategyDetail(templateId)),
    enabled: ready && createOpen && Boolean(templateId),
    retry: false,
  });

  const currentDetail = detail.data?.metadata.id === selectedId ? detail.data : undefined;
  const metadata = currentDetail?.metadata ?? selectedFromList;
  const isBuiltin = metadata?.is_builtin === true;
  const configDirty = Boolean(configDraft && savedConfig && JSON.stringify(configDraft) !== JSON.stringify(savedConfig));
  const yamlDirty = yamlDraft !== savedYaml;
  const hasDraft = configDirty || yamlDirty || (createOpen && newId.trim().length > 0);
  const filteredStrategies = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    return query ? strategyItems.filter((item) => item.id.toLocaleLowerCase().includes(query)) : strategyItems;
  }, [search, strategyItems]);
  const createTemplates = useMemo(() => {
    const allowed = strategyItems.filter((item) => item.is_builtin || item.id === selectedId);
    return [...new Map(allowed.map((item) => [item.id, item])).values()];
  }, [selectedId, strategyItems]);

  const navigationGuard = useCallback((target: Page) => {
    if (target === 'strategies' && !hasDraft) return true;
    if (!hasDraft) return true;
    return window.confirm('策略配置有未保存的草稿。离开后将丢失这些修改，仍要继续吗？');
  }, [hasDraft]);

  useEffect(() => {
    onRegisterNavigationGuard?.(navigationGuard);
    return () => onRegisterNavigationGuard?.(null);
  }, [navigationGuard, onRegisterNavigationGuard]);

  useEffect(() => {
    if (!hasDraft) return undefined;
    const warnBeforeClose = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', warnBeforeClose);
    return () => window.removeEventListener('beforeunload', warnBeforeClose);
  }, [hasDraft]);

  useEffect(() => {
    if (!currentDetail) return;
    const nextConfig = cloneConfig(currentDetail.parsed_config);
    setConfigDraft(nextConfig);
    setSavedConfig(cloneConfig(currentDetail.parsed_config));
    setYamlDraft(currentDetail.yaml_content);
    setSavedYaml(currentDetail.yaml_content);
    setViewMode('structured');
    setValidationIssues([]);
    setValidationInvalid(false);
    setOperationError(null);
    setStatusMessage(null);
    setYamlOverwriteNotice(false);
  }, [currentDetail]);

  const sourceDetail = templateDetail.data?.metadata.id === templateId ? templateDetail.data : undefined;
  const getReasonAwareError = (error: unknown) => displayApiError(error);

  const requestValidation = async (source: 'structured' | 'yaml'): Promise<ValidatedStrategy | null> => {
    if (!ready || !configDraft) return null;
    setValidationIssues([]);
    setValidationInvalid(false);
    setOperationError(null);
    setStatusMessage(null);
    const result = await requireApiData(window.tideseeker.api.validateStrategy(
      source === 'structured' ? { parsed_config: configDraft } : { yaml_content: yamlDraft },
    ));
    const parsedConfig = result.parsed_config;
    const normalizedYaml = result.normalized_yaml;
    if (!result.valid || parsedConfig === null || normalizedYaml === null) {
      setValidationIssues(result.errors);
      setValidationInvalid(true);
      return null;
    }
    const validated: ValidatedStrategy = { ...result, parsed_config: parsedConfig, normalized_yaml: normalizedYaml };
    const wasConfigDirty = Boolean(savedConfig && JSON.stringify(configDraft) !== JSON.stringify(savedConfig));
    if (source === 'structured' && wasConfigDirty && normalizedYaml !== savedYaml) {
      setYamlOverwriteNotice(true);
    }
    setConfigDraft(cloneConfig(parsedConfig));
    setYamlDraft(normalizedYaml);
    setValidationIssues([]);
    setValidationInvalid(false);
    return validated;
  };

  const validateCurrent = async () => {
    setBusy('validating');
    try {
      const result = await requestValidation(viewMode);
      if (result) setStatusMessage('策略配置通过引擎校验。');
    } catch (error) {
      setOperationError(getReasonAwareError(error));
    } finally {
      setBusy(null);
    }
  };

  const switchView = async () => {
    setBusy('validating');
    try {
      const result = await requestValidation(viewMode);
      if (result) {
        setViewMode(viewMode === 'structured' ? 'yaml' : 'structured');
        setStatusMessage(null);
      }
    } catch (error) {
      setOperationError(getReasonAwareError(error));
    } finally {
      setBusy(null);
    }
  };

  const updateConfig = (update: (current: StrategyConfig) => StrategyConfig) => {
    setConfigDraft((current) => current ? update(current) : current);
    setValidationIssues([]);
    setValidationInvalid(false);
    setOperationError(null);
    setStatusMessage(null);
  };

  const saveStrategy = async () => {
    if (!ready || !selectedId || isBuiltin || !configDraft || !hasDraft) return;
    setBusy('saving');
    try {
      const result = await requestValidation(viewMode);
      if (!result) return;
      await requireApiData(window.tideseeker.api.updateStrategy(selectedId, { yaml_content: result.normalized_yaml }));
      setConfigDraft(cloneConfig(result.parsed_config));
      setSavedConfig(cloneConfig(result.parsed_config));
      setYamlDraft(result.normalized_yaml);
      setSavedYaml(result.normalized_yaml);
      setValidationIssues([]);
      setValidationInvalid(false);
      setYamlOverwriteNotice(false);
      setStatusMessage('策略变更已保存。');
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['strategies'] }),
        queryClient.invalidateQueries({ queryKey: ['strategy-detail', selectedId] }),
      ]);
    } catch (error) {
      setOperationError(getReasonAwareError(error));
    } finally {
      setBusy(null);
    }
  };

  const toggleStrategy = async () => {
    if (!ready || !selectedId || isBuiltin || !metadata || hasDraft) return;
    setBusy('toggling');
    setOperationError(null);
    setStatusMessage(null);
    try {
      await requireApiData(window.tideseeker.api.updateStrategy(selectedId, { is_active: !metadata.is_active }));
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['strategies'] }),
        queryClient.invalidateQueries({ queryKey: ['strategy-detail', selectedId] }),
      ]);
      setStatusMessage(metadata.is_active ? '策略已停用。' : '策略已启用。');
    } catch (error) {
      setOperationError(getReasonAwareError(error));
    } finally {
      setBusy(null);
    }
  };

  const openCreateDialog = (copy: boolean) => {
    const nextTemplateId = selectedId && strategyItems.some((item) => item.id === selectedId)
      ? selectedId
      : strategyItems.find((item) => item.is_builtin)?.id ?? '';
    setCreateMode(copy ? 'copy' : 'new');
    setNewId('');
    setTemplateId(nextTemplateId);
    setCreateError(null);
    setCreateIssues([]);
    setCreateInvalid(false);
    setCreateOpen(true);
    setOperationError(null);
  };

  const createStrategy = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const id = newId.trim();
    if (!ready || busy) return;
    if (!/^[a-z][a-z0-9_]{2,47}$/.test(id)) {
      setCreateError({ code: 'INVALID_ARGUMENT', message: '策略 ID 须符合 ^[a-z][a-z0-9_]{2,47}$（3–48 位小写字母、数字或下划线）。', details: null });
      return;
    }
    if (id === 'validate') {
      setCreateError({ code: 'INVALID_ARGUMENT', message: 'validate 是保留字，不能用作策略 ID。', details: null });
      return;
    }
    if (strategyItems.some((item) => item.id === id)) {
      setCreateError({ code: 'CONFLICT', message: REASON_MESSAGES.STRATEGY_ALREADY_EXISTS ?? '策略 ID 已存在，请换一个 ID。', details: { reason: 'STRATEGY_ALREADY_EXISTS' } });
      return;
    }
    if (!templateId || !sourceDetail) {
      setCreateError({ code: 'INVALID_ARGUMENT', message: '请选择可用的内置策略或当前策略作为模板。', details: null });
      return;
    }
    setBusy('creating');
    setCreateError(null);
    setCreateIssues([]);
    setCreateInvalid(false);
    try {
      const config = cloneConfig(sourceDetail.parsed_config);
      config.id = id;
      const validation = await requireApiData(window.tideseeker.api.validateStrategy({ parsed_config: config }));
      if (!validation.valid || !validation.parsed_config || !validation.normalized_yaml) {
        setCreateIssues(validation.errors);
        setCreateInvalid(true);
        return;
      }
      await requireApiData(window.tideseeker.api.createStrategy({
        id,
        yaml_content: validation.normalized_yaml,
        is_active: true,
      }));
      await queryClient.invalidateQueries({ queryKey: ['strategies'] });
      await queryClient.invalidateQueries({ queryKey: ['strategy-detail', id] });
      setSelectedId(id);
      setCreateOpen(false);
      setStatusMessage('自定义策略已创建。');
    } catch (error) {
      setCreateError(getReasonAwareError(error));
    } finally {
      setBusy(null);
    }
  };

  const selectStrategy = (id: string) => {
    if (id === selectedId) return;
    if (hasDraft && !navigationGuard('strategies')) return;
    setSelectedId(id);
    setValidationIssues([]);
    setValidationInvalid(false);
    setOperationError(null);
    setStatusMessage(null);
  };

  const goToBacktest = () => {
    if (!metadata?.is_active || !selectedId) return;
    onGoToBacktest?.(selectedId);
  };

  const listError = strategies.error ? displayApiError(strategies.error) : null;
  const detailError = detail.error ? displayApiError(detail.error) : null;
  const templateError = templateDetail.error ? displayApiError(templateDetail.error) : null;
  const listBusy = strategies.isLoading || strategies.isFetching;

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="mb-2 flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.16em] text-tide">
            <FilePlus2 size={14} aria-hidden="true" />本地模型配置
          </div>
          <h1 className="page-title">策略工坊</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-muted">通过声明式配置定义五态路由、选股因子与股票池规则。所有内容由本地引擎校验，不执行脚本。</p>
        </div>
        <span className={'rounded-full px-3 py-1.5 text-[11px] font-semibold ' + (ready ? 'bg-emerald-50 text-fall' : 'bg-amber-50 text-warning')} role="status">
          {ready ? '本地引擎就绪' : '等待本地引擎'}
        </span>
      </header>

      {statusMessage && <p className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-950" role="status"><Check size={14} className="mr-2 inline" aria-hidden="true" />{statusMessage}</p>}

      {!ready && (
        <section className="rounded-2xl border border-line bg-white px-6 py-5 text-center" role="status">
          <h2 className="text-sm font-semibold text-ink">策略配置暂不可用</h2>
          <p className="mt-2 text-xs text-muted">本地引擎就绪后，策略查询、校验和保存操作会自动开放。</p>
        </section>
      )}
      <>
          {listError && <ErrorBanner error={listError} />}
          <div className="grid min-w-0 items-start gap-5 xl:grid-cols-[300px_minmax(0,1fr)]">
            <aside className="min-w-0 rounded-2xl border border-line bg-white p-4" aria-labelledby="strategy-list-title">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <h2 className="text-sm font-semibold text-ink" id="strategy-list-title">策略列表</h2>
                  <p className="mt-1 text-[11px] text-muted">{strategyItems.length} 条本地策略</p>
                </div>
                <button className="button-primary !min-h-9 !px-3" type="button" onClick={() => openCreateDialog(false)} disabled={!ready || Boolean(busy)}>
                  <Plus size={14} aria-hidden="true" />新建策略
                </button>
              </div>
              <label className="relative mt-4 block">
                <span className="sr-only">搜索策略</span>
                <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden="true" />
                <input className="field-input !min-h-10 pl-9" aria-label="搜索策略" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="按策略 ID 搜索" disabled={!ready} />
              </label>
              {listBusy ? (
                <p className="px-3 py-8 text-center text-xs text-muted" role="status">正在读取策略列表…</p>
              ) : strategyItems.length === 0 ? (
                <div className="mt-4 rounded-xl border border-dashed border-line bg-slate-50 px-4 py-8 text-center">
                  <ShieldCheck size={22} className="mx-auto text-tide" aria-hidden="true" />
                  <p className="mt-3 text-sm font-semibold text-ink">还没有本地策略</p>
                  <p className="mt-1 text-xs leading-5 text-muted">创建策略时可从内置模板开始。</p>
                  {strategies.error && <button className="button-secondary mt-3 !min-h-9" type="button" onClick={() => void strategies.refetch()}>重新读取</button>}
                </div>
              ) : filteredStrategies.length === 0 ? (
                <p className="px-3 py-8 text-center text-xs text-muted">没有匹配的策略。</p>
              ) : (
                <div className="mt-3 max-h-[calc(100vh-340px)] space-y-1 overflow-y-auto pr-1">
                  {filteredStrategies.map((strategy) => (
                    <StrategyListItem key={strategy.id} strategy={strategy} selected={strategy.id === selectedId} onSelect={() => selectStrategy(strategy.id)} />
                  ))}
                </div>
              )}
            </aside>

            <section className="min-w-0 space-y-4" aria-labelledby="strategy-workspace-title">
              {!selectedId ? (
                <div className="rounded-2xl border border-dashed border-line bg-white px-6 py-16 text-center">
                  <h2 className="text-sm font-semibold text-ink">选择一条策略开始编辑</h2>
                  <p className="mt-2 text-xs text-muted">也可以从左侧创建自定义策略。</p>
                </div>
              ) : detail.isLoading ? (
                <div className="rounded-2xl border border-line bg-white px-6 py-12 text-center text-sm text-muted" role="status">正在读取策略详情…</div>
              ) : detailError ? (
                <div className="space-y-3"><ErrorBanner error={detailError} /><button className="button-secondary" type="button" onClick={() => void detail.refetch()}>重新读取详情</button></div>
              ) : currentDetail && metadata ? (
                <>
                  <section className="rounded-2xl border border-line bg-white p-4" aria-labelledby="strategy-workspace-title">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <h2 className="break-all text-lg font-semibold tracking-tight text-ink" id="strategy-workspace-title">{metadata.id}</h2>
                          <span className="rounded-full bg-slate-100 px-2 py-1 text-[10px] font-semibold text-slate-600">v{metadata.version}</span>
                          <span className={'rounded-full px-2 py-1 text-[10px] font-semibold ' + (isBuiltin ? 'bg-slate-100 text-slate-600' : 'bg-sky-50 text-sky-800')}>{isBuiltin ? '内置只读' : '自定义'}</span>
                          <span className={'rounded-full px-2 py-1 text-[10px] font-semibold ' + (metadata.is_active ? 'bg-emerald-50 text-fall' : 'bg-amber-50 text-warning')}>{metadata.is_active ? '已启用' : '已停用'}</span>
                        </div>
                        <p className="mt-1 text-[11px] text-muted">内容指纹 {metadata.content_hash.slice(0, 12)}{metadata.updated_at ? ' · 更新于 ' + metadata.updated_at : ''}</p>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <button className="button-secondary !min-h-9 !px-3" type="button" onClick={() => void validateCurrent()} disabled={!ready || Boolean(busy)}>
                          <RefreshCw size={14} aria-hidden="true" />校验配置
                        </button>
                        <button className="button-secondary !min-h-9 !px-3" type="button" onClick={() => openCreateDialog(true)} disabled={!ready || Boolean(busy)}>
                          <Copy size={14} aria-hidden="true" />复制为自定义策略
                        </button>
                        <button className="button-primary !min-h-9 !px-3" type="button" onClick={() => void saveStrategy()} disabled={!ready || isBuiltin || !hasDraft || Boolean(busy)}>
                          <Save size={14} aria-hidden="true" />保存变更
                        </button>
                        <button className="button-secondary !min-h-9 !px-3" type="button" onClick={() => void toggleStrategy()} disabled={!ready || isBuiltin || hasDraft || Boolean(busy)}>
                          {metadata.is_active ? '停用策略' : '启用策略'}
                        </button>
                        <button className="button-secondary !min-h-9 !px-3" type="button" onClick={goToBacktest} disabled={!ready || !metadata.is_active || Boolean(busy)}>
                          <Play size={14} aria-hidden="true" />去回测实验室验证
                        </button>
                      </div>
                    </div>
                    {isBuiltin && (
                      <p className="mt-3 flex items-start gap-2 rounded-xl bg-slate-50 px-3 py-2.5 text-xs leading-5 text-slate-700" role="note">
                        <ShieldAlert size={15} className="mt-0.5 shrink-0 text-tide" aria-hidden="true" />
                        <span>内置策略受保护，请先复制为自定义策略后再编辑。</span>
                      </p>
                    )}
                    {!isBuiltin && !metadata.is_active && (
                      <p className="mt-3 rounded-xl bg-amber-50 px-3 py-2.5 text-xs text-amber-950" role="note">该策略已停用，不能发起新的回测；启用后可继续验证。</p>
                    )}
                    {hasDraft && (
                      <p className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-950" role="status">有未保存草稿。离开本页或关闭窗口时会先提醒。</p>
                    )}
                    {hasDraft && !isBuiltin && <p className="mt-2 text-[10px] text-muted">若继续前往回测并确认离开，回测将读取已保存配置。</p>}
                  </section>

                  <ValidationIssues issues={validationIssues} invalid={validationInvalid} />
                  {yamlOverwriteNotice && (
                    <p className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-950" role="note">
                      结构化视图保存会使用引擎规范化 YAML，原手写注释可能被覆盖。
                    </p>
                  )}
                  {operationError && <ValidationErrorBanner error={operationError} />}
                  <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-line bg-white px-4 py-3">
                    <div>
                      <h3 className="text-xs font-semibold text-ink">配置编辑器</h3>
                      <p className="mt-1 text-[10px] text-muted">结构化视图和 YAML 源码都通过本地引擎进行校验。</p>
                    </div>
                    <button className="button-secondary !min-h-9 !px-3" type="button" onClick={() => void switchView()} disabled={!ready || Boolean(busy)}>
                      {viewMode === 'structured' ? '切换到 YAML 源码' : '校验并返回结构化视图'}
                    </button>
                  </div>
                  {viewMode === 'structured' && configDraft ? (
                    <StructuredEditor
                      config={configDraft}
                      schema={currentDetail.universe_filter_schema}
                      factors={currentDetail.available_factors}
                      readOnly={isBuiltin}
                      busy={Boolean(busy)}
                      onConfigChange={updateConfig}
                    />
                  ) : viewMode === 'yaml' ? (
                    <section className="rounded-2xl border border-line bg-white p-4" aria-labelledby="yaml-title">
                      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
                        <div>
                          <h3 className="text-sm font-semibold text-ink" id="yaml-title">YAML 源码</h3>
                          <p className="mt-1 text-[11px] text-muted">粘贴或编辑声明式配置；保存与校验会交由本地引擎处理。</p>
                        </div>
                        <span className="rounded-full bg-slate-50 px-2.5 py-1 text-[10px] font-medium text-muted">只允许策略配置，不执行代码</span>
                      </div>
                      <label className="sr-only" htmlFor="strategy-yaml-editor">策略 YAML 源码</label>
                      <textarea
                        id="strategy-yaml-editor"
                        aria-label="策略 YAML 源码"
                        className="field-input min-h-[440px] resize-y !rounded-xl !px-4 !py-3 font-mono text-xs leading-6"
                        spellCheck={false}
                        value={yamlDraft}
                        onChange={(event) => {
                          setYamlDraft(event.target.value);
                          setValidationIssues([]);
                          setValidationInvalid(false);
                          setOperationError(null);
                          setStatusMessage(null);
                        }}
                        readOnly={isBuiltin}
                        disabled={!ready || Boolean(busy)}
                      />
                    </section>
                  ) : (
                    <div className="rounded-2xl border border-line bg-white px-6 py-12 text-center text-sm text-muted" role="status">等待策略配置…</div>
                  )}
                </>
              ) : (
                <div className="rounded-2xl border border-dashed border-line bg-white px-6 py-16 text-center">
                  <h2 className="text-sm font-semibold text-ink">选择一条策略开始编辑</h2>
                  <p className="mt-2 text-xs text-muted">策略详情会由本地引擎按需读取。</p>
                </div>
              )}
            </section>
          </div>
      </>

      {createOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-slate-950/35 p-4" role="presentation">
          <section className="my-auto w-full max-w-xl rounded-2xl border border-white/70 bg-white p-6 shadow-2xl" role="dialog" aria-modal="true" aria-labelledby="create-strategy-title">
            <div className="flex items-start justify-between gap-4">
              <div>
                <p className="text-[10px] font-bold uppercase tracking-[0.15em] text-tide">{createMode === 'copy' ? '安全派生' : '本地配置'}</p>
                <h2 className="mt-1 text-lg font-semibold text-ink" id="create-strategy-title">{createMode === 'copy' ? '复制为自定义策略' : '新建策略'}</h2>
                <p className="mt-1 text-xs leading-5 text-muted">新策略先经过本地引擎校验，再以独立 ID 保存。</p>
              </div>
              <button className="icon-button border border-line" type="button" aria-label="关闭新建策略" onClick={() => setCreateOpen(false)} disabled={busy === 'creating'}><X size={16} aria-hidden="true" /></button>
            </div>
            <form className="mt-5 space-y-4" onSubmit={(event) => void createStrategy(event)}>
              <label className="field-label">策略 ID
                <input
                  className="field-input font-mono"
                  aria-label="新策略 ID"
                  value={newId}
                  onChange={(event) => { setNewId(event.target.value); setCreateError(null); }}
                  placeholder="例如 alpha_quality_v1"
                  autoComplete="off"
                  maxLength={48}
                  required
                  disabled={!ready || busy === 'creating'}
                />
              </label>
              <p className="-mt-2 text-[10px] leading-4 text-muted">3–48 位，以小写字母开头；仅支持小写字母、数字和下划线。validate 为保留字。</p>
              <label className="field-label">初始化模板
                <select
                  className="field-input"
                  aria-label="初始化模板"
                  value={templateId}
                  onChange={(event) => { setTemplateId(event.target.value); setCreateError(null); }}
                  disabled={!ready || busy === 'creating' || createTemplates.length === 0}
                >
                  <option value="">选择策略模板</option>
                  {createTemplates.map((item) => <option value={item.id} key={item.id}>{item.id} · {item.is_builtin ? '内置模板' : '当前策略'}</option>)}
                </select>
              </label>
              {templateDetail.isLoading && <p className="text-xs text-muted" role="status">正在读取模板详情…</p>}
              {templateError && <ErrorBanner error={templateError} />}
              {createError && <ErrorBanner error={createError} />}
              <ValidationIssues issues={createIssues} invalid={createInvalid} />
              <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-4">
                <button className="button-secondary" type="button" onClick={() => setCreateOpen(false)} disabled={busy === 'creating'}>取消</button>
                <button className="button-primary" type="submit" disabled={!ready || busy === 'creating' || !templateId || !newId.trim() || templateDetail.isLoading || Boolean(templateError)}>
                  {busy === 'creating' ? '正在校验并创建…' : '校验并创建'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
    </div>
  );
}
