"""Strictly-causal slow macro-trend regime (MA120 + breadth + thrust unlock)."""

from datetime import date
from enum import StrEnum
from functools import lru_cache
from math import isfinite
from pathlib import Path

import polars as pl

from quant_engine.data.store import SnapshotReader

_PRIMARY_INDEX = "000985.CSI"
_FALLBACK_INDEX = "000300.SH"
_MA_SLOW = 120
_BRD_SHORT = 20
_BRD_SLOW = 60
_BRD_SLOW_THRESHOLD = 0.45
_THRUST_BRD20 = 0.85
_THRUST_AMT_RATIO = 1.05
_CONFIRM_DAYS = 5

MACRO_REGIME_SCHEMA = pl.Schema(
    {
        "trade_date": pl.Date,
        "raw_macro_regime": pl.String,
        "macro_regime": pl.String,
        "brd20": pl.Float64,
        "brd60": pl.Float64,
        "amt_ratio": pl.Float64,
    }
)


class MacroRegime(StrEnum):
    MACRO_BULL = "MACRO_BULL"
    MACRO_DEFENSIVE = "MACRO_DEFENSIVE"


def _finite(value: object) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        parsed = float(value)
        return parsed if isfinite(parsed) else None
    return None


def _single_index_metrics(
    index_daily: pl.DataFrame, code: str, prefix: str
) -> pl.DataFrame:
    subset = index_daily.filter(pl.col("index_code") == code)
    if subset.is_empty():
        return pl.DataFrame(
            schema={
                "trade_date": pl.Date,
                f"{prefix}_close": pl.Float64,
                f"{prefix}_ma120": pl.Float64,
                f"{prefix}_amt_ratio": pl.Float64,
            }
        )
    return (
        subset.select("trade_date", "close", "amount")
        .sort("trade_date")
        .unique(subset=["trade_date"], keep="last", maintain_order=True)
        .with_columns(
            ma120=pl.col("close").rolling_mean(_MA_SLOW),
            amt20=pl.col("amount").rolling_mean(_BRD_SHORT),
            amt120=pl.col("amount").rolling_mean(_MA_SLOW),
        )
        .with_columns(
            amt_ratio=pl.when(
                pl.col("amt120").is_finite()
                & (pl.col("amt120") > 0)
                & pl.col("amt20").is_finite()
            )
            .then(pl.col("amt20") / pl.col("amt120"))
            .otherwise(None)
        )
        .select(
            "trade_date",
            pl.col("close").cast(pl.Float64).alias(f"{prefix}_close"),
            pl.col("ma120").cast(pl.Float64).alias(f"{prefix}_ma120"),
            pl.col("amt_ratio").cast(pl.Float64).alias(f"{prefix}_amt_ratio"),
        )
    )


def _select_benchmark_index(
    index_daily: pl.DataFrame, calendar: pl.DataFrame
) -> pl.DataFrame:
    if index_daily.is_empty():
        return calendar.select("trade_date").with_columns(
            close=pl.lit(None, dtype=pl.Float64),
            ma120=pl.lit(None, dtype=pl.Float64),
            amt_ratio=pl.lit(None, dtype=pl.Float64),
        )
    primary = _single_index_metrics(index_daily, _PRIMARY_INDEX, "_p")
    fallback = _single_index_metrics(index_daily, _FALLBACK_INDEX, "_f")
    # Choose the benchmark causally per session so a later-starting primary
    # index never retroactively alters earlier sessions.
    use_primary = pl.col("_p_close").is_finite() & pl.col("_p_ma120").is_finite()
    return (
        calendar.select("trade_date")
        .join(primary, on="trade_date", how="left", validate="1:1")
        .join(fallback, on="trade_date", how="left", validate="1:1")
        .with_columns(
            close=pl.when(use_primary)
            .then(pl.col("_p_close"))
            .otherwise(pl.coalesce(pl.col("_f_close"), pl.col("_p_close"))),
            ma120=pl.when(use_primary)
            .then(pl.col("_p_ma120"))
            .otherwise(pl.coalesce(pl.col("_f_ma120"), pl.col("_p_ma120"))),
            amt_ratio=pl.when(use_primary)
            .then(pl.col("_p_amt_ratio"))
            .otherwise(pl.coalesce(pl.col("_f_amt_ratio"), pl.col("_p_amt_ratio"))),
        )
        .select("trade_date", "close", "ma120", "amt_ratio")
    )


