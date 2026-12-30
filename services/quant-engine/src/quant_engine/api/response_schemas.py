"""Pydantic response contracts for the V0.2a local API."""

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from quant_engine.strategy.schema import StrategyConfig


class ResponseModel(BaseModel):
    """Keep future and factor-specific fields while documenting stable fields."""

    model_config = ConfigDict(extra="allow")


class ErrorInfo(ResponseModel):
    code: Literal[
        "INVALID_ARGUMENT",
        "UNAUTHORIZED",
        "FORBIDDEN_HOST",
        "FORBIDDEN",
        "RESOURCE_NOT_FOUND",
        "ARTIFACT_MISSING",
        "CONFLICT",
        "VALIDATION_ERROR",
        "INTERNAL_ERROR",
    ]
    message: str
    details: Any | None


class ErrorResponse(ResponseModel):
    error: ErrorInfo


API_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorResponse, "description": "Invalid argument"},
    401: {"model": ErrorResponse, "description": "Unauthorized"},
    403: {"model": ErrorResponse, "description": "Forbidden request"},
    404: {"model": ErrorResponse, "description": "Resource not found"},
    409: {"model": ErrorResponse, "description": "Conflict"},
    422: {"model": ErrorResponse, "description": "Request validation error"},
    500: {"model": ErrorResponse, "description": "Internal error"},
}


class HealthResponse(ResponseModel):
    status: Literal["ok"]


class DateBounds(ResponseModel):
    start: date
    end: date


class RegimeRecord(ResponseModel):
    trade_date: date
    raw_regime: str | None
    confirmed_regime: str | None
    is_circuit_breaker: bool
    days_in_regime: int
    cooldown_remaining: int
    confidence_score: float | None
    breadth_ma20: float | None
    comp_idx_dev: float | None
    comp_ma20_slope: float | None
    style_spread_20d: float | None
    mkt_amt_ratio: float | None
    panic_drop_ratio: float | None


class SystemStatusResponse(ResponseModel):
    workspace_dir: str
    schema_version: int
    tushare_configured: bool
    market_date_bounds: DateBounds | None
    latest_regime_date: date | None
    latest_regime: RegimeRecord | None
    active_jobs_count: int


class JobResponse(ResponseModel):
    id: str
    job_type: Literal["SYNC", "BACKTEST"]
    status: Literal["QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED"]
    progress_pct: float
    stage: str
    message: str | None
    params: dict[str, Any]
    result: dict[str, Any] | None
    error_message: str | None
    created_at: str
    started_at: str | None
    finished_at: str | None


class JobEnvelopeResponse(ResponseModel):
    job: JobResponse


class CoverageWarning(ResponseModel):
    code: str
    severity: str
    message: str


class CalendarCoverage(ResponseModel):
    start: date | None
    end: date | None
    trading_sessions: int


class DailyBarsCoverage(ResponseModel):
    start: date | None
    end: date | None
    valid_stock_count: int
    covered_sessions: int
    coverage_pct: float


class IndexCoverage(ResponseModel):
    start: date | None
    end: date | None
    covered_sessions: int
    coverage_pct: float


class TableCoverage(ResponseModel):
    covered_sessions: int
    coverage_pct: float


class FinancialCoverage(TableCoverage):
    pit_mode: Literal["EXACT_ANN_DATE", "STATUTORY_FALLBACK"] | None


class SyncPublication(ResponseModel):
    provider: str
    status: str
    pit_mode: str | None
    st_mode: str | None
    mv_mode: str | None


class DataCoverageResponse(ResponseModel):
    latest_sync: SyncPublication | None = None
    calendar: CalendarCoverage
    daily_bars: DailyBarsCoverage
    index_daily: dict[str, IndexCoverage]
    valuation_daily: TableCoverage
    financial_pit: FinancialCoverage
    has_delisted: bool
    warnings: list[CoverageWarning]


class ShortTermSentimentRecord(ResponseModel):
    trade_date: date
    short_term_state: str | None
    is_panic_veto: bool
    is_osc_sentiment_active: bool
    is_bear_pulse_active: bool
    limit_up_count: int
    limit_down_count: int
    limit_up_ratio: float | None
    limit_down_ratio: float | None
    limit_up_down_ratio: float | None
    prev_limit_up_premium: float | None
    prev_limit_up_win_rate: float | None
    up_stock_ratio: float | None
    breadth_ma5: float | None
    mkt_amt_ratio: float | None
    panic_drop_ratio: float | None = None
    suggested_max_positions: int
    suggested_single_weight: float
    suggested_total_exposure: float


