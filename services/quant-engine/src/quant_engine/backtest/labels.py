"""Build next-open entry flags and forward open-to-open research labels."""

from bisect import bisect_left
from collections.abc import Sequence
from datetime import date, timedelta

import polars as pl

from quant_engine.factors.base import KEY_COLUMNS

HORIZONS = (3, 5, 10, 20)
LIMIT_EPSILON = 1e-4
MARKET_COLUMNS = (
    *KEY_COLUMNS,
    "open",
    "close",
    "adj_factor",
    "volume",
    "is_suspended",
    "up_limit",
    "down_limit",
)


def warmup_start(start: date, lookback_days: int) -> date:
    """Allow the factor window and both indices' 60-session panic window."""
    return start - timedelta(days=2 * max(lookback_days, 60) + 30)


def prepare_quotes(bars: pl.DataFrame, sessions: Sequence[date]) -> pl.DataFrame:
    """Index narrow, chronologically ordered quote columns on the exchange calendar."""
    market = bars.select(MARKET_COLUMNS)
    if not sessions or market.is_empty():
        return market.clear().with_columns(
            pl.lit(None, dtype=pl.Int32).alias("_session")
        )
    calendar = pl.Series("trade_date", sessions, dtype=pl.Date)
    positions = calendar.search_sorted(market["trade_date"])
    matched = (
        calendar.gather(positions.clip(upper_bound=len(sessions) - 1))
        == market["trade_date"]
    )
    market = market.with_columns(positions.cast(pl.Int32).alias("_session"))
    if not matched.all() or matched.null_count():
        market = market.filter(matched)
    code, session = pl.col("ts_code"), pl.col("_session")
    within_asset = ((code == code.shift(1)) & (session < session.shift(1))).any()
    if not market["ts_code"].is_sorted() or market.select(within_asset).item():
        market = market.sort(["ts_code", "_session"])
    return market


def _label_quotes(market: pl.DataFrame) -> pl.DataFrame:
    opening, factor = pl.col("open"), pl.col("adj_factor")
    price = opening * factor
    usable = (opening > 0) & (factor > 0) & price.is_finite()
    trading = (~pl.col("is_suspended") & (pl.col("volume") > 0) & usable).fill_null(
        False
    )
    upper = pl.col("up_limit")
    return market.select(
        *KEY_COLUMNS,
        "_session",
        pl.when(usable).then(price).alias("_open"),
        (trading & upper.is_not_nan() & (upper > 0) & (opening < upper - LIMIT_EPSILON))
        .fill_null(False)
        .alias("_buy"),
        pl.when(trading).then(price).alias("_exit"),
    )


def _dense_labels(quotes: pl.DataFrame) -> pl.DataFrame:
    # A held suspension may extend the exit, but never moves the entry session.
    if quotes["_exit"].null_count():
        quotes = quotes.with_columns(pl.col("_exit").backward_fill().over("ts_code"))
    available = pl.col("_exit")
    return quotes.select(
        *KEY_COLUMNS,
        "_session",
        pl.col("_open").shift(-1).over("ts_code").alias("_entry_price"),
        pl.col("_buy")
        .shift(-1)
        .over("ts_code")
        .fill_null(False)
        .alias("entry_tradable"),
        *(
            available.shift(-(horizon + 1)).over("ts_code").alias(f"_exit_{horizon}")
            for horizon in HORIZONS
        ),
    )


def _sparse_labels(quotes: pl.DataFrame) -> pl.DataFrame:
    entry = quotes.select(
        "ts_code",
        pl.col("_session").alias("_target"),
        pl.col("_open").alias("_entry_price"),
        pl.col("_buy").alias("entry_tradable"),
    )
    result = (
        quotes.select(*KEY_COLUMNS, "_session")
        .with_columns((pl.col("_session") + 1).alias("_target"))
        .join(entry, on=["ts_code", "_target"], how="left", validate="1:1")
        .with_columns(pl.col("entry_tradable").fill_null(False))
        .sort(["ts_code", "_session"])
    )
    valid = quotes.filter(pl.col("_exit").is_not_null()).select(
        "ts_code", "_session", "_exit"
    )
    for horizon in HORIZONS:
        result = result.with_columns(
            (pl.col("_session") + horizon + 1).alias("_target")
        ).join_asof(
            valid.rename({"_session": "_target", "_exit": f"_exit_{horizon}"}),
            on="_target",
            by="ts_code",
            strategy="forward",
            check_sortedness=False,
        )
    return result.drop("_target")


def _delistings(
    market: pl.DataFrame,
    sessions: Sequence[date],
    stocks: pl.DataFrame | None,
) -> pl.DataFrame | None:
    if stocks is None:
        return None
    events = [
        (code, day, bisect_left(sessions, day))
        for code, day in stocks.select("ts_code", "delist_date")
        .drop_nulls()
        .iter_rows()
        if sessions and day <= sessions[-1]
    ]
    if not events:
        return None
    exits = pl.DataFrame(
        events,
        schema={"ts_code": pl.String, "delist_date": pl.Date, "_delist": pl.Int32},
        orient="row",
    )
    terminal = (
        market.select("ts_code", "trade_date", "is_suspended", "close", "adj_factor")
        .join(exits, on="ts_code", how="inner", validate="m:1", maintain_order="left")
        .filter(
            (pl.col("trade_date") < pl.col("delist_date")) & ~pl.col("is_suspended")
        )
        .with_columns((pl.col("close") * pl.col("adj_factor")).alias("_settlement"))
        .filter(pl.col("_settlement").is_finite() & (pl.col("_settlement") > 0))
        .group_by("ts_code")
        .agg(pl.col("_settlement").last())
    )
    return exits.select("ts_code", "_delist").join(terminal, on="ts_code", how="left")


def build_labels(
    market: pl.DataFrame,
    sessions: Sequence[date],
    stocks: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Label an indexed quote panel, independently of the signal and simulator."""
    quotes = _label_quotes(market)
    delist = _delistings(market, sessions, stocks)
    if delist is not None:
        quotes = (
            quotes.join(
                delist.select("ts_code", "_delist"),
                on="ts_code",
                how="left",
                validate="m:1",
                maintain_order="left",
            )
            .with_columns(
                pl.when(
                    pl.col("_delist").is_null()
                    | (pl.col("_session") < pl.col("_delist"))
                )
                .then(pl.col("_exit"))
                .alias("_exit")
            )
            .drop("_delist")
        )
    gaps = quotes.select((pl.col("_session").diff().over("ts_code") != 1).any()).item()
    labeled = _sparse_labels(quotes) if gaps else _dense_labels(quotes)
    if delist is not None:
        labeled = labeled.join(delist, on="ts_code", how="left", maintain_order="left")
    returns = []
    for horizon in HORIZONS:
        exit_price = pl.col(f"_exit_{horizon}")
        if delist is not None:
            exit_price = (
                pl.when(
                    (pl.col("_delist") <= pl.col("_session") + horizon + 1)
                    | (pl.col("_delist").is_not_null() & exit_price.is_null())
                )
                .then(
                    pl.when(pl.col("_delist") > pl.col("_session") + 1).then(
                        pl.col("_settlement")
                    )
                )
                .otherwise(exit_price)
            )
        returns.append(
            (exit_price / pl.col("_entry_price") - 1).alias(f"return_{horizon}")
        )
    return labeled.select(*KEY_COLUMNS, "entry_tradable", *returns)
