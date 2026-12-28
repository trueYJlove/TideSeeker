"""Strict request models for the V0.2a local API."""

from datetime import date
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from quant_engine.factors.base import FACTOR_ID_PATTERN
from quant_engine.strategy.schema import (
    EtfAllocationShape,
    ExposureOverlayShape,
    FactorWeightShape,
    StrategyConfigShape,
    SubStrategyShape,
    UniverseFilterShape,
)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ArchiveRequest(_StrictModel):
    archived: bool = Field(strict=True)
    expected_revision: int = Field(strict=True, ge=0, le=2**53 - 1)


class StrategyArchiveRequest(ArchiveRequest):
    expected_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class TradeTotalsRequest(_StrictModel):
    observed_volume: int = Field(strict=True, ge=0, le=2**53 - 1)
    observed_amount: float = Field(strict=True, ge=0, le=1e15, allow_inf_nan=False)
    volume: int = Field(strict=True, gt=0, le=2**53 - 1)
    amount: float = Field(strict=True, gt=0, le=1e15, allow_inf_nan=False)


class MarketCorrectionRequest(_StrictModel):
    ts_code: str = Field(pattern=r"^[0-9]{6}\.(SH|SZ|BJ)$")
    trade_date: date
    kind: Literal["suspension", "ex_reference", "trade_totals"]
    previous_close: float = Field(strict=True, gt=0, le=1_000_000, allow_inf_nan=False)
    reference_price: float = Field(strict=True, gt=0, le=1_000_000, allow_inf_nan=False)
    source_url: str = Field(strict=True, min_length=9, max_length=512)
    totals: TradeTotalsRequest | None = None

    @model_validator(mode="after")
    def validate_totals(self) -> Self:
        if (self.kind == "trade_totals") != (self.totals is not None):
            raise ValueError("Trade totals are required only for trade_totals")
        return self

    @field_validator("source_url")
    @classmethod
    def validate_source(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            not value.isascii()
            or any(c.isspace() or ord(c) < 32 for c in value)
            or parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or "\\" in value
        ):
            raise ValueError(
                "Use a public HTTPS source URL without credentials or query"
            )
        return value


class SyncRepairRequest(_StrictModel):
    expected_revision: int = Field(strict=True, ge=0, le=2**53 - 1)
    corrections: list[MarketCorrectionRequest] = Field(
        default_factory=list, max_length=100
    )
    skip_failed_stocks: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def validate_skip_mode(self) -> Self:
        if self.skip_failed_stocks and self.corrections:
            raise ValueError(
                "skip_failed_stocks cannot be combined with corrections"
            )
        return self


class DataSyncRequest(_StrictModel):
    provider: Literal["baostock", "tushare_pro", "akshare"]
    start: date
    end: date
    run_id: str | None = None
    repair: SyncRepairRequest | None = None

    @field_validator("run_id")
    @classmethod
    def validate_run_id(cls, value: str | None) -> str | None:
        if value is not None:
            from uuid import UUID

            return str(UUID(value))
        return value

    @model_validator(mode="after")
    def validate_repair(self) -> Self:
        if self.repair is None:
            return self
        if self.run_id is None or self.provider != "baostock":
            raise ValueError("Repair requires the original BaoStock sync run")
        keys = {(item.ts_code, item.trade_date) for item in self.repair.corrections}
        if len(keys) != len(self.repair.corrections):
            raise ValueError("Duplicate repair item for the same stock and date")
        return self


class ScreeningRunRequest(_StrictModel):
    strategy_id: str = Field(default="a_share_mf_focus_v3", pattern=FACTOR_ID_PATTERN)
    trade_date: date | None = None
    manual_override: (
        Literal["BULL_LARGE", "BULL_SMALL", "OSC_LARGE", "OSC_SMALL", "BEAR_RISK_OFF"]
        | None
    ) = None
    account_id: int | None = Field(default=None, ge=1)
    account_capital: float | None = Field(
        default=None, gt=0, le=1e12, allow_inf_nan=False
    )


class PortfolioSettingsRequest(_StrictModel):
    initial_cash: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    rebalance_period_days: int | None = Field(default=None, ge=1)
    rebalance_on_regime_change: bool | None = None
    slippage_bps: float | None = Field(
        default=None, ge=0, lt=10_000, allow_inf_nan=False
    )
    commission_rate: float | None = Field(default=None, ge=0, lt=1, allow_inf_nan=False)
    stamp_duty_rate: float | None = Field(default=None, ge=0, lt=1, allow_inf_nan=False)
    lot_size_100: bool | None = None
    minimum_commission: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    delist_haircut: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)


class BacktestRequest(_StrictModel):
    strategy_id: str = Field(pattern=FACTOR_ID_PATTERN)
    start: date | None = None
    end: date | None = None
    groups: Literal[5, 10] = 5
    settings: PortfolioSettingsRequest | None = None


