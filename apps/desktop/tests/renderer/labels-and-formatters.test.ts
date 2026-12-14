import { describe, expect, it } from 'vitest';
import { formatNullableNumber, formatPercent, formatRatePercent } from '../../src/shared/formatters';
import {
  blockedReasonLabel,
  boardLabel,
  formatDiagnosticWarningMessage,
  regimeLabel,
  syncRunStatusLabel,
} from '../../src/shared/labels';

describe('formatters and localized labels', () => {
  it('normalizes exact negative zero in fees and rates without hiding real negative values', () => {
    expect(formatNullableNumber(-0)).toBe('0');
    expect(formatRatePercent(-0)).toBe('0%');
    expect(formatPercent(-0)).toBe('0%');
    expect(formatNullableNumber(-0.01)).toBe('-0.01');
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
    expect(
      formatDiagnosticWarningMessage({
        code: 'LOW_FACTOR_COVERAGE',
        message: 'Factor roe_ttm has minimum coverage below 10%.',
      }),
    ).toContain('因子 roe_ttm 最低覆盖率不足 10%');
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
