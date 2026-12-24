import { describe, expect, it } from 'vitest';
import {
  formatFixedNumber,
  formatFixedPercent,
  formatFixedRatePercent,
  formatNullableNumber,
  formatPercent,
  formatRatePercent,
} from '../../src/shared/formatters';
import {
  blockedReasonLabel,
  boardLabel,
  exposureModeLabel,
  factorCategoryLabel,
  factorLabel,
  formatDiagnosticWarningMessage,
  formatFactorOptionLabel,
  regimeLabel,
  shortTermStateLabel,
  syncRunStatusLabel,
  tradeReasonLabel,
} from '../../src/shared/labels';

describe('formatters and localized labels', () => {
  it('normalizes exact negative zero in fees and rates without hiding real negative values', () => {
    expect(formatNullableNumber(-0)).toBe('0');
    expect(formatRatePercent(-0)).toBe('0%');
    expect(formatPercent(-0)).toBe('0%');
    expect(formatNullableNumber(-0.01)).toBe('-0.01');
  });

  it('formats fixed-precision financial numbers and rates for aligned tabular columns', () => {
    expect(formatFixedNumber(-0)).toBe('0.00');
    expect(formatFixedNumber(4.1, 2)).toBe('4.10');
    expect(formatFixedNumber(2313.5, 2)).toBe('2,313.50');
    expect(formatFixedNumber(85, 3)).toBe('85.000');
    expect(formatFixedNumber(null)).toBe('—');
    expect(formatFixedPercent(-0)).toBe('0.00%');
    expect(formatFixedPercent(0.23)).toBe('+23.00%');
    expect(formatFixedPercent(-0.086)).toBe('-8.60%');
    expect(formatFixedRatePercent(-0)).toBe('0.00%');
    expect(formatFixedRatePercent(0.5)).toBe('50.00%');
    expect(formatFixedRatePercent(null)).toBe('—');
  });

  it('formats unsigned rates without a leading plus sign while keeping signed returns signed', () => {
    expect(formatRatePercent(0.0325)).toBe('3.25%');
    expect(formatRatePercent(5.8334)).toBe('583.34%');
    expect(formatRatePercent(null)).toBe('—');
    expect(formatPercent(0.0325)).toBe('+3.25%');
    expect(formatPercent(-0.0861)).toBe('-8.61%');
  });

  it('maps blocked reasons, boards, regimes, sync statuses, and English diagnostic warnings to Chinese', () => {
    expect(blockedReasonLabel('blocked_buy_limit_up')).toBe('拦截·涨停禁买');
    expect(blockedReasonLabel('blocked_sell_t_plus_1')).toBe('拦截·T+1 禁卖');
    expect(boardLabel('MAIN')).toBe('主板');
    expect(boardLabel('CHINEXT')).toBe('创业板');
    expect(boardLabel(null)).toBe('板块未知');
    expect(regimeLabel('OSC_LARGE')).toBe('大盘震荡');
    expect(regimeLabel('BEAR_RISK_OFF')).toBe('风险防御');
    expect(syncRunStatusLabel('PARTIAL')).toBe('部分完成');
    expect(syncRunStatusLabel('DONE')).toBe('已完成');
    expect(shortTermStateLabel('ST_BULL_ACTIVE')).toBe('牛市积极');
    expect(shortTermStateLabel('ST_BEAR_REBOUND')).toBe('熊市反抽');
    expect(shortTermStateLabel('ST_CASH_DEFENSE')).toBe('空仓防御');
    expect(tradeReasonLabel('MAX_HOLD')).toBe('满期卖出');
    expect(tradeReasonLabel('STOP_LOSS')).toBe('止损卖出');
    expect(tradeReasonLabel('TRAILING_STOP')).toBe('移动止盈');
    expect(tradeReasonLabel('REGIME_EXIT')).toBe('转空清仓');
    expect(tradeReasonLabel('REGIME_TRIM')).toBe('减仓修剪');
    expect(factorLabel('trend_r2_slope_60d')).toBe('趋势斜率');
    expect(factorLabel('rps_20d')).toBe('20 日相对强度');
    expect(factorLabel('custom_alpha_x')).toBe('custom_alpha_x');
    expect(factorCategoryLabel('volume')).toBe('量价');
    expect(factorCategoryLabel('fundamental')).toBe('基本面');
    expect(factorCategoryLabel('趋势')).toBe('趋势');
    expect(exposureModeLabel('vol_prop')).toBe('波动率比例控仓');
    expect(exposureModeLabel('vol_slot')).toBe('波动率槽位控仓');
    expect(formatFactorOptionLabel({ display_name: '20 日隐含流通市值', category: 'volume', lookback_days: 20 })).toBe('20 日隐含流通市值 · 量价');
    expect(formatFactorOptionLabel({ display_name: '趋势斜率', category: 'trend', lookback_days: 60 })).toBe('趋势斜率 · 趋势 · 60 日');
    expect(
      formatDiagnosticWarningMessage({
        code: 'LOW_FACTOR_COVERAGE',
        message: 'Factor roe_ttm has minimum coverage below 10%.',
      }),
    ).toContain('因子 roe_ttm 最低覆盖率不足 10%');
    expect(
      formatDiagnosticWarningMessage({
        code: 'MARKET_SESSION_GAPS',
        message: 'No daily bars for 2 trading session(s). First and last quoted dates: 2025-06-03 / 2025-06-05.',
      }),
    ).toBe('回测区间内有 2 个交易日缺少全部日线行情。首末有记录的日期为 2025-06-03 和 2025-06-05，请补齐数据后重跑。');
    expect(
      formatDiagnosticWarningMessage({
        code: 'EMPTY_SIGNAL_DAYS',
        message: '19 active signal day(s) had no ranked candidates.',
      }),
    ).toBe('19 个活跃信号日无入选标的');
    expect(
      formatDiagnosticWarningMessage({
        code: 'LOW_FACTOR_COVERAGE',
        message: 'ROE 因子覆盖率偏低。',
      }),
    ).toBe('ROE 因子覆盖率偏低。');
  });
});
