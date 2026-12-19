import { useEffect, useState } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import {
  allowedOperators,
  defaultFilter,
  fieldKind,
  filterValueText,
  hasExcludeFilter,
  switchFilterOperator,
  type FilterOperator,
  type FilterSchema,
  type StrategyConfig,
  type UniverseFilter,
} from './helpers';

function ListFilterInput({
  ariaLabel,
  value,
  disabled,
  onChange,
}: {
  ariaLabel: string;
  value: UniverseFilter['value'];
  disabled: boolean;
  onChange: (next: string[]) => void;
}) {
  const [draftText, setDraftText] = useState(() => filterValueText(value));
  const [lastEmitted, setLastEmitted] = useState(() => filterValueText(value));

  useEffect(() => {
    const serialized = filterValueText(value);
    if (serialized !== lastEmitted) {
      setDraftText(serialized);
      setLastEmitted(serialized);
    }
  }, [lastEmitted, value]);

  return (
    <input
      aria-label={ariaLabel}
      className="field-input !min-h-8 text-xs"
      value={draftText}
      onChange={(event) => {
        const raw = event.target.value;
        const parsed = raw.split(',').map((item) => item.trim()).filter(Boolean);
        setDraftText(raw);
        setLastEmitted(parsed.join(', '));
        onChange(parsed);
      }}
      placeholder="多个值用逗号分隔"
      disabled={disabled}
    />
  );
}

