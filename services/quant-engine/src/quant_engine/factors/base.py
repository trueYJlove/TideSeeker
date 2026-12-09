"""Factor metadata and the common Polars expression contract."""

import re
from dataclasses import dataclass
from typing import Literal

import polars as pl

Direction = Literal["asc", "desc"]
KEY_COLUMNS = ("ts_code", "trade_date")
ASSET = "ts_code"
EPSILON = 1e-12
FACTOR_ID_PATTERN = r"^[a-z][a-z0-9_]{2,47}$"


@dataclass(frozen=True, slots=True)
class FactorMeta:
    id: str
    lookback_days: int
    default_direction: Direction | None
    requires_fundamental: bool = False

    def __post_init__(self) -> None:
        if not re.fullmatch(FACTOR_ID_PATTERN, self.id):
            raise ValueError(f"Invalid factor ID: {self.id!r}")
        if type(self.lookback_days) is not int or self.lookback_days < 1:
            raise ValueError("lookback_days must be a positive integer")
        if self.default_direction not in ("asc", "desc", None):
            raise ValueError("default_direction must be asc, desc or null")
        if type(self.requires_fundamental) is not bool:
            raise ValueError("requires_fundamental must be a boolean")

    @property
    def raw_column(self) -> str:
        return f"raw_{self.id}"


@dataclass(frozen=True, slots=True)
class BaseFactor:
    meta: FactorMeta
    expression: pl.Expr

    def raw_expression(self) -> pl.Expr:
        return self.expression.cast(pl.Float64).alias(self.meta.raw_column)
