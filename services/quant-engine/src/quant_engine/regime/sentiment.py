"""Strictly-causal short-term sentiment overlay on top of the V0.1 5-state regime."""

from datetime import date
from enum import StrEnum
from functools import lru_cache
from math import isfinite
from pathlib import Path

import polars as pl

from quant_engine.data.store import SnapshotReader
from quant_engine.regime.classifier import snapshot_market_regime

_LIMIT_EPSILON = 1e-4
_PRICE_EPSILON = 1e-9
_CONFIRM_DAYS = 2
_PANIC_COOLDOWN_DAYS = 2
_REBOUND_HOLD_DAYS = 3

SHORT_TERM_SENTIMENT_SCHEMA = pl.Schema(
    {
        "trade_date": pl.Date,
        "short_term_state": pl.String,
        "is_panic_veto": pl.Boolean,
        "is_osc_sentiment_active": pl.Boolean,
        "is_bear_pulse_active": pl.Boolean,
        "limit_up_count": pl.Int32,
        "limit_down_count": pl.Int32,
        "limit_up_ratio": pl.Float64,
        "limit_down_ratio": pl.Float64,
        "limit_up_down_ratio": pl.Float64,
        "prev_limit_up_premium": pl.Float64,
        "prev_limit_up_win_rate": pl.Float64,
        "up_stock_ratio": pl.Float64,
        "breadth_ma5": pl.Float64,
        "mkt_amt_ratio": pl.Float64,
        "panic_drop_ratio": pl.Float64,
    }
)


class ShortTermState(StrEnum):
    ST_BULL_ACTIVE = "ST_BULL_ACTIVE"
    ST_OSC_ACTIVE = "ST_OSC_ACTIVE"
    ST_BEAR_REBOUND = "ST_BEAR_REBOUND"
    ST_CASH_DEFENSE = "ST_CASH_DEFENSE"


def suggested_position_guidance(state: str | None) -> tuple[int, float, float]:
    """Return (max_positions, max_single_weight, max_total_exposure)."""
    if state == ShortTermState.ST_BULL_ACTIVE.value:
        return (3, 0.3334, 1.0)
    if state == ShortTermState.ST_OSC_ACTIVE.value:
        return (2, 0.3334, 0.6668)
    if state == ShortTermState.ST_BEAR_REBOUND.value:
        return (2, 0.25, 0.5)
    return (0, 0.0, 0.0)


def _finite(value: object) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        parsed = float(value)
        return parsed if isfinite(parsed) else None
    return None