class MacroRegimeRecord(ResponseModel):
    trade_date: date
    raw_macro_regime: str | None
    macro_regime: Literal["MACRO_BULL", "MACRO_DEFENSIVE"] | None
    brd20: float | None
    brd60: float | None
    amt_ratio: float | None


class RegimeEnvelopeResponse(ResponseModel):
    regime: RegimeRecord | None
    short_term_sentiment: ShortTermSentimentRecord | None = None
    macro_regime: MacroRegimeRecord | None = None


class FlatScreeningCandidate(ResponseModel):
    ts_code: str
    rank_no: int
    total_score: float


class HoldingAdvisory(ResponseModel):
    trade_id: int
    ts_code: str
    name: str | None = None
    industry_l1: str | None = None
    entry_date: date
    entry_price: float
    entry_shares: int
    holding_trading_days: int
    rebalance_period_days: int
    is_rebalance_due: bool
    current_close: float | None = None
    unrealized_return_pct: float | None = None
    current_rank: int | None = None
    current_score: float | None = None
    sell_rank_buffer: int | None = None
    current_market_value: float | None = None
    current_weight: float | None = None
    target_weight: float | None = None
    sell_ratio: float | None = None
    suggested_sell_shares: int | None = None
    remaining_shares: int | None = None
    action: Literal["SELL", "TRIM", "WATCH", "HOLD"]
    reason_code: str
    reason_text: str
    risk_warnings: list[str] = Field(default_factory=list)
    strategy_linked: bool = True


class ExecutionPlanSummary(ResponseModel):
    account_id: int | None = None
    account_name: str | None = None
    account_capital: float | None = None
    current_market_value: float | None = None
    current_cash: float | None = None
    estimated_sell_proceeds: float | None = None
    available_buy_budget: float | None = None
    last_calibration_date: date | None = None
    capital_warning: str | None = None
    open_holdings_count: int = 0
    sell_holdings_count: int = 0
    trim_holdings_count: int = 0
    retained_holdings_count: int = 0
    available_buy_slots: int = 0
    planned_buy_count: int = 0
    current_exposure: float | None = None
    post_sell_exposure: float | None = None
    target_exposure: float | None = None
    per_buy_target_weight: float | None = None


class ScreeningRunResponse(ResponseModel):
    status: Literal["ok", "no_regime", "cash_only"]
    snapshot_id: int | None
    trade_date: date
    strategy_id: str
    auto_regime: str | None
    effective_regime: str | None
    is_manual_override: bool
    active_sub_strategy: str | None
    universe_size: int
    candidates: list[FlatScreeningCandidate]
    target_exposure: float | None = None
    target_positions: int | None = None
    max_position_weight: float | None = None
    market_vol_20d: float | None = None
    sell_rank_buffer: int | None = None
    rebalance_period_days: int | None = None
    exposure_mode: str | None = None
    routing_mode: Literal["macro", "sentiment", "regime", "etf"] | None = None
    macro_regime: Literal["MACRO_BULL", "MACRO_DEFENSIVE"] | None = None
    execution_summary: ExecutionPlanSummary | None = None
    holding_advisories: list[HoldingAdvisory] = Field(default_factory=list)


class ScreeningSnapshotSummary(ResponseModel):
    id: int
    trade_date: date
    strategy_id: str
    auto_regime: str
    effective_regime: str
    is_manual_override: bool
    active_sub_strategy: str | None
    universe_size: int


class ScreeningSnapshotsResponse(ResponseModel):
    items: list[ScreeningSnapshotSummary]
    total: int
    limit: int
    offset: int


class FactorAttribution(ResponseModel):
    model_config = ConfigDict(extra="forbid")

    raw: float | None = None
    percentile: float | None = None
    contribution: float | None = None


