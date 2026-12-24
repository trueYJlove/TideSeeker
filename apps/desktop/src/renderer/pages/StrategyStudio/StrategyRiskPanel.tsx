import { exposureModeLabel, shortTermStateLabel } from '../../../shared/labels';
import type { StrategyConfig } from './helpers';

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

function subStrategyConstraintSummary(subStrategy: StrategyConfig['sub_strategies'][string] | undefined): string {
  if (!subStrategy) return '待配置';
  if (subStrategy.top_k === 0) return '空仓防御';
  const parts: string[] = [`Top ${subStrategy.top_k}`];
  if (subStrategy.max_industry_positions) parts.push(`同行业 ≤ ${subStrategy.max_industry_positions}`);
  if (subStrategy.max_position_weight) parts.push(`单票 ≤ ${Math.round(subStrategy.max_position_weight * 100)}%`);
  if (subStrategy.max_holding_days) parts.push(`最长 ${subStrategy.max_holding_days} 日`);
  return parts.join(' · ');
}

function formatRatioPercent(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return `${Math.round(value * 100)}%`;
}

export function StrategyRiskPanel({
  config,
  readOnly,
  busy,
  onConfigChange,
}: {
  config: StrategyConfig;
  readOnly: boolean;
  busy: boolean;
  onConfigChange: (update: (current: StrategyConfig) => StrategyConfig) => void;
}) {
  const subStrategies = Object.entries(config.sub_strategies);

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

  const overlay = config.exposure_overlay;
  const etf = config.etf_allocation;

  return (
    <div className="space-y-4">
      {config.macro_routes && (
        <section className="panel-surface overflow-hidden" aria-label="宏观周期路由映射">
          <div className="border-b border-line bg-surface/40 px-4 py-3">
            <h3 className="text-sm font-semibold text-ink">宏观周期路由</h3>
            <p className="mt-0.5 text-xs text-muted">覆盖五态分支，按宏观偏多或防御状态切换目标子策略。</p>
          </div>
          <div className="grid grid-cols-1 gap-px bg-line sm:grid-cols-2">
            {MACRO_ROUTES.map((item) => {
              const subKey = config.macro_routes?.[item.key] ?? '';
              const subStrategy = subKey ? config.sub_strategies[subKey] : undefined;
              return (
                <div key={item.key} className="bg-panel p-4">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold text-ink">{item.label}</span>
                  </div>
                  {readOnly ? (
                    <div className="mt-2 font-mono text-sm font-medium text-secondary">
                      {subKey || '未映射'}
                    </div>
                  ) : (
                    <div className="mt-2">
                      <select
                        aria-label={'宏观路由 ' + item.key}
                        className="field-input !min-h-8 !rounded-md !px-2 font-mono text-xs"
                        value={subKey}
                        onChange={(event) => updateMacroRoute(item.key, event.target.value)}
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
                  )}
                  <p className="mt-1.5 text-xs tabular-nums text-muted">
                    {subStrategyConstraintSummary(subStrategy)}
                  </p>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {config.sentiment_routes && (
        <section className="panel-surface overflow-hidden" aria-label="短线情绪路由映射">
          <div className="border-b border-line bg-surface/40 px-4 py-3">
            <h3 className="text-sm font-semibold text-ink">短线情绪路由</h3>
            <p className="mt-0.5 text-xs text-muted">根据昨日涨停溢价、涨跌停比与市场宽度切换短线执行分支。</p>
          </div>
          <div className="grid grid-cols-[repeat(auto-fit,minmax(170px,1fr))] gap-px bg-line">
            {SENTIMENT_ORDER.map((stateKey) => {
              const subKey = config.sentiment_routes?.[stateKey] ?? '';
              const subStrategy = subKey ? config.sub_strategies[subKey] : undefined;
              return (
                <div key={stateKey} className="bg-panel p-4">
                  <span className="text-sm font-semibold text-ink">{shortTermStateLabel(stateKey)}</span>
                  <div className="mt-1.5 font-mono text-xs font-medium text-secondary">
                    {subKey || '未映射'}
                  </div>
                  <p className="mt-1.5 text-xs tabular-nums text-muted">
                    {subStrategyConstraintSummary(subStrategy)}
                  </p>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {overlay && (
        <section className="panel-surface overflow-hidden" aria-label="仓位控险叠加">
          <div className="border-b border-line bg-surface/40 px-4 py-3">
            <h3 className="text-sm font-semibold text-ink">仓位控险叠加</h3>
            <p className="mt-0.5 text-xs text-muted">基于组合近期波动率动态调节总仓位或持仓槽位，降低极端回撤。</p>
          </div>
          {readOnly ? (
            <div className="grid grid-cols-[repeat(auto-fit,minmax(108px,1fr))] gap-px bg-line">
              <div className="kpi-cell">
                <div className="text-xs text-muted">控险模式</div>
                <div className="mt-1.5 text-sm font-semibold text-ink">{exposureModeLabel(overlay.mode)}</div>
              </div>
              <div className="kpi-cell">
                <div className="text-xs text-muted">目标波动率</div>
                <div className="mt-1.5 text-sm font-semibold tabular-nums text-ink">{formatRatioPercent(overlay.target_vol)}</div>
              </div>
              <div className="kpi-cell">
                <div className="text-xs text-muted">最低仓位</div>
                <div className="mt-1.5 text-sm font-semibold tabular-nums text-ink">{formatRatioPercent(overlay.min_exposure)}</div>
              </div>
              <div className="kpi-cell">
                <div className="text-xs text-muted">防御上限</div>
                <div className="mt-1.5 text-sm font-semibold tabular-nums text-ink">{formatRatioPercent(overlay.defensive_cap)}</div>
              </div>
              <div className="kpi-cell">
                <div className="text-xs text-muted">调仓死区</div>
                <div className="mt-1.5 text-sm font-semibold tabular-nums text-ink">{formatRatioPercent(overlay.deadband)}</div>
              </div>
              <div className="kpi-cell">
                <div className="text-xs text-muted">最少持仓槽</div>
                <div className="mt-1.5 text-sm font-semibold tabular-nums text-ink">{overlay.min_slots ?? '—'}</div>
              </div>
              <div className="kpi-cell">
                <div className="text-xs text-muted">再入场冷却</div>
                <div className="mt-1.5 text-sm font-semibold tabular-nums text-ink">
                  {overlay.reentry_cooldown_days != null ? `${overlay.reentry_cooldown_days} 日` : '—'}
                </div>
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-[repeat(auto-fit,minmax(130px,1fr))] gap-3 px-4 py-4">
              <label className="field-label">
                模式
                <select
                  aria-label="控险模式"
                  className="field-input !min-h-8 text-xs"
                  value={overlay.mode}
                  disabled={busy}
                  onChange={(event) =>
                    updateExposureOverlay((current) => ({
                      ...current,
                      mode: event.target.value as 'vol_prop' | 'vol_slot',
                    }))
                  }
                >
                  <option value="vol_prop">波动率比例控仓 (vol_prop)</option>
                  <option value="vol_slot">波动率槽位控仓 (vol_slot)</option>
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
                  value={overlay.target_vol}
                  disabled={busy}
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
                  value={overlay.min_exposure ?? ''}
                  disabled={busy}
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
                  value={overlay.defensive_cap ?? ''}
                  disabled={busy}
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
                  value={overlay.deadband ?? ''}
                  disabled={busy}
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
                  value={overlay.min_slots ?? ''}
                  disabled={busy}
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
                  value={overlay.reentry_cooldown_days ?? ''}
                  disabled={busy}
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
          )}
        </section>
      )}

      {etf && (
        <section className="panel-surface overflow-hidden" aria-labelledby="etf-allocation-title">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface/40 px-4 py-3">
            <div>
              <h3 className="text-sm font-semibold text-ink" id="etf-allocation-title">
                跨资产 ETF 配置（{etf.mode === 'equal_weight' ? '等权再平衡' : '反波动率风险平价'}）
              </h3>
              <p className="mt-0.5 text-xs text-muted">
                独立于 A 股日线与宏观状态机；可在「YAML 源码」中克隆自定义标的与参数。
              </p>
            </div>
            <span className="text-xs font-medium tabular-nums text-secondary">
              单只上限 {Math.round((etf.max_weight ?? 0.5) * 100)}%
            </span>
          </div>
          <div className="grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] gap-px bg-line text-xs">
            <div className="kpi-cell">
              <div className="text-muted">配置标的</div>
              <div className="mt-1 font-mono font-semibold text-ink">
                {etf.symbols.join(' · ')}
              </div>
            </div>
            <div className="kpi-cell">
              <div className="text-muted">波动率窗口</div>
              <div className="mt-1 font-semibold tabular-nums text-ink">
                {etf.vol_window_days ?? 60} 个交易日
              </div>
            </div>
            <div className="kpi-cell">
              <div className="text-muted">单只权重上限</div>
              <div className="mt-1 font-semibold tabular-nums text-ink">
                {Math.round((etf.max_weight ?? 0.5) * 100)}%
              </div>
            </div>
            <div className="kpi-cell">
              <div className="text-muted">偏离再平衡死区</div>
              <div className="mt-1 font-semibold tabular-nums text-ink">
                {Math.round((etf.rebalance_deadband ?? 0.05) * 100)}%
              </div>
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