def _compute_daily_sentiment_metrics(daily_bars: pl.DataFrame) -> pl.DataFrame:
    empty_schema = {
        "trade_date": pl.Date,
        "limit_up_count": pl.Int32,
        "limit_down_count": pl.Int32,
        "limit_up_ratio": pl.Float64,
        "limit_down_ratio": pl.Float64,
        "limit_up_down_ratio": pl.Float64,
        "prev_limit_up_premium": pl.Float64,
        "prev_limit_up_win_rate": pl.Float64,
        "up_stock_ratio": pl.Float64,
        "breadth_ma5": pl.Float64,
        "panic_drop_ratio": pl.Float64,
        "market_amount": pl.Float64,
        "ew_ret": pl.Float64,
    }
    if daily_bars.is_empty():
        return pl.DataFrame(schema=empty_schema)

    schema = daily_bars.schema
    optional_cols = []
    for name in ("pre_close", "up_limit", "down_limit", "amount"):
        if name in schema:
            optional_cols.append(pl.col(name).cast(pl.Float64))
        else:
            optional_cols.append(pl.lit(None, dtype=pl.Float64).alias(name))
    is_st_expr = (
        pl.col("is_st").fill_null(True)
        if "is_st" in schema
        else pl.lit(False)
    )

    active = (
        daily_bars.filter(
            (~pl.col("is_suspended").fill_null(True))
            & pl.col("close").is_finite()
            & (pl.col("close") > 0)
            & pl.col("adj_factor").is_finite()
            & (pl.col("adj_factor") > 0)
        )
        .select(
            "ts_code",
            "trade_date",
            pl.col("close").cast(pl.Float64),
            pl.col("adj_factor").cast(pl.Float64),
            is_st_expr.alias("is_st"),
            *optional_cols,
        )
        .sort(["ts_code", "trade_date"])
        .with_columns(
            adj_close=pl.col("close") * pl.col("adj_factor"),
            is_limit_up=(
                pl.col("up_limit").is_finite()
                & (pl.col("up_limit") > 0)
                & (pl.col("close") >= pl.col("up_limit") - _LIMIT_EPSILON)
            ).fill_null(False),
            is_limit_down=(
                pl.col("down_limit").is_finite()
                & (pl.col("down_limit") > 0)
                & (pl.col("close") <= pl.col("down_limit") + _LIMIT_EPSILON)
            ).fill_null(False),
        )
        .with_columns(
            prev_adj_close=pl.col("adj_close").shift(1).over("ts_code"),
            was_limit_up_prev=pl.col("is_limit_up")
            .shift(1)
            .over("ts_code")
            .fill_null(False),
            ma5=pl.col("adj_close").rolling_mean(5).over("ts_code"),
        )
        .with_columns(
            daily_ret=pl.when(
                pl.col("prev_adj_close").is_finite() & (pl.col("prev_adj_close") > 0)
            )
            .then(pl.col("adj_close") / pl.col("prev_adj_close") - 1.0)
            .otherwise(None),
        )
        .filter(~pl.col("is_st"))
    )
    if active.is_empty():
        return pl.DataFrame(schema=empty_schema)

    dropped = (
        pl.col("pre_close").is_finite()
        & (pl.col("pre_close") > 0)
        & (pl.col("close") <= pl.col("pre_close") * 0.93 + _PRICE_EPSILON)
    ).fill_null(False)

    return (
        active.group_by("trade_date")
        .agg(
            pl.len().alias("_active_count"),
            pl.col("is_limit_up").sum().cast(pl.Int32).alias("limit_up_count"),
            pl.col("is_limit_down").sum().cast(pl.Int32).alias("limit_down_count"),
            pl.col("daily_ret")
            .filter(pl.col("was_limit_up_prev") & pl.col("daily_ret").is_finite())
            .mean()
            .cast(pl.Float64)
            .alias("prev_limit_up_premium"),
            (pl.col("daily_ret") > 0)
            .filter(pl.col("was_limit_up_prev") & pl.col("daily_ret").is_finite())
            .mean()
            .cast(pl.Float64)
            .alias("prev_limit_up_win_rate"),
            (pl.col("daily_ret") > 0)
            .filter(pl.col("daily_ret").is_finite())
            .mean()
            .cast(pl.Float64)
            .alias("up_stock_ratio"),
            (pl.col("adj_close") > pl.col("ma5"))
            .filter(pl.col("ma5").is_not_null())
            .mean()
            .cast(pl.Float64)
            .alias("breadth_ma5"),
            (pl.col("is_limit_down") | dropped)
            .mean()
            .cast(pl.Float64)
            .alias("panic_drop_ratio"),
            pl.when(pl.col("amount").count() > 0)
            .then(pl.col("amount").sum())
            .cast(pl.Float64)
            .alias("market_amount"),
            pl.col("daily_ret")
            .filter(pl.col("daily_ret").is_finite())
            .mean()
            .cast(pl.Float64)
            .alias("ew_ret"),
        )
        .with_columns(
            limit_up_ratio=pl.when(pl.col("_active_count") > 0)
            .then(pl.col("limit_up_count").cast(pl.Float64) / pl.col("_active_count"))
            .otherwise(None),
            limit_down_ratio=pl.when(pl.col("_active_count") > 0)
            .then(pl.col("limit_down_count").cast(pl.Float64) / pl.col("_active_count"))
            .otherwise(None),
            limit_up_down_ratio=pl.col("limit_up_count").cast(pl.Float64)
            / pl.when(pl.col("limit_down_count") > 0)
            .then(pl.col("limit_down_count").cast(pl.Float64))
            .otherwise(1.0),
        )
        .drop("_active_count")
    )


