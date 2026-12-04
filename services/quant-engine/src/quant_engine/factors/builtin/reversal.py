"""Short-horizon return, moving-average bias, and range position."""

import polars as pl

from quant_engine.factors.base import ASSET, EPSILON, BaseFactor, FactorMeta


def factors() -> tuple[BaseFactor, ...]:
    price = pl.col("adj_close")
    high = pl.col("adj_high").rolling_max(20)
    low = pl.col("adj_low").rolling_min(20)
    average = price.rolling_mean(20)
    return (
        BaseFactor(
            FactorMeta("ret_5d", 6, "asc"), (price / price.shift(5) - 1).over(ASSET)
        ),
        BaseFactor(
            FactorMeta("bias_20d", 20, "asc"), ((price - average) / average).over(ASSET)
        ),
        BaseFactor(
            FactorMeta("price_pos_20d", 20, "asc"),
            ((price - low) / (high - low + EPSILON)).over(ASSET),
        ),
    )
