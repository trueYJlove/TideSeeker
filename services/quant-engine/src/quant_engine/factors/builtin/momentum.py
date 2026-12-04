"""Momentum factors on back-adjusted prices."""

import polars as pl

from quant_engine.factors.base import ASSET, EPSILON, BaseFactor, FactorMeta


def _trend_r2_slope() -> pl.Expr:
    count = 60
    x_mean = (count - 1) / 2
    x_squared_deviations = count * (count**2 - 1) / 12

    # A per-stock row index gives the same slope as the relative index 0..59.
    x = pl.int_range(pl.len()).cast(pl.Float64)
    y = pl.col("adj_close").log()
    sum_y = y.rolling_sum(count)
    covariance = (x * y).rolling_sum(count) - (x - x_mean) * sum_y
    y_squared_deviations = (y * y).rolling_sum(count) - sum_y.pow(2) / count
    r2 = (covariance.pow(2) / (x_squared_deviations * y_squared_deviations)).clip(0, 1)
    slope = covariance / x_squared_deviations
    return (
        pl.when(sum_y.is_null())
        .then(None)
        .when(y_squared_deviations <= EPSILON)
        .then(0.0)
        .otherwise(slope * 252 * r2)
        .over(ASSET)
    )


def factors() -> tuple[BaseFactor, ...]:
    price = pl.col("adj_close")
    return (
        BaseFactor(
            FactorMeta("rps_20d", 21, "desc"), (price / price.shift(20) - 1).over(ASSET)
        ),
        BaseFactor(FactorMeta("trend_r2_slope_60d", 60, "desc"), _trend_r2_slope()),
        BaseFactor(
            FactorMeta("dist_high_60d", 60, "desc"),
            (price / pl.col("adj_high").rolling_max(60)).over(ASSET),
        ),
    )