def _compute_breadth(daily_bars: pl.DataFrame) -> pl.DataFrame:
    if daily_bars.is_empty():
        return pl.DataFrame(
            schema={
                "trade_date": pl.Date,
                "brd20": pl.Float64,
                "brd60": pl.Float64,
            }
        )
    active = (
        daily_bars.filter(
            (~pl.col("is_suspended").fill_null(True))
            & pl.col("close").is_finite()
            & (pl.col("close") > 0)
            & pl.col("adj_factor").is_finite()
            & (pl.col("adj_factor") > 0)
        )
        .select("ts_code", "trade_date", "close", "adj_factor")
        .sort(["ts_code", "trade_date"])
        .with_columns(adj_close=pl.col("close") * pl.col("adj_factor"))
        .with_columns(
            ma20=pl.col("adj_close").rolling_mean(_BRD_SHORT).over("ts_code"),
            ma60=pl.col("adj_close").rolling_mean(_BRD_SLOW).over("ts_code"),
        )
    )
    if active.is_empty():
        return pl.DataFrame(
            schema={
                "trade_date": pl.Date,
                "brd20": pl.Float64,
                "brd60": pl.Float64,
            }
        )
    return active.group_by("trade_date").agg(
        brd20=(pl.col("adj_close") > pl.col("ma20"))
        .filter(pl.col("ma20").is_not_null())
        .mean()
        .cast(pl.Float64),
        brd60=(pl.col("adj_close") > pl.col("ma60"))
        .filter(pl.col("ma60").is_not_null())
        .mean()
        .cast(pl.Float64),
    )


def compute_macro_regime(
    index_daily: pl.DataFrame,
    daily_bars: pl.DataFrame,
    trade_calendar: pl.DataFrame,
) -> pl.DataFrame:
    """Compute causal slow macro regime series on the sorted trade calendar."""
    if trade_calendar.is_empty():
        return pl.DataFrame(schema=MACRO_REGIME_SCHEMA)

    calendar = (
        trade_calendar.select("trade_date")
        .drop_nulls()
        .unique()
        .sort("trade_date")
    )
    index_panel = _select_benchmark_index(index_daily, calendar)
    breadth_panel = _compute_breadth(daily_bars)
    joined = (
        calendar.join(index_panel, on="trade_date", how="left", validate="1:1")
        .join(breadth_panel, on="trade_date", how="left", validate="1:1")
        .sort("trade_date")
    )

    confirmed = MacroRegime.MACRO_DEFENSIVE
    pending: MacroRegime | None = None
    streak = 0
    rows: list[tuple[object, ...]] = []
    for row in joined.iter_rows(named=True):
        close = _finite(row.get("close"))
        ma120 = _finite(row.get("ma120"))
        b20_opt = _finite(row.get("brd20"))
        b60_opt = _finite(row.get("brd60"))
        ar_opt = _finite(row.get("amt_ratio"))

        b20 = b20_opt if b20_opt is not None else 0.0
        b60 = b60_opt if b60_opt is not None else 0.0
        ar = ar_opt if ar_opt is not None else 1.0
        above_ma120 = close is not None and ma120 is not None and close > ma120
        is_thrust = b20 >= _THRUST_BRD20 and ar >= _THRUST_AMT_RATIO
        is_bull = (above_ma120 and b60 >= _BRD_SLOW_THRESHOLD) or is_thrust
        raw = MacroRegime.MACRO_BULL if is_bull else MacroRegime.MACRO_DEFENSIVE

        if is_thrust and confirmed != MacroRegime.MACRO_BULL:
            confirmed = MacroRegime.MACRO_BULL
            pending = None
            streak = 0
        elif raw == confirmed:
            pending = None
            streak = 0
        else:
            streak = streak + 1 if raw == pending else 1
            pending = raw
            if streak >= _CONFIRM_DAYS:
                confirmed = raw
                pending = None
                streak = 0

        rows.append(
            (
                row["trade_date"],
                raw.value,
                confirmed.value,
                b20_opt,
                b60_opt,
                ar_opt,
            )
        )

    return pl.DataFrame(rows, schema=MACRO_REGIME_SCHEMA, orient="row")


def _derive_macro_regime(read: SnapshotReader) -> pl.DataFrame:
    index_daily = (
        read.scan("index_daily")
        .select("index_code", "trade_date", "close", "amount")
        .collect()
    )
    daily_bars = (
        read.scan("daily_bars")
        .select("ts_code", "trade_date", "close", "adj_factor", "is_suspended")
        .collect()
    )
    trade_calendar = read.scan("trade_calendar").select("trade_date").collect()
    return compute_macro_regime(index_daily, daily_bars, trade_calendar)


@lru_cache(maxsize=4)
def _generation_macro_regime(directory: Path) -> pl.DataFrame:
    return _derive_macro_regime(SnapshotReader(directory))


def snapshot_macro_regime(
    read: SnapshotReader, *, end: date | None = None
) -> pl.DataFrame:
    """Return the causal macro regime frame for a snapshot, cached per generation."""
    frame = (
        _generation_macro_regime(read.directory)
        if read.immutable
        else _derive_macro_regime(read)
    )
    if end is not None:
        return frame.filter(pl.col("trade_date") <= end)
    return frame
