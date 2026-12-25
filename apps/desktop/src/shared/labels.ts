const BLOCKED_REASON_LABELS: Record<string, string> = {
  blocked_buy_limit_up: '拦截·涨停禁买',
  blocked_buy_suspended: '拦截·停牌禁买',
  blocked_sell_limit_down: '拦截·跌停禁卖',
  blocked_sell_suspended: '拦截·停牌禁卖',
  blocked_sell_t_plus_1: '拦截·T+1 禁卖',
  blocked_limit_up: '拦截·涨停',
  blocked_limit_down: '拦截·跌停',
  blocked_suspended: '拦截·停牌',
  blocked_t_plus_1: '拦截·T+1',
  blocked_insufficient_cash: '拦截·资金不足',
};

const BOARD_LABELS: Record<string, string> = {
  MAIN: '主板',
  STAR: '科创板',
  CHINEXT: '创业板',
  BSE: '北交所',
  GEM: '创业板',
  SME: '中小板',
};

const REGIME_LABELS: Record<string, string> = {
  BULL_LARGE: '大盘趋势',
  BULL_SMALL: '小盘趋势',
  OSC_LARGE: '大盘震荡',
  OSC_SMALL: '小盘震荡',
  BEAR_RISK_OFF: '风险防御',
};

const SHORT_TERM_STATE_LABELS: Record<string, string> = {
  ST_BULL_ACTIVE: '牛市积极',
  ST_OSC_ACTIVE: '震荡活跃',
  ST_BEAR_REBOUND: '熊市反抽',
  ST_CASH_DEFENSE: '空仓防御',
};

const MACRO_REGIME_LABELS: Record<string, string> = {
  MACRO_BULL: '宏观多头',
  MACRO_DEFENSIVE: '宏观防御',
};

const SUB_STRATEGY_LABELS: Record<string, string> = {
  bull_all_a: '全A多头分支',
  defensive_main: '主板防御分支',
  all_weather_rp: '全天候风险平价',
  cash_only: '空仓防御分支',
};

const TRADE_REASON_LABELS: Record<string, string> = {
  REBALANCE: '调仓',
  PENDING: '延迟卖出',
  DELIST: '退市强平',
  MAX_HOLD: '满期卖出',
  STOP_LOSS: '止损卖出',
  TRAILING_STOP: '移动止盈',
  REGIME_EXIT: '转空清仓',
  REGIME_TRIM: '减仓修剪',
};

const SYNC_STATUS_LABELS: Record<string, string> = {
  DONE: '已完成',
  SUCCEEDED: '已完成',
  PARTIAL: '部分完成',
  REVIEW_REQUIRED: '待核验 · 未发布',
  FAILED: '失败',
  RUNNING: '同步中',
  QUEUED: '排队中',
  CANCELLED: '已取消',
};

const FACTOR_CATEGORY_LABELS: Record<string, string> = {
  volume: '量价',
  fundamental: '基本面',
  momentum: '动量',
  volatility: '波动',
  quality: '质量',
  trend: '趋势',
  sentiment: '情绪',
  liquidity: '流动性',
  value: '估值',
  growth: '成长',
  risk: '风控',
  price: '价格',
  technical: '技术',
};

const EXPOSURE_MODE_LABELS: Record<string, string> = {
  vol_prop: '波动率比例控仓',
  vol_slot: '波动率槽位控仓',
};

const FACTOR_LABELS: Record<string, string> = {
  rps_20d: '20 日相对强度',
  trend_r2_slope_60d: '趋势斜率',
  dist_high_60d: '距 60 日高点',
  ret_5d: '5 日收益',
  bias_20d: '20 日乖离率',
  price_pos_20d: '20 日价格位置',
  vol_ratio_5_20: '量比',
  turnover_20d: '20 日换手率',
  up_vol_ratio_20d: '上涨成交占比',
  implied_circ_mv_20d: '20 日隐含流通市值',
  vol_20d: '20 日波动率',
  downside_vol_20d: '下行波动率',
  max_dd_60d: '60 日最大回撤',
  ep_ttm: '盈利收益率',
  roe_ttm: '净资产收益率',
  profit_yoy: '净利润同比',
  roe_ann: '年化 ROE',
  ocf_to_bv: '经营现金流/净资产',
  ocf_to_eps: '现金流含金量',
  ret_3d: '3 日收益',
  vol_ratio_3_20: '3/20 日量比',
  limit_up_count_10d: '10 日涨停次数',
  intraday_strength_5d: '5 日收盘承接强度',
  turnover_std_10d: '10 日换手波动率',
  amp_5d: '5 日平均振幅',
  ov_minus_id_10d: '10 日隔夜减日内',
  corr_pv_10d: '10 日价量相关性',
  turnover_5d: '5 日换手率',
  log_price: '对数股价',
};