class ScreeningSnapshotCandidate(ResponseModel):
    ts_code: str
    rank_no: int
    total_score: float
    factor_breakdown: dict[str, FactorAttribution]
    risk_tags: list[str]
    user_action: str | None
    user_note: str | None
    name: str | None
    industry_l1: str | None
    close: float | None
    pct_chg: float | None
    suggested_action: Literal[
        "BUY", "BACKUP", "HELD", "SKIP_INDUSTRY", "SKIP_FULL"
    ] | None = None
    suggested_weight: float | None = None
    suggested_shares: int | None = None
    suggested_amount: float | None = None
    action_reason: str | None = None


class ScreeningSnapshotResponse(ScreeningSnapshotSummary):
    candidates: list[ScreeningSnapshotCandidate]
    target_exposure: float | None = None
    target_positions: int | None = None
    max_position_weight: float | None = None
    market_vol_20d: float | None = None
    sell_rank_buffer: int | None = None
    rebalance_period_days: int | None = None
    exposure_mode: str | None = None
    routing_mode: Literal["macro", "sentiment", "regime", "etf"] | None = None
    macro_regime: Literal["MACRO_BULL", "MACRO_DEFENSIVE"] | None = None
    execution_summary: ExecutionPlanSummary | None = None
    holding_advisories: list[HoldingAdvisory] = Field(default_factory=list)


class PurgeResponse(ResponseModel):
    model_config = ConfigDict(extra="forbid")

    deleted: Literal[True]
    id: str


class ArchiveResponse(ResponseModel):
    model_config = ConfigDict(extra="forbid")

    archived_at: str | None
    record_revision: int


class StrategyMetadata(ResponseModel):
    model_config = ConfigDict(extra="forbid")

    archived_at: str | None = None
    record_revision: int | None = None
    id: str
    version: str
    is_builtin: bool
    is_active: bool
    content_hash: str
    updated_at: str | None = None


class StrategiesResponse(ResponseModel):
    items: list[StrategyMetadata]
    total: int


class BacktestRunSummary(ResponseModel):
    archived_at: str | None = None
    record_revision: int | None = None
    run_id: str
    strategy_id: str | None
    strategy_version: str | None
    start_date: date | None
    end_date: date | None
    total_return: float | None
    total_turnover: float | None
    trade_count: int | None
    pit_mode: Literal["EXACT_ANN_DATE", "STATUTORY_FALLBACK"] | None
    has_delisted_data: bool | None
    created_at: str | None


class BacktestsResponse(ResponseModel):
    items: list[BacktestRunSummary]
    total: int
    limit: int
    offset: int


class BacktestKpis(ResponseModel):
    annualized_return: float | None
    max_drawdown: float | None
    sharpe_ratio: float | None
    win_rate: float | None


class DiagnosticWarning(ResponseModel):
    code: str
    severity: str
    message: str


class BacktestDetailResponse(ResponseModel):
    run_id: str
    strategy_id: str | None
    strategy_version: str | None
    start_date: date | None
    end_date: date | None
    created_at: str | None
    audit: dict[str, Any]
    kpis: BacktestKpis
    diagnostic_warnings: list[DiagnosticWarning]


class BacktestNavPoint(ResponseModel):
    trade_date: date
    signal_date: date | None
    signal_regime: str | None
    cash: float
    market_value: float
    equity: float
    nav: float | None
    positions: int
    pending_sells: int
    drawdown: float
    benchmark_nav: float | None


class BacktestNavResponse(ResponseModel):
    run_id: str
    items: list[BacktestNavPoint]
    total: int
    benchmark: Literal["000300.SH", "000985.CSI"]


class BacktestQuantileRow(ResponseModel):
    universe: str
    scope: str
    segment: str
    horizon: int
    quantile: int
    days: int | None = None
    observations: int | None = None
    mean_return: float | None = None
    mean_excess_return: float | None = None
    win_rate: float | None = None
    profit_loss_ratio: float | None = None
    monotonicity: float | None = None
    rank_ic: float | None = None
    icir: float | None = None


class BacktestQuantilesResponse(ResponseModel):
    items: list[BacktestQuantileRow]
    total: int


class BacktestTrade(ResponseModel):
    trade_date: date
    signal_date: date
    ts_code: str
    side: Literal["BUY", "SELL"]
    reason: str
    rank_no: int | None
    adj_shares: float | None
    raw_open: float | None
    fill_price: float | None
    gross_value: float | None
    commission: float | None
    stamp_duty: float | None
    cash_change: float | None
    name: str | None


