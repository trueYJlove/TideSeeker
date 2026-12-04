"""Annualized return volatility and trailing peak-to-trough drawdown."""

from functools import cache
from math import sqrt

import polars as pl

from quant_engine.factors.base import ASSET, BaseFactor, FactorMeta


@cache
def _drawdown(size: int) -> pl.Expr:
    if size == 1:
        return pl.lit(0.0)
    right = size // 2
    left = size - right
    price = pl.col("adj_close")
    # A peak-to-trough pair is entirely in either half or crosses their boundary.
    across = 1 - price.rolling_min(right) / price.rolling_max(left).shift(right)
    return pl.max_horizontal(_drawdown(left).shift(right), _drawdown(right), across)


def factors() -> tuple[BaseFactor, ...]:
    price = pl.col("adj_close")
    returns = price / price.shift(1) - 1
    drawdown = (
        pl.when(price.rolling_min(60).is_not_null()).then(_drawdown(60)).over(ASSET)
    )
    return (
        BaseFactor(
            FactorMeta("vol_20d", 21, "asc"),
            (returns.rolling_std(20, ddof=1) * sqrt(252)).over(ASSET),
        ),
        BaseFactor(
            FactorMeta("downside_vol_20d", 21, "asc"),
            (
                returns.clip(upper_bound=0).pow(2).rolling_mean(20).sqrt() * sqrt(252)
            ).over(ASSET),
        ),
        BaseFactor(FactorMeta("max_dd_60d", 60, "asc"), drawdown),
    )
