import type { components } from '../../../shared/api-types';
import type { ApiError } from '../../../shared/ipc-contract';
import { ApiRequestError } from '../../lib/api-client';

export type StrategyConfig = components['schemas']['StrategyConfig'];
export type StrategyMetadata = components['schemas']['StrategyMetadata'];
export type StrategyDetail = components['schemas']['StrategyDetailResponse'];
export type StrategyValidation = components['schemas']['StrategyValidationResponse'];
export type ValidatedStrategy = StrategyValidation & {
  parsed_config: StrategyConfig;
  normalized_yaml: string;
};
export type ValidationIssue = components['schemas']['StrategyValidationError'];
export type UniverseFilter = components['schemas']['UniverseFilter'];
export type FilterSchema = components['schemas']['UniverseFilterSchema'];
export type FilterOperator = UniverseFilter['op'];
export type WorkspaceTab = 'regimes' | 'risk' | 'filters' | 'yaml';

export const EMPTY_STRATEGY_ITEMS: StrategyMetadata[] = [];

export const REGIMES = [
  { key: 'BULL_LARGE', label: '大盘趋势' },
  { key: 'BULL_SMALL', label: '小盘趋势' },
  { key: 'OSC_LARGE', label: '大盘震荡' },
  { key: 'OSC_SMALL', label: '小盘震荡' },
  { key: 'BEAR_RISK_OFF', label: '风险防御' },
] as const;

export type RegimeKey = (typeof REGIMES)[number]['key'];

export const REASON_MESSAGES: Record<string, string> = {
  STRATEGY_ALREADY_EXISTS: '策略 ID 已存在，请换一个 ID。',
  BUILTIN_STRATEGY_IMMUTABLE: '内置策略受保护，请先复制为自定义策略后再编辑。',
  STRATEGY_INACTIVE: '该策略已停用，请先启用后再发起回测。',
};

export function cloneConfig(config: StrategyConfig): StrategyConfig {
  return {
    ...config,
    universe_filters: (config.universe_filters ?? []).map((item) => ({
      ...item,
      value: Array.isArray(item.value) ? [...item.value] : item.value,
    })),
    sub_strategies: Object.fromEntries(
      Object.entries(config.sub_strategies).map(([key, value]) => [
        key,
        {
          ...value,
          ...(value.universe_filters
            ? {
                universe_filters: value.universe_filters.map((item) => ({
                  ...item,
                  value: Array.isArray(item.value) ? [...item.value] : item.value,
                })),
              }
            : {}),
          factors: (value.factors ?? []).map((factor) => ({ ...factor })),
        },
      ]),
    ),
    routes: { ...config.routes },
    ...(config.macro_routes ? { macro_routes: { ...config.macro_routes } } : {}),
    ...(config.sentiment_routes ? { sentiment_routes: { ...config.sentiment_routes } } : {}),
    ...(config.exposure_overlay ? { exposure_overlay: { ...config.exposure_overlay } } : {}),
    ...(config.etf_allocation
      ? {
          etf_allocation: {
            ...config.etf_allocation,
            symbols: [...config.etf_allocation.symbols],
          },
        }
      : {}),
  };
}

export function apiErrorReason(details: unknown): string | null {
  if (typeof details !== 'object' || details === null || !('reason' in details)) return null;
  return typeof details.reason === 'string' ? details.reason : null;
}

