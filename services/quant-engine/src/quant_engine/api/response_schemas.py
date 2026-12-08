"""Pydantic response contracts for the V0.2a local API."""

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class ResponseModel(BaseModel):
    """Keep future and factor-specific fields while documenting stable fields."""

    model_config = ConfigDict(extra="allow")


class ErrorInfo(ResponseModel):
    code: Literal[
        "INVALID_ARGUMENT",
        "UNAUTHORIZED",
        "FORBIDDEN_HOST",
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
    403: {"model": ErrorResponse, "description": "Forbidden host"},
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


class DataCoverageResponse(ResponseModel):
    calendar: CalendarCoverage
    daily_bars: DailyBarsCoverage
    index_daily: dict[str, IndexCoverage]
    valuation_daily: TableCoverage
    financial_pit: FinancialCoverage
    has_delisted: bool
    warnings: list[CoverageWarning]


class RegimeEnvelopeResponse(ResponseModel):
    regime: RegimeRecord | None


class FlatScreeningCandidate(ResponseModel):
    ts_code: str
    rank_no: int
    total_score: float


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


class ScreeningSnapshotResponse(ScreeningSnapshotSummary):
    candidates: list[ScreeningSnapshotCandidate]


class StrategyMetadata(ResponseModel):
    id: str
    version: str
    is_builtin: bool
    is_active: bool
    content_hash: str


class StrategiesResponse(ResponseModel):
    items: list[StrategyMetadata]
    total: int


class BacktestRunSummary(ResponseModel):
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
