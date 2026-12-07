"""Strict request models for the V0.2a S1 API."""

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