def compute_short_term_sentiment(
    daily_bars: pl.DataFrame,
    regimes: pl.DataFrame,
    trade_calendar: pl.DataFrame,
) -> pl.DataFrame:
    """Compute strictly-causal daily short-term sentiment overlay series."""
    if trade_calendar.is_empty():
        return pl.DataFrame(schema=SHORT_TERM_SENTIMENT_SCHEMA)

    calendar = (
        trade_calendar.select("trade_date")
        .drop_nulls()
        .unique()
        .sort("trade_date")
    )
    metrics = _compute_daily_sentiment_metrics(daily_bars)
    if regimes.is_empty():
        regime_panel = pl.DataFrame(
            schema={
                "trade_date": pl.Date,
                "confirmed_regime": pl.String,
                "is_circuit_breaker": pl.Boolean,
            }
        )
    else:
        breaker_col = (
            pl.col("is_circuit_breaker").fill_null(False)
            if "is_circuit_breaker" in regimes.columns
            else pl.lit(False)
        )
        regime_panel = (
            regimes.select(
                "trade_date",
                "confirmed_regime",
                breaker_col.alias("is_circuit_breaker"),
            )
            .sort("trade_date")
            .unique(subset=["trade_date"], keep="last", maintain_order=True)
        )

    joined = (
        calendar.join(metrics, on="trade_date", how="left", validate="1:1")
        .join(regime_panel, on="trade_date", how="left", validate="1:1")
        .sort("trade_date")
        .with_columns(
            _prev_med_amt=pl.col("market_amount")
            .shift(1)
            .rolling_median(20)
            .cast(pl.Float64),
            _ew_nav=(1.0 + pl.col("ew_ret").fill_null(0.0)).cum_prod(),
        )
        .with_columns(
            mkt_amt_ratio=pl.when(
                pl.col("_prev_med_amt").is_finite()
                & (pl.col("_prev_med_amt") > 0)
                & pl.col("market_amount").is_finite()
            )
            .then(pl.col("market_amount") / pl.col("_prev_med_amt"))
            .otherwise(None),
            _ew_ma20=pl.col("_ew_nav").rolling_mean(20),
            _ew_ma60=pl.col("_ew_nav").rolling_mean(60),
            _ew_ma120=pl.col("_ew_nav").rolling_mean(120),
        )
        .drop("_prev_med_amt", "market_amount", "ew_ret")
    )

    prev_state: str | None = None
    pending_state: str | None = None
    pending_streak = 0
    panic_cooldown = 0
    rebound_hold = 0
    rows: list[tuple[object, ...]] = []
    for row in joined.iter_rows(named=True):
        confirmed_raw = row.get("confirmed_regime")
        confirmed = str(confirmed_raw) if confirmed_raw is not None else None
        breaker = bool(row.get("is_circuit_breaker") or False)
        lu_raw = row.get("limit_up_count")
        ld_raw = row.get("limit_down_count")
        lu = int(lu_raw) if lu_raw is not None else 0
        ld = int(ld_raw) if ld_raw is not None else 0
        lu_ratio = _finite(row.get("limit_up_ratio"))
        ld_ratio = _finite(row.get("limit_down_ratio"))
        lud_ratio = _finite(row.get("limit_up_down_ratio"))
        prev_prem = _finite(row.get("prev_limit_up_premium"))
        prev_win = _finite(row.get("prev_limit_up_win_rate"))
        up_ratio = _finite(row.get("up_stock_ratio"))
        brd5 = _finite(row.get("breadth_ma5"))
        amt_ratio = _finite(row.get("mkt_amt_ratio"))
        panic = _finite(row.get("panic_drop_ratio"))
        ew_nav = _finite(row.get("_ew_nav"))
        ew_ma20 = _finite(row.get("_ew_ma20"))
        ew_ma60 = _finite(row.get("_ew_ma60"))
        ew_ma120 = _finite(row.get("_ew_ma120"))

        is_bull_trend = (
            ew_nav > ew_ma60
            if (ew_nav is not None and ew_ma60 is not None)
            else (confirmed in ("BULL_LARGE", "BULL_SMALL"))
        )
        is_panic_veto = (panic is not None and panic >= 0.12) or (
            breaker and not is_bull_trend
        )
        is_osc_active = (
            not is_panic_veto
            and not is_bull_trend
            and ew_nav is not None
            and (
                (ew_ma20 is not None and ew_nav > ew_ma20)
                or (ew_ma120 is not None and ew_nav > ew_ma120)
            )
        )
        is_bear_pulse = not is_panic_veto and (
            (
                lu >= 1
                and lud_ratio is not None
                and lud_ratio >= 2.0
                and brd5 is not None
                and brd5 <= 0.38
                and up_ratio is not None
                and up_ratio >= 0.65
            )
            or (
                lu >= 25
                and lud_ratio is not None
                and lud_ratio >= 3.0
                and prev_prem is not None
                and prev_prem >= 0.015
                and up_ratio is not None
                and up_ratio >= 0.55
            )
        )

        if confirmed is None:
            st_state: str | None = None
        else:
            if is_panic_veto:
                raw_state = ShortTermState.ST_CASH_DEFENSE.value
            elif is_bull_trend:
                raw_state = ShortTermState.ST_BULL_ACTIVE.value
            elif is_osc_active:
                raw_state = ShortTermState.ST_OSC_ACTIVE.value
            elif is_bear_pulse:
                raw_state = ShortTermState.ST_BEAR_REBOUND.value
            else:
                raw_state = ShortTermState.ST_CASH_DEFENSE.value

            if is_panic_veto:
                st_state = ShortTermState.ST_CASH_DEFENSE.value
                panic_cooldown = _PANIC_COOLDOWN_DAYS
                rebound_hold = 0
                pending_state = None
                pending_streak = 0
            elif panic_cooldown > 0:
                panic_cooldown -= 1
                st_state = ShortTermState.ST_CASH_DEFENSE.value
                pending_state = None
                pending_streak = 0
            elif prev_state is None:
                st_state = raw_state
                if st_state == ShortTermState.ST_BEAR_REBOUND.value:
                    rebound_hold = _REBOUND_HOLD_DAYS
            elif raw_state == prev_state:
                st_state = prev_state
                pending_state = None
                pending_streak = 0
                if prev_state == ShortTermState.ST_BEAR_REBOUND.value:
                    rebound_hold = _REBOUND_HOLD_DAYS
            elif (
                prev_state == ShortTermState.ST_BEAR_REBOUND.value
                and raw_state == ShortTermState.ST_CASH_DEFENSE.value
            ):
                if rebound_hold > 1:
                    rebound_hold -= 1
                    st_state = prev_state
                else:
                    rebound_hold = 0
                    st_state = raw_state
                pending_state = None
                pending_streak = 0
            elif raw_state == ShortTermState.ST_BEAR_REBOUND.value:
                st_state = raw_state
                rebound_hold = _REBOUND_HOLD_DAYS
                pending_state = None
                pending_streak = 0
            else:
                pending_streak = pending_streak + 1 if raw_state == pending_state else 1
                pending_state = raw_state
                if pending_streak >= _CONFIRM_DAYS:
                    st_state = raw_state
                    rebound_hold = 0
                    pending_state = None
                    pending_streak = 0
                else:
                    st_state = prev_state
            prev_state = st_state

        rows.append(
            (
                row["trade_date"],
                st_state,
                is_panic_veto,
                is_osc_active,
                is_bear_pulse,
                lu,
                ld,
                lu_ratio,
                ld_ratio,
                lud_ratio,
                prev_prem,
                prev_win,
                up_ratio,
                brd5,
                amt_ratio,
                panic,
            )
        )

    return pl.DataFrame(rows, schema=SHORT_TERM_SENTIMENT_SCHEMA, orient="row")


