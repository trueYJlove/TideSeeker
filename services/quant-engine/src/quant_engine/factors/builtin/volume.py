"""Trading amount and turnover factors."""

import polars as pl

from quant_engine.factors.base import ASSET, EPSILON, BaseFactor, FactorMeta


def factors() -> tuple[BaseFactor, ...]:
    amount = pl.col("amount")
    price = pl.col("adj_close")
    previous = price.shift(1)
    up_amount = (
        pl.when(price.is_null() | previous.is_null())
        .then(None)
        .when(price > previous)
        .then(amount)
        .otherwise(0.0)
    )
    implied_mv = (
        pl.when(pl.col("circ_mv").is_finite() & (pl.col("circ_mv") > 0))
        .then(pl.col("circ_mv"))
        .when(
            amount.is_finite()
            & (amount > 0)
            & pl.col("turnover_rate").is_finite()
            & (pl.col("turnover_rate") > 0.01)
        )
        .then(amount / (pl.col("turnover_rate") / 100.0))
    )
    return (
        BaseFactor(
            FactorMeta("vol_ratio_5_20", 20, None),
            (amount.rolling_mean(5) / (amount.rolling_mean(20) + EPSILON)).over(ASSET),
        ),
        BaseFactor(
            FactorMeta("turnover_20d", 20, None),
            pl.col("turnover_rate").rolling_mean(20).over(ASSET),
        ),
        BaseFactor(
            FactorMeta("up_vol_ratio_20d", 21, "desc"),
            (up_amount.rolling_sum(20) / (amount.rolling_sum(20) + EPSILON)).over(
                ASSET
            ),
        ),
        BaseFactor(
            FactorMeta("implied_circ_mv_20d", 20, "asc"),
            implied_mv.rolling_median(20).over(ASSET),
        ),
    )
