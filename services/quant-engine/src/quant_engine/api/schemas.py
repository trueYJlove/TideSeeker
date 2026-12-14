"""Strict request models for the V0.2a local API."""

from datetime import date
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from quant_engine.factors.base import FACTOR_ID_PATTERN


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ArchiveRequest(_StrictModel):
    archived: bool = Field(strict=True)
    expected_revision: int = Field(strict=True, ge=0, le=2**53 - 1)


class StrategyArchiveRequest(ArchiveRequest):
    expected_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class DataSyncRequest(_StrictModel):
    provider: Literal["baostock", "tushare_pro", "akshare"]
    start: date
    end: date
    run_id: str | None = None

    @field_validator("run_id")
    @classmethod
    def validate_run_id(cls, value: str | None) -> str | None:
        if value is not None:
            from uuid import UUID

            return str(UUID(value))
        return value


class ScreeningRunRequest(_StrictModel):
    strategy_id: str = Field(default="a_share_regime_v1", pattern=FACTOR_ID_PATTERN)
    trade_date: date | None = None
    manual_override: (
        Literal["BULL_LARGE", "BULL_SMALL", "OSC_LARGE", "OSC_SMALL", "BEAR_RISK_OFF"]
        | None
    ) = None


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
    benchmark_topk_return_pct: float | None = Field(default=None, allow_inf_nan=False)
    note: str | None = Field(default=None, max_length=2000)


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


class StrategyUniverseFilterInput(_StrategyInputModel):
    field: str
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in"]
    value: bool | str | int | float | list[str]


class StrategyFactorInput(_StrategyInputModel):
    id: str
    weight: float
    direction: Literal["asc", "desc"] | None = None


class StrategyBranchInput(_StrategyInputModel):
    top_k: int
    factors: list[StrategyFactorInput] = Field(default_factory=list)


class StrategyConfigInput(_StrategyInputModel):
    id: str
    version: str
    universe_filters: list[StrategyUniverseFilterInput] = Field(default_factory=list)
    sub_strategies: dict[str, StrategyBranchInput]
    routes: dict[str, str]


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