def _derive_short_term_sentiment(read: SnapshotReader) -> pl.DataFrame:
    lazy_bars = read.scan("daily_bars")
    available = set(lazy_bars.collect_schema())
    wanted = [
        "ts_code",
        "trade_date",
        "close",
        "pre_close",
        "adj_factor",
        "up_limit",
        "down_limit",
        "amount",
        "is_st",
        "is_suspended",
    ]
    selected = [col for col in wanted if col in available]
    daily_bars = lazy_bars.select(selected).collect() if selected else pl.DataFrame()
    trade_calendar = read.scan("trade_calendar").select("trade_date").collect()
    regimes = snapshot_market_regime(read)
    return compute_short_term_sentiment(daily_bars, regimes, trade_calendar)


@lru_cache(maxsize=4)
def _generation_short_term_sentiment(directory: Path) -> pl.DataFrame:
    return _derive_short_term_sentiment(SnapshotReader(directory))


def snapshot_short_term_sentiment(
    read: SnapshotReader, *, end: date | None = None
) -> pl.DataFrame:
    """Return the causal short-term sentiment frame, cached per generation."""
    frame = (
        _generation_short_term_sentiment(read.directory)
        if read.immutable
        else _derive_short_term_sentiment(read)
    )
    if end is not None:
        return frame.filter(pl.col("trade_date") <= end)
    return frame