export function UniverseFilterTable({
  config,
  schema,
  readOnly,
  busy,
  onConfigChange,
}: {
  config: StrategyConfig;
  schema: FilterSchema;
  readOnly: boolean;
  busy: boolean;
  onConfigChange: (update: (current: StrategyConfig) => StrategyConfig) => void;
}) {
  const filters = config.universe_filters ?? [];
  const fields = [...schema.boolean_fields, ...schema.text_fields, ...schema.numeric_fields];
  const missingStFilter = !hasExcludeFilter(filters, 'is_st');
  const missingSuspensionFilter = !hasExcludeFilter(filters, 'is_suspended');

  const updateFilter = (index: number, filter: UniverseFilter) => onConfigChange((current) => ({
    ...current,
    universe_filters: (current.universe_filters ?? []).map((item, itemIndex) => (itemIndex === index ? filter : item)),
  }));

  return (
    <section className="panel-surface overflow-hidden" aria-labelledby="universe-title">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface/40 px-4 py-3">
        <div>
          <h3 className="text-base font-semibold text-ink" id="universe-title">
            股票池过滤
          </h3>
          <p className="mt-0.5 text-xs text-muted">可用字段、运算符、单位与板块选项由本地引擎提供。</p>
        </div>
        <button
          className="button-secondary button-sm"
          type="button"
          onClick={() => {
            if (fields.length === 0) return;
            onConfigChange((current) => ({
              ...current,
              universe_filters: [
                ...(current.universe_filters ?? []),
                defaultFilter(schema.boolean_fields[0] ?? fields[0] ?? '', schema),
              ],
            }));
          }}
          disabled={readOnly || busy || fields.length === 0}
        >
          <Plus size={14} aria-hidden="true" />
          添加过滤条件
        </button>
      </div>

      {(missingStFilter || missingSuspensionFilter) && (
        <div
          className="border-b border-warning/30 bg-warning-soft px-4 py-2.5 text-xs leading-5 text-ink"
          role="alert"
        >
          <p className="font-semibold">股票池安全条件已移除，请确认筛选范围。</p>
          <ul className="mt-1 list-inside list-disc">
            {missingStFilter && <li>缺少 is_st = false，可能纳入 ST 股票。</li>}
            {missingSuspensionFilter && <li>缺少 is_suspended = false，可能纳入停牌股票。</li>}
          </ul>
        </div>
      )}

      {filters.length === 0 ? (
        <div className="px-4 py-8 text-center text-xs text-muted">尚未设置股票池过滤条件。</div>
      ) : (
        <div>
          <div className="hidden grid-cols-[minmax(150px,1fr)_130px_minmax(180px,1.4fr)_34px] items-center gap-2.5 border-b border-line bg-surface/60 px-4 py-2 text-xs font-semibold text-muted lg:grid">
            <span>字段</span>
            <span>运算符</span>
            <span>值</span>
            <span className="sr-only">操作</span>
          </div>
          <div className="divide-y divide-line">
            {filters.map((filter, index) => {
              const kind = fieldKind(schema, filter.field);
              const operators = allowedOperators(schema, filter.field);
              const unit = schema.units[filter.field];
              const listOperator = filter.op === 'in' || filter.op === 'not_in';
              return (
                <div
                  key={filter.field + '-' + filter.op + '-' + String(index)}
                  className="px-4 py-2.5"
                >
                  <div className="grid min-w-0 grid-cols-1 items-center gap-2.5 lg:grid-cols-[minmax(150px,1fr)_130px_minmax(180px,1.4fr)_34px]">
                    <select
                      aria-label={'筛选字段 ' + String(index + 1)}
                      className="field-input !min-h-8 min-w-0 font-mono text-xs"
                      value={filter.field}
                      onChange={(event) => updateFilter(index, defaultFilter(event.target.value, schema))}
                      disabled={readOnly || busy}
                    >
                      {fields.map((field) => (
                        <option value={field} key={field}>
                          {field}
                        </option>
                      ))}
                    </select>

                    <select
                      aria-label={'筛选操作 ' + String(index + 1)}
                      className="field-input !min-h-8 font-mono text-xs"
                      value={filter.op}
                      onChange={(event) =>
                        updateFilter(index, switchFilterOperator(filter, event.target.value as FilterOperator, schema))
                      }
                      disabled={readOnly || busy}
                    >
                      {operators.map((operator) => (
                        <option value={operator} key={operator}>
                          {operator}
                        </option>
                      ))}
                    </select>

                    <div className="flex min-w-0 items-center gap-2">
                      {kind === 'boolean' ? (
                        <select
                          aria-label={'筛选值 ' + String(index + 1)}
                          className="field-input !min-h-8 font-mono text-xs"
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
                          className="field-input !min-h-8 font-mono text-xs"
                          type="number"
                          step="any"
                          value={typeof filter.value === 'number' ? filter.value : ''}
                          onChange={(event) => updateFilter(index, { ...filter, value: Number(event.target.value) || 0 })}
                          disabled={readOnly || busy}
                        />
                      ) : filter.field === 'board' && listOperator ? (
                        <select
                          aria-label={'筛选值 ' + String(index + 1)}
                          className="field-input min-h-20 py-1.5 font-mono text-xs"
                          multiple
                          size={Math.min(Math.max(schema.boards.length, 2), 4)}
                          value={Array.isArray(filter.value) ? filter.value : []}
                          onChange={(event) =>
                            updateFilter(index, {
                              ...filter,
                              value: Array.from(event.target.selectedOptions, (option) => option.value),
                            })
                          }
                          disabled={readOnly || busy}
                        >
                          {schema.boards.map((board) => (
                            <option value={board} key={board}>
                              {board}
                            </option>
                          ))}
                        </select>
                      ) : filter.field === 'board' ? (
                        <select
                          aria-label={'筛选值 ' + String(index + 1)}
                          className="field-input !min-h-8 font-mono text-xs"
                          value={typeof filter.value === 'string' ? filter.value : ''}
                          onChange={(event) => updateFilter(index, { ...filter, value: event.target.value })}
                          disabled={readOnly || busy}
                        >
                          <option value="">请选择板块</option>
                          {schema.boards.map((board) => (
                            <option value={board} key={board}>
                              {board}
                            </option>
                          ))}
                        </select>
                      ) : listOperator ? (
                        <ListFilterInput
                          ariaLabel={'筛选值 ' + String(index + 1)}
                          value={filter.value}
                          disabled={readOnly || busy}
                          onChange={(nextValues) => updateFilter(index, { ...filter, value: nextValues })}
                        />
                      ) : (
                        <input
                          aria-label={'筛选值 ' + String(index + 1)}
                          className="field-input !min-h-8 text-xs"
                          value={typeof filter.value === 'string' ? filter.value : ''}
                          onChange={(event) =>
                            updateFilter(index, {
                              ...filter,
                              value: event.target.value,
                            })
                          }
                          placeholder="输入文本"
                          disabled={readOnly || busy}
                        />
                      )}
                      {unit && (
                        <span className="shrink-0 font-mono text-xs text-muted">
                          {unit}
                        </span>
                      )}
                    </div>

                    <button
                      className="icon-button !min-h-8 !min-w-8 border border-line bg-panel"
                      type="button"
                      aria-label={'删除过滤条件 ' + String(index + 1)}
                      onClick={() =>
                        onConfigChange((current) => ({
                          ...current,
                          universe_filters: (current.universe_filters ?? []).filter((_, itemIndex) => itemIndex !== index),
                        }))
                      }
                      disabled={readOnly || busy}
                    >
                      <Trash2 size={14} aria-hidden="true" />
                    </button>
                  </div>
                  {filter.field === 'industry_l1' && (
                    <p className="mt-1.5 text-xs leading-4 text-muted">
                      行业分类基于当前最新参考表，长周期历史回测可能存在轻微行业归属偏移。
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}