export function displayApiError(error: unknown): ApiError {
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

export function validationPath(issue: ValidationIssue): string {
  return issue.loc.map((part) => String(part)).join(' › ') || '配置';
}

export function fieldKind(schema: FilterSchema, field: string): 'boolean' | 'text' | 'number' | null {
  if (schema.boolean_fields.includes(field)) return 'boolean';
  if (schema.text_fields.includes(field)) return 'text';
  if (schema.numeric_fields.includes(field)) return 'number';
  return null;
}

export function allowedOperators(schema: FilterSchema, field: string): FilterOperator[] {
  const kind = fieldKind(schema, field);
  const fieldOperators = kind === 'boolean'
    ? ['eq', 'ne']
    : kind === 'number'
      ? ['eq', 'ne', 'gt', 'gte', 'lt', 'lte']
      : ['eq', 'ne', 'in', 'not_in'];
  return schema.operators.filter((operator): operator is FilterOperator => fieldOperators.includes(operator));
}

export function defaultFilter(field: string, schema: FilterSchema): UniverseFilter {
  const kind = fieldKind(schema, field);
  const operator = allowedOperators(schema, field)[0] ?? 'eq';
  if (kind === 'boolean') return { field, op: operator, value: false };
  if (kind === 'number') return { field, op: operator, value: 0 };
  if (operator === 'in' || operator === 'not_in') {
    return { field, op: operator, value: [field === 'board' ? schema.boards[0] ?? 'MAIN' : ''] };
  }
  return { field, op: operator, value: field === 'board' ? schema.boards[0] ?? '' : '' };
}

export function switchFilterOperator(filter: UniverseFilter, operator: FilterOperator, schema: FilterSchema): UniverseFilter {
  const kind = fieldKind(schema, filter.field);
  let value = filter.value;
  if (kind === 'boolean') {
    value = typeof value === 'boolean' ? value : false;
  } else if (kind === 'number') {
    value = typeof value === 'number' ? value : 0;
  } else if (operator === 'in' || operator === 'not_in') {
    value = Array.isArray(value)
      ? value
      : [typeof value === 'string' && value ? value : filter.field === 'board' ? schema.boards[0] ?? 'MAIN' : ''];
  } else if (Array.isArray(value)) {
    value = value[0] ?? '';
  } else if (typeof value !== 'string') {
    value = '';
  }
  return { ...filter, op: operator, value };
}

export function hasExcludeFilter(filters: UniverseFilter[], field: string): boolean {
  return filters.some((item) => item.field === field && item.op === 'eq' && item.value === false);
}

export function filterValueText(value: UniverseFilter['value']): string {
  return Array.isArray(value) ? value.join(', ') : String(value);
}

export function formatFilterChip(filter: UniverseFilter): string {
  const valueText = Array.isArray(filter.value) ? `[${filter.value.join(', ')}]` : String(filter.value);
  return `${filter.field} ${filter.op} ${valueText}`;
}

export function subStrategyWeightSummary(
  subStrategy: StrategyConfig['sub_strategies'][string] | undefined,
): { weightTotal: number; balanced: boolean; factorCount: number; isCashOnly: boolean } {
  if (!subStrategy) {
    return { weightTotal: 0, balanced: false, factorCount: 0, isCashOnly: false };
  }
  const rows = subStrategy.factors ?? [];
  const isCashOnly = subStrategy.top_k === 0;
  const weightTotal = rows.reduce((total, factor) => total + factor.weight, 0);
  const balanced = isCashOnly || Math.abs(weightTotal - 1) <= 1e-6;
  return { weightTotal, balanced, factorCount: rows.length, isCashOnly };
}

export function normalizeFactorWeights(
  factors: NonNullable<StrategyConfig['sub_strategies'][string]['factors']>,
): NonNullable<StrategyConfig['sub_strategies'][string]['factors']> {
  if (factors.length === 0) return factors;
  const total = factors.reduce((sum, item) => sum + Math.max(0, item.weight), 0);
  if (total <= 0) return factors;
  const scaled = factors.map((item) => Math.round((Math.max(0, item.weight) / total) * 10000) / 10000);
  const roundedSum = scaled.reduce((sum, weight) => sum + weight, 0);
  const diff = Math.round((1 - roundedSum) * 10000) / 10000;
  const lastIndex = scaled.length - 1;
  if (lastIndex >= 0 && scaled[lastIndex] !== undefined) {
    scaled[lastIndex] = Math.round((scaled[lastIndex] + diff) * 10000) / 10000;
  }
  return factors.map((item, idx) => ({ ...item, weight: scaled[idx] ?? item.weight }));
}