class BacktestTradesResponse(ResponseModel):
    items: list[BacktestTrade]
    total: int
    limit: int
    offset: int


class StrictResponseModel(BaseModel):
    """Closed contract for newly introduced Local API responses."""

    model_config = ConfigDict(extra="forbid")


class SyncCheckpointCounts(StrictResponseModel):
    total: int
    done: int
    failed: int
    pending: int


class DataSyncRunDeleteResponse(StrictResponseModel):
    id: str
    deleted: bool
    cleanup_pending: bool = False


class DataSyncRunItem(StrictResponseModel):
    publication_held: bool = False
    record_revision: int
    id: str
    provider: str
    sync_scope: str
    status: str
    pit_mode: str | None
    st_mode: str | None
    mv_mode: str | None
    has_delisted: bool | None
    created_at: str | None
    checkpoints: SyncCheckpointCounts


class DataSyncRunsResponse(StrictResponseModel):
    items: list[DataSyncRunItem]
    total: int
    limit: int
    offset: int


class SyncCheckpointItem(StrictResponseModel):
    sync_scope: str
    partition_key: str
    status: str
    rows_fetched: int
    retry_count: int
    error_message: str | None
    error_date: str | None = None
    error_check: str | None = None


class SyncReviewIssue(StrictResponseModel):
    partition_key: str
    error_message: str
    error_date: str | None
    error_check: str | None


class DataSyncRunDetailResponse(StrictResponseModel):
    publication_held: bool = False
    review_issues: list[SyncReviewIssue] = Field(default_factory=list)
    record_revision: int
    id: str
    provider: str
    sync_scope: str
    status: str
    pit_mode: str | None
    st_mode: str | None
    mv_mode: str | None
    has_delisted: bool | None
    created_at: str | None
    total: int
    limit: int
    offset: int
    checkpoints: list[SyncCheckpointItem]


class JournalTradeItem(StrictResponseModel):
    id: int
    ts_code: str
    entry_date: date
    entry_price: float
    entry_shares: int
    exit_date: date | None
    exit_price: float | None
    exit_shares: int | None
    model_rank_at_entry: int | None
    regime_at_entry: str | None
    realized_return_pct: float | None
    benchmark_topk_return_pct: float | None
    snapshot_id: int | None
    note: str | None
    created_at: str | None
    updated_at: str | None
    is_adj_corrected: bool
    realized_return_source: Literal["UNKNOWN", "PENDING", "RAW", "ADJUSTED"] = "UNKNOWN"
    benchmark_source: Literal["UNKNOWN", "AUTO", "MANUAL"] = "UNKNOWN"
    strategy_id: str | None = None
    account_id: int | None = None
    account_name: str | None = None
    name: str | None = None


class JournalSummary(StrictResponseModel):
    total_trades: int
    open_trades: int
    closed_trades: int
    win_rate: float | None
    avg_realized_return_pct: float | None
    avg_excess_return_pct: float | None


class JournalTradesResponse(StrictResponseModel):
    items: list[JournalTradeItem]
    total: int
    limit: int
    offset: int
    summary: JournalSummary


class JournalTradeResponse(StrictResponseModel):
    trade: JournalTradeItem


class JournalTradePartialCloseResponse(StrictResponseModel):
    closed_trade: JournalTradeItem
    remaining_trade: JournalTradeItem | None = None


class JournalTradeBatchCreateResponse(StrictResponseModel):
    trades: list[JournalTradeItem]
    created_count: int


class JournalPerformanceKpis(StrictResponseModel):
    initial_capital: float
    net_deposits: float = 0.0
    calibration_total: float = 0.0
    last_calibration_date: date | None = None
    current_equity: float
    current_cash: float
    current_market_value: float
    current_exposure: float
    total_return: float
    annualized_return: float | None = None
    max_drawdown: float
    max_drawdown_date: date | None = None
    sharpe_ratio: float | None = None
    total_pnl: float
    realized_pnl: float
    unrealized_pnl: float
    total_estimated_fees: float
    benchmark_return: float | None = None
    excess_return: float | None = None
    total_trades: int
    open_trades: int
    closed_trades: int
    win_rate: float | None = None
    profit_loss_ratio: float | None = None
    avg_holding_days: float | None = None
    avg_excess_vs_topk: float | None = None


