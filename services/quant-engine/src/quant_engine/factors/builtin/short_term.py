"""Short-horizon momentum, volume, liquidity stability, and OHLCV structure factors."""

import polars as pl

from quant_engine.factors.base import ASSET, EPSILON, BaseFactor, FactorMeta

_LIMIT_EPSILON = 1e-4


def factors() -> tuple[BaseFactor, ...]:
    price = pl.col("adj_close")
    adj_open = pl.col("adj_open")
    amount = pl.col("amount")
    high = pl.col("adj_high")
    low = pl.col("adj_low")
    prev_close = price.shift(1).over(ASSET)
    is_limit_up = (
        pl.when(
            pl.col("up_limit").is_finite()
            & (pl.col("up_limit") > 0)
            & pl.col("close").is_finite()
            & (pl.col("close") >= pl.col("up_limit") - _LIMIT_EPSILON)
        )
        .then(1.0)
        .otherwise(0.0)
    )
    intraday_pos = ((price - low) / (high - low + EPSILON)).clip(0.0, 1.0)
    amp = (high - low) / (prev_close + EPSILON)
    ret_ov = pl.when(
        prev_close.is_finite()
        & (prev_close > 0)
        & adj_open.is_finite()
        & (adj_open > 0)
    ).then(adj_open / prev_close - 1.0)
    ret_id = pl.when(
        adj_open.is_finite()
        & (adj_open > 0)
        & price.is_finite()
        & (price > 0)
    ).then(price / adj_open - 1.0)
    adj_volume = pl.when(
        pl.col("volume").is_finite()
        & (pl.col("volume") >= 0)
        & pl.col("adj_factor").is_finite()
        & (pl.col("adj_factor") > 0)
    ).then(pl.col("volume") / pl.col("adj_factor"))
    raw_corr = pl.rolling_corr(price, adj_volume, window_size=10).over(ASSET)
    corr_pv = pl.when(raw_corr.is_nan()).then(0.0).otherwise(raw_corr)
    return (
        BaseFactor(
            FactorMeta("ret_3d", 4, None),
            (price / price.shift(3) - 1).over(ASSET),
        ),
        BaseFactor(
            FactorMeta("vol_ratio_3_20", 20, "desc"),
            (amount.rolling_mean(3) / (amount.rolling_mean(20) + EPSILON)).over(ASSET),
        ),
        BaseFactor(
            FactorMeta("limit_up_count_10d", 10, "desc"),
            is_limit_up.rolling_sum(10).over(ASSET),
        ),
        BaseFactor(
            FactorMeta("intraday_strength_5d", 5, "desc"),
            intraday_pos.rolling_mean(5).over(ASSET),
        ),
        BaseFactor(
            FactorMeta("turnover_std_10d", 10, "asc"),
            pl.col("turnover_rate").rolling_std(10).over(ASSET),
        ),
        BaseFactor(
            FactorMeta("amp_5d", 6, "asc"),
            amp.rolling_mean(5).over(ASSET),
        ),
        BaseFactor(
            FactorMeta("ov_minus_id_10d", 11, "desc"),
            (ret_ov - ret_id).rolling_sum(10).over(ASSET),
        ),
        BaseFactor(
            FactorMeta("corr_pv_10d", 10, "asc"),
            corr_pv,
        ),
        BaseFactor(
            FactorMeta("turnover_5d", 5, "asc"),
            pl.col("turnover_rate").rolling_mean(5).over(ASSET),
        ),
        BaseFactor(
            FactorMeta("log_price", 1, "asc"),
            pl.when(pl.col("close").is_finite() & (pl.col("close") > 0))
            .then(pl.col("close").log())
            .otherwise(None),
        ),
    )
