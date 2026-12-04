"""Causal, vectorized market breadth, trend, style, volume, and panic indicators."""

import polars as pl

INDICATOR_COLUMNS = (
    "breadth_ma20",
    "comp_idx_dev",
    "comp_ma20_slope",
    "style_spread_20d",
    "mkt_amt_ratio",
    "panic_drop_ratio",
)
INDEX_SHOCK = "index_shock"
_INDICES = ("000300.SH", "000852.SH")
_PRICE_EPSILON = 1e-9


def _session_axis(
    bars: pl.DataFrame,
    indices: pl.DataFrame,
    calendar: pl.DataFrame | None,
) -> pl.DataFrame:
    observed = pl.concat([bars.select("trade_date"), indices.select("trade_date")])
    if observed.is_empty():
        return observed
    if calendar is not None:
        start, end = observed.select(
            pl.col("trade_date").min().alias("start"),
            pl.col("trade_date").max().alias("end"),
        ).row(0)
        sessions = calendar.select("trade_date").filter(
            pl.col("trade_date").is_between(start, end)
        )
        observed = pl.concat([observed, sessions])
    return observed.unique().sort("trade_date")


def _stock_observations(bars: pl.DataFrame) -> pl.DataFrame:
    close, previous = pl.col("close"), pl.col("pre_close")
    adjusted = close * pl.col("adj_factor")
    limit = pl.col("down_limit")
    valid_close = close.is_finite() & (close > 0)
    hit_limit = (limit > 0) & (close <= limit + _PRICE_EPSILON)
    dropped = (previous > 0) & (close <= previous * 0.93 + _PRICE_EPSILON)
    return (
        bars.lazy()
        .filter(~pl.col("is_suspended"))
        .sort(["ts_code", "trade_date"])
        .with_columns(
            pl.when(adjusted.is_finite() & (adjusted > 0))
            .then(adjusted)
            .alias("adjusted"),
        )
        .with_columns(pl.col("adjusted").rolling_mean(20).over("ts_code").alias("ma20"))
        .filter(~pl.col("is_st"))
        .group_by("trade_date")
        .agg(
            (pl.col("adjusted") > pl.col("ma20")).mean().alias("breadth_ma20"),
            (valid_close & (hit_limit | dropped))
            .fill_null(False)
            .mean()
            .alias("panic_drop_ratio"),
            pl.when(pl.col("amount").count() > 0)
            .then(pl.col("amount").sum())
            .alias("market_amount"),
        )
        .collect()
    )


def _index_observations(
    sessions: pl.DataFrame,
    indices: pl.DataFrame,
    code: str,
    prefix: str,
) -> pl.DataFrame:
    closes = indices.filter(pl.col("index_code") == code).select("trade_date", "close")
    close, ma20 = pl.col("close"), pl.col("ma20")
    return (
        sessions.join(
            closes, on="trade_date", how="left", validate="1:1", maintain_order="left"
        )
        .with_columns(
            pl.when(close.is_finite() & (close > 0)).then(close).alias("close")
        )
        .with_columns(
            close.rolling_mean(20).alias("ma20"), close.rolling_mean(60).alias("ma60")
        )
        .select(
            ((close - ma20) / ma20).alias(f"{prefix}_deviation"),
            (ma20 / ma20.shift(5) - 1).alias(f"{prefix}_slope"),
            (close / close.shift(20) - 1).alias(f"{prefix}_return"),
            (
                (close <= close.shift(1) * 0.975 + _PRICE_EPSILON)
                & (close < pl.col("ma60"))
            )
            .fill_null(False)
            .alias(f"{prefix}_shock"),
        )
    )


def compute_indicators(
    daily_bars: pl.DataFrame,
    index_daily: pl.DataFrame,
    calendar: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Compute the six indicators and the index fast-path signal, by trading session.

    Supply history before the requested output window and slice after computation.
    Calendar-only dates are included within the observed period, so a missing bar
    does not turn a market or index window into one over nonconsecutive sessions.
    """
    indices = index_daily.filter(pl.col("index_code").is_in(_INDICES))
    sessions = _session_axis(daily_bars, indices, calendar)
    stocks = _stock_observations(daily_bars)
    large = _index_observations(sessions, indices, _INDICES[0], "large")
    small = _index_observations(sessions, indices, _INDICES[1], "small")
    amount = pl.col("market_amount")
    previous_median = amount.shift(1).rolling_median(20)
    return (
        sessions.join(stocks, on="trade_date", how="left", maintain_order="left")
        .hstack(large)
        .hstack(small)
        .with_columns(
            ((pl.col("large_deviation") + pl.col("small_deviation")) / 2).alias(
                "comp_idx_dev"
            ),
            ((pl.col("large_slope") + pl.col("small_slope")) / 2).alias(
                "comp_ma20_slope"
            ),
            (pl.col("large_return") - pl.col("small_return")).alias("style_spread_20d"),
            pl.when(previous_median > 0)
            .then(amount / previous_median)
            .alias("mkt_amt_ratio"),
            (pl.col("large_shock") | pl.col("small_shock")).alias(INDEX_SHOCK),
        )
        .select("trade_date", *INDICATOR_COLUMNS, INDEX_SHOCK)
    )