class JournalNavPoint(StrictResponseModel):
    trade_date: date
    equity: float
    cash: float
    market_value: float
    nav: float
    cumulative_return: float
    drawdown: float
    exposure: float
    positions: int
    benchmark_nav: float | None = None
    signal_regime: str | None = None


class JournalMonthlyReturn(StrictResponseModel):
    month: str
    portfolio_return: float
    benchmark_return: float | None = None
    excess_return: float | None = None
    pnl: float
    trade_count: int


class JournalOpenPosition(StrictResponseModel):
    trade_id: int
    ts_code: str
    name: str | None = None
    industry_l1: str | None = None
    strategy_id: str | None = None
    entry_date: date
    entry_price: float
    entry_shares: int
    current_close: float
    market_value: float
    cost_basis: float
    weight: float | None = None
    unrealized_pnl: float
    unrealized_return_pct: float | None = None
    holding_trading_days: int


class JournalSymbolAttribution(StrictResponseModel):
    ts_code: str
    name: str | None = None
    trade_count: int
    closed_count: int
    open_count: int
    realized_pnl: float
    unrealized_pnl: float
    total_pnl: float
    win_rate: float | None = None


class JournalRegimeAttribution(StrictResponseModel):
    regime: str
    trade_count: int
    closed_count: int
    win_rate: float | None = None
    avg_return_pct: float | None = None
    total_pnl: float


class JournalPerformanceResponse(StrictResponseModel):
    has_trades: bool
    strategy_id: str | None = None
    account_id: int | None = None
    account_name: str | None = None
    benchmark: Literal["000300.SH", "000985.CSI"]
    include_fees: bool
    start_date: date | None = None
    end_date: date | None = None
    capital_source: Literal["NONE", "USER", "INFERRED_PEAK_COST", "ACCOUNT"]
    warnings: list[DiagnosticWarning] = Field(default_factory=list)
    kpis: JournalPerformanceKpis
    nav_series: list[JournalNavPoint] = Field(default_factory=list)
    monthly_returns: list[JournalMonthlyReturn] = Field(default_factory=list)
    open_positions: list[JournalOpenPosition] = Field(default_factory=list)
    symbol_attribution: list[JournalSymbolAttribution] = Field(default_factory=list)
    regime_attribution: list[JournalRegimeAttribution] = Field(default_factory=list)


class JournalTradeDeleteResponse(StrictResponseModel):
    deleted: bool
    id: int


class CandidateUpdateResponse(StrictResponseModel):
    snapshot_id: int
    ts_code: str
    rank_no: int
    total_score: float
    factor_breakdown: dict[str, FactorAttribution]
    risk_tags: list[str]
    user_action: Literal["WATCH", "BOUGHT", "SKIPPED"] | None
    user_note: str | None


class StockDirectoryItem(StrictResponseModel):
    ts_code: str
    name: str
    is_delisted: bool


class StockDirectoryResponse(StrictResponseModel):
    items: list[StockDirectoryItem]


class DailyRecordValues(StrictResponseModel):
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    volume: float | None
    amount: float | None
    total_mv: float | None


class DailyRecord(StrictResponseModel):
    date: date
    status: Literal[
        "RECORDED", "SUSPENSION_FLAG", "MISSING", "NON_TRADING", "CALENDAR_UNKNOWN",
        "NOT_LISTED", "DELISTED", "LISTING_UNKNOWN", "PENDING",
    ]
    bar: DailyRecordValues | None


class StockDailyRecordsResponse(StrictResponseModel):
    ts_code: str
    name: str | None
    items: list[DailyRecord]


class StockBarItem(StrictResponseModel):
    trade_date: date
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    pre_close: float | None
    adj_factor: float | None
    up_limit: float | None
    down_limit: float | None
    pct_chg: float | None
    volume: float | None
    amount: float | None
    turnover_rate: float | None
    total_mv: float | None
    circ_mv: float | None
    is_st: bool
    is_suspended: bool
    confirmed_regime: str | None


class StockBarsResponse(StrictResponseModel):
    ts_code: str
    adjust_mode: Literal["qfq", "hfq", "none"]
    items: list[StockBarItem]


class StockProfile(StrictResponseModel):
    ts_code: str
    name: str | None
    exchange: str | None
    board: str | None
    industry_l1: str | None
    list_date: date | None