class JournalTradeCreateRequest(_StrictModel):
    ts_code: str = Field(pattern=r"^[0-9]{6}\.(SH|SZ|BJ)$")
    entry_date: date
    entry_price: float = Field(gt=0, allow_inf_nan=False)
    entry_shares: int = Field(gt=0, strict=True)
    exit_date: date | None = None
    exit_price: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    exit_shares: int | None = Field(default=None, gt=0, strict=True)
    snapshot_id: int | None = Field(default=None, ge=1)
    account_id: int | None = Field(default=None, ge=1)
    benchmark_topk_return_pct: float | None = Field(default=None, allow_inf_nan=False)
    note: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def check_exit(self) -> Self:
        exits = (self.exit_date, self.exit_price, self.exit_shares)
        if any(value is not None for value in exits) and not all(
            value is not None for value in exits
        ):
            raise ValueError(
                "exit_date, exit_price and exit_shares must be set together"
            )
        if self.exit_shares is not None and self.exit_shares != self.entry_shares:
            raise ValueError("Partial closes must be recorded as separate trades")
        if self.exit_date is not None and self.exit_date < self.entry_date:
            raise ValueError("exit_date must be on or after entry_date")
        return self


class JournalTradePatchRequest(_StrictModel):
    exit_date: date | None = None
    exit_price: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    exit_shares: int | None = Field(default=None, gt=0)
    account_id: int | None = Field(default=None, ge=1)
    benchmark_topk_return_pct: float | None = Field(default=None, allow_inf_nan=False)
    note: str | None = Field(default=None, max_length=2000)


class TradingAccountCreateRequest(_StrictModel):
    name: str = Field(min_length=1, max_length=64)
    initial_capital: float = Field(gt=0, le=1e12, allow_inf_nan=False)
    strategy_id: str | None = Field(default=None, pattern=FACTOR_ID_PATTERN)
    include_fees: bool = True
    is_default: bool = False
    claim_unassigned_trades: bool = False
    note: str | None = Field(default=None, max_length=500)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Account name cannot be blank")
        return cleaned


class TradingAccountUpdateRequest(_StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    initial_capital: float | None = Field(
        default=None, gt=0, le=1e12, allow_inf_nan=False
    )
    strategy_id: str | None = Field(default=None, pattern=FACTOR_ID_PATTERN)
    include_fees: bool | None = None
    is_default: bool | None = None
    note: str | None = Field(default=None, max_length=500)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Account name cannot be blank")
        return cleaned

    @model_validator(mode="after")
    def require_update(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("At least one account field must be provided")
        return self


class AccountCashFlowCreateRequest(_StrictModel):
    flow_date: date
    flow_type: Literal["DEPOSIT", "WITHDRAW"]
    amount: float = Field(gt=0, le=1e12, allow_inf_nan=False)
    note: str | None = Field(default=None, max_length=500)


class TradingAccountCalibrateRequest(_StrictModel):
    as_of_date: date
    mode: Literal["equity", "cash"]
    target_value: float = Field(ge=0, le=1e12, allow_inf_nan=False)
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_target(self) -> Self:
        if self.mode == "equity" and self.target_value <= 0:
            raise ValueError("Target net asset equity must be positive")
        return self


class TradingAccountClaimTradesRequest(_StrictModel):
    strategy_id: str | None = Field(default=None, pattern=FACTOR_ID_PATTERN)


class JournalTradePartialCloseRequest(_StrictModel):
    exit_date: date
    exit_price: float = Field(gt=0, allow_inf_nan=False)
    exit_shares: int = Field(gt=0, strict=True)
    note: str | None = Field(default=None, max_length=2000)


class JournalTradeBatchCreateRequest(_StrictModel):
    items: list[JournalTradeCreateRequest] = Field(min_length=1, max_length=50)
    mark_candidates_bought: bool = True


class ScreeningCandidatePatchRequest(_StrictModel):
    user_action: Literal["WATCH", "BOUGHT", "SKIPPED"] | None = None
    user_note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def require_update(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("At least one candidate field must be provided")
        return self


class _StrategyInputModel(_StrictModel):
    model_config = ConfigDict(strict=True)


class StrategyUniverseFilterInput(UniverseFilterShape, _StrategyInputModel):
    pass


class StrategyFactorInput(FactorWeightShape, _StrategyInputModel):
    pass


class StrategyBranchInput(SubStrategyShape, _StrategyInputModel):
    universe_filters: list[StrategyUniverseFilterInput] | None = None
    factors: list[StrategyFactorInput] = Field(default_factory=list)


class StrategyExposureOverlayInput(ExposureOverlayShape, _StrategyInputModel):
    pass


class StrategyEtfAllocationInput(EtfAllocationShape, _StrategyInputModel):
    pass


class StrategyConfigInput(StrategyConfigShape, _StrategyInputModel):
    universe_filters: list[StrategyUniverseFilterInput] = Field(default_factory=list)
    sub_strategies: dict[str, StrategyBranchInput]
    exposure_overlay: StrategyExposureOverlayInput | None = None
    etf_allocation: StrategyEtfAllocationInput | None = None


class StrategyValidateRequest(_StrictModel):
    yaml_content: str | None = Field(default=None, max_length=262144)
    parsed_config: StrategyConfigInput | None = None

    @model_validator(mode="after")
    def require_one_input(self) -> Self:
        if (self.yaml_content is None) == (self.parsed_config is None):
            raise ValueError("Provide exactly one of yaml_content or parsed_config")
        return self


class StrategyCreateRequest(_StrictModel):
    id: str = Field(pattern=FACTOR_ID_PATTERN)
    yaml_content: str = Field(min_length=1, max_length=262144)
    is_active: bool = True


class StrategyUpdateRequest(_StrictModel):
    yaml_content: str | None = Field(default=None, min_length=1, max_length=262144)
    is_active: bool | None = None

    @model_validator(mode="after")
    def require_update(self) -> Self:
        if self.yaml_content is None and self.is_active is None:
            raise ValueError("At least one strategy field must be provided")
        return self