const LOW_COVERAGE_PATTERN = /^Factor\s+(\S+)\s+has minimum coverage below 10%\.$/;
const MARKET_GAPS_PATTERN = /^No daily bars for (\d+) trading session\(s\)\. First and last quoted dates: (\d{4}-\d{2}-\d{2}) \/ (\d{4}-\d{2}-\d{2})\.$/;
const EMPTY_SIGNALS_PATTERN = /^(\d+)\s+active signal day\(s\) had no ranked candidates\.$/;

export function blockedReasonLabel(key: string): string {
  return BLOCKED_REASON_LABELS[key] ?? key.replace(/^blocked_/, '拦截·');
}

export function boardLabel(board: string | null | undefined): string {
  if (!board) return '板块未知';
  return BOARD_LABELS[board.toUpperCase()] ?? board;
}

export function regimeLabel(regime: string | null | undefined): string {
  if (!regime) return '暂无市场状态';
  return REGIME_LABELS[regime] ?? regime;
}

export function shortTermStateLabel(state: string | null | undefined): string {
  if (!state) return '暂无短线状态';
  return SHORT_TERM_STATE_LABELS[state] ?? state;
}

export function macroRegimeLabel(value: string | null | undefined): string {
  if (!value) return '—';
  return MACRO_REGIME_LABELS[value] ?? value;
}

export function subStrategyLabel(branch: string | null | undefined): string {
  if (!branch) return '—';
  return SUB_STRATEGY_LABELS[branch] ?? branch;
}

export function tradeReasonLabel(reason: string): string {
  return TRADE_REASON_LABELS[reason] ?? reason;
}

export function syncRunStatusLabel(status: string): string {
  return SYNC_STATUS_LABELS[status.toUpperCase()] ?? status;
}

export function factorLabel(factorId: string): string {
  return FACTOR_LABELS[factorId] ?? factorId;
}

export function factorCategoryLabel(category: string | null | undefined): string {
  if (!category) return '未分类';
  const normalized = category.trim().toLowerCase();
  return FACTOR_CATEGORY_LABELS[normalized] ?? category;
}

export function exposureModeLabel(mode: string | null | undefined): string {
  if (!mode) return '—';
  const normalized = mode.trim().toLowerCase();
  return EXPOSURE_MODE_LABELS[normalized] ?? mode;
}

export function formatFactorOptionLabel(factor: {
  display_name: string;
  category: string;
  lookback_days: number;
}): string {
  const category = factorCategoryLabel(factor.category);
  const days = factor.lookback_days;
  const hasLookback = days > 0
    && !factor.display_name.includes(`${days} 日`)
    && !factor.display_name.includes(`${days}日`);
  return hasLookback
    ? `${factor.display_name} · ${category} · ${days} 日`
    : `${factor.display_name} · ${category}`;
}

export function formatDiagnosticWarningMessage(warning: { code: string; message: string }): string {
  if (warning.code === 'MARKET_SESSION_GAPS') {
    const gaps = MARKET_GAPS_PATTERN.exec(warning.message);
    if (gaps) {
      return `回测区间内有 ${gaps[1]} 个交易日缺少全部日线行情。首末有记录的日期为 ${gaps[2]} 和 ${gaps[3]}，请补齐数据后重跑。`;
    }
  }
  const lowCoverage = LOW_COVERAGE_PATTERN.exec(warning.message);
  if (lowCoverage) {
    return `因子 ${lowCoverage[1]} 最低覆盖率不足 10%（当前数据源可能缺少对应数据或历史窗口不足）`;
  }
  const emptySignals = EMPTY_SIGNALS_PATTERN.exec(warning.message);
  if (emptySignals) {
    return `${emptySignals[1]} 个活跃信号日无入选标的`;
  }
  return warning.message;
}
