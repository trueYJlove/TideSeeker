"""Strict request models for the V0.2a local API."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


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
    strategy_id: str = Field(default="a_share_regime_v1", min_length=1, max_length=64)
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
    strategy_id: str = Field(min_length=1, max_length=64)
    start: date | None = None
    end: date | None = None
    groups: Literal[5, 10] = 5
    settings: PortfolioSettingsRequest | None = None