class FactorContributionItem(StrictResponseModel):
    factor_id: str
    raw_value: float | None
    percentile: float | None
    weight: float | None
    contribution: float | None
    excess_contribution: float | None


class SnapshotAttribution(StrictResponseModel):
    snapshot_id: int
    strategy_version: str | None = None
    strategy_hash: str | None = None
    weight_source: Literal["UNKNOWN", "SNAPSHOT", "STORED_CONTRIBUTION"] = "UNKNOWN"
    strategy_id: str
    trade_date: date
    regime: str
    rank_no: int
    total_score: float
    factors: list[FactorContributionItem]
    risk_tags: list[str]
    user_action: Literal["WATCH", "BOUGHT", "SKIPPED"] | None
    user_note: str | None


class RiskTag(StrictResponseModel):
    code: str
    severity: str
    summary: str
    ann_date: date | None
    event_date: date | None


class RecentAppearance(StrictResponseModel):
    snapshot_id: int
    trade_date: date
    strategy_id: str
    regime: str
    rank_no: int
    total_score: float


class StockAttributionResponse(StrictResponseModel):
    ts_code: str
    profile: StockProfile | None
    latest_bar: StockBarItem | None
    snapshot_attribution: SnapshotAttribution | None
    risk_tags: list[RiskTag]
    recent_appearances: list[RecentAppearance]
    related_trades: list[JournalTradeItem]


class AvailableFactor(StrictResponseModel):
    id: str
    lookback_days: int
    default_direction: Literal["asc", "desc"] | None
    requires_fundamental: bool
    display_name: str
    category: str


class UniverseFilterSchema(StrictResponseModel):
    boolean_fields: list[str]
    text_fields: list[str]
    numeric_fields: list[str]
    operators: list[str]
    units: dict[str, str]
    boards: list[str]


class StrategyDetailResponse(StrictResponseModel):
    metadata: StrategyMetadata
    yaml_content: str
    parsed_config: StrategyConfig
    available_factors: list[AvailableFactor]
    universe_filter_schema: UniverseFilterSchema


class StrategyValidationError(StrictResponseModel):
    loc: list[str | int]
    code: str
    message: str


class StrategyValidationResponse(StrictResponseModel):
    valid: bool
    content_hash: str | None
    parsed_config: StrategyConfig | None
    normalized_yaml: str | None
    errors: list[StrategyValidationError]


class StrategyMutationResponse(StrictResponseModel):
    metadata: StrategyMetadata
    yaml_content: str
    parsed_config: StrategyConfig


class StrategyUpdateResponse(StrictResponseModel):
    metadata: StrategyMetadata


class TradingAccountSummary(StrictResponseModel):
    id: int
    name: str
    initial_capital: float
    strategy_id: str | None = None
    include_fees: bool
    is_default: bool
    note: str | None = None
    created_at: str
    updated_at: str
    as_of_date: date | None = None
    net_deposits: float = 0.0
    net_capital: float = 0.0
    calibration_total: float = 0.0
    last_calibration_date: date | None = None
    current_equity: float
    current_cash: float
    current_market_value: float
    current_exposure: float
    total_pnl: float
    total_return: float
    open_trades_count: int = 0
    total_trades_count: int = 0


class TradingAccountsResponse(StrictResponseModel):
    items: list[TradingAccountSummary]
    unassigned_trades_count: int = 0
    unassigned_open_trades_count: int = 0


class TradingAccountResponse(StrictResponseModel):
    account: TradingAccountSummary


class TradingAccountDeleteResponse(StrictResponseModel):
    deleted: Literal[True]
    id: int


class AccountCashFlowItem(StrictResponseModel):
    id: int
    account_id: int
    flow_date: date
    flow_type: Literal["DEPOSIT", "WITHDRAW", "CALIBRATION"]
    amount: float
    note: str | None = None
    created_at: str


class AccountCashFlowsResponse(StrictResponseModel):
    items: list[AccountCashFlowItem]
    total: int


class AccountCashFlowMutationResponse(StrictResponseModel):
    cash_flow: AccountCashFlowItem
    account: TradingAccountSummary


class AccountCashFlowDeleteResponse(StrictResponseModel):
    deleted: Literal[True]
    id: int
    account: TradingAccountSummary


class TradingAccountClaimTradesResponse(StrictResponseModel):
    claimed_count: int
    account: TradingAccountSummary
