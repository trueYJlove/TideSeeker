"""Strictly-causal market volatility and risk-exposure overlay schedules."""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import date
from functools import lru_cache
from math import isfinite
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import polars as pl

from quant_engine.data.store import SnapshotReader

if TYPE_CHECKING:
    from quant_engine.strategy.schema import ExposureOverlay


class _BranchLimitSpec(Protocol):
    @property
    def top_k(self) -> int: ...
    @property
    def sell_rank_buffer(self) -> int | None: ...
    @property
    def max_position_weight(self) -> float | None: ...

_VOL_WINDOW = 20
_ANNUALIZATION_SQRT = math.sqrt(252.0)
_RET_CLIP = 0.22
_FALLBACK_VOL = 0.18
_VOL_FLOOR = 0.04
_PROP_MIN_ACTIVE_EXP = 0.05

MARKET_VOL_SCHEMA = pl.Schema(
    {
        "trade_date": pl.Date,
        "ew_vol_20d": pl.Float64,
    }
)

_OVERLAY_OUTPUT_COLS = (
    "top_k",
    "sell_rank_buffer",
    "max_position_weight",
    "target_exposure",
    "exposure_mode",
    "exposure_deadband",
    "market_vol_20d",
)


def _finite(value: object) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        parsed = float(value)
        return parsed if isfinite(parsed) else None
    return None


def compute_market_volatility(
    daily_bars: pl.DataFrame, trade_calendar: pl.DataFrame
) -> pl.DataFrame:
    """Compute strictly-causal 20-day annualized equal-weight market volatility."""
    if trade_calendar.is_empty():
        return pl.DataFrame(schema=MARKET_VOL_SCHEMA)

    calendar = (
        trade_calendar.select("trade_date")
        .drop_nulls()
        .unique()
        .sort("trade_date")
    )
    if daily_bars.is_empty():
        return calendar.with_columns(
            ew_vol_20d=pl.lit(None, dtype=pl.Float64)
        ).select(MARKET_VOL_SCHEMA.names())

    active = daily_bars.filter(
        (~pl.col("is_suspended").fill_null(True))
        & pl.col("close").is_finite()
        & (pl.col("close") > 0)
        & pl.col("adj_factor").is_finite()
        & (pl.col("adj_factor") > 0)
    )
    if active.is_empty():
        return calendar.with_columns(
            ew_vol_20d=pl.lit(None, dtype=pl.Float64)
        ).select(MARKET_VOL_SCHEMA.names())

    if "pre_close" in active.columns:
        with_ret = active.select(
            "ts_code", "trade_date", "close", "pre_close"
        ).with_columns(
            ret=pl.when(
                pl.col("pre_close").is_finite() & (pl.col("pre_close") > 0)
            )
            .then(pl.col("close") / pl.col("pre_close") - 1.0)
            .otherwise(None)
        )
    else:
        with_ret = (
            active.select("ts_code", "trade_date", "close", "adj_factor")
            .sort(["ts_code", "trade_date"])
            .with_columns(adj_close=pl.col("close") * pl.col("adj_factor"))
            .with_columns(
                prev_close=pl.col("adj_close").shift(1).over("ts_code")
            )
            .with_columns(
                ret=pl.when(
                    pl.col("prev_close").is_finite() & (pl.col("prev_close") > 0)
                )
                .then(pl.col("adj_close") / pl.col("prev_close") - 1.0)
                .otherwise(None)
            )
        )

    ew_daily = (
        with_ret.group_by("trade_date")
        .agg(ew_ret=pl.col("ret").clip(-_RET_CLIP, _RET_CLIP).mean())
        .sort("trade_date")
    )
    return (
        calendar.join(ew_daily, on="trade_date", how="left", validate="1:1")
        .sort("trade_date")
        .with_columns(
            ew_vol_20d=(
                pl.col("ew_ret").rolling_std(_VOL_WINDOW) * _ANNUALIZATION_SQRT
            ).cast(pl.Float64)
        )
        .select(MARKET_VOL_SCHEMA.names())
    )


def _derive_market_volatility(read: SnapshotReader) -> pl.DataFrame:
    schema = read.scan("daily_bars").collect_schema()
    cols = ["ts_code", "trade_date", "close", "adj_factor", "is_suspended"]
    if "pre_close" in schema.names():
        cols.append("pre_close")
    daily_bars = read.scan("daily_bars").select(cols).collect()
    trade_calendar = read.scan("trade_calendar").select("trade_date").collect()
    return compute_market_volatility(daily_bars, trade_calendar)


@lru_cache(maxsize=4)
def _generation_market_volatility(directory: Path) -> pl.DataFrame:
    return _derive_market_volatility(SnapshotReader(directory))


def snapshot_market_volatility(
    read: SnapshotReader, *, end: date | None = None
) -> pl.DataFrame:
    """Return causal market volatility for a snapshot, cached per generation."""
    frame = (
        _generation_market_volatility(read.directory)
        if read.immutable
        else _derive_market_volatility(read)
    )
    if end is not None:
        return frame.filter(pl.col("trade_date") <= end)
    return frame


def build_branch_limits(
    state_frame: pl.DataFrame | None,
    state_col: str,
    route_map: Mapping[str, str],
    sub_strategies: Mapping[str, _BranchLimitSpec],
    *,
    fill_state: str | None = None,
) -> pl.DataFrame | None:
    """Build causal full-timeline branch limits for stateful exposure overlays."""
    if state_frame is None or state_frame.is_empty():
        return None
    if state_col not in state_frame.columns or "trade_date" not in state_frame.columns:
        return None
    route_rows = [
        (
            state,
            sub_strategies[branch].top_k,
            (
                sub_strategies[branch].sell_rank_buffer
                if sub_strategies[branch].sell_rank_buffer is not None
                else sub_strategies[branch].top_k
            ),
            sub_strategies[branch].max_position_weight,
        )
        for state, branch in route_map.items()
    ]
    route_table = pl.DataFrame(
        route_rows,
        schema={
            state_col: pl.String,
            "top_k": pl.Int32,
            "sell_rank_buffer": pl.Int32,
            "max_position_weight": pl.Float64,
        },
        orient="row",
    )
    frame = state_frame.select("trade_date", state_col)
    if fill_state is not None:
        frame = frame.with_columns(pl.col(state_col).fill_null(fill_state))
    limits = (
        frame.join(route_table, on=state_col, how="inner", validate="m:1")
        .select("trade_date", "top_k", "sell_rank_buffer", "max_position_weight")
        .sort("trade_date")
        .unique(subset=["trade_date"], keep="last", maintain_order=True)
    )
    return limits if not limits.is_empty() else None


def compute_exposure_schedule(
    overlay: ExposureOverlay,
    plans: pl.DataFrame,
    market_vol: pl.DataFrame,
    macro_regimes: pl.DataFrame | None,
    base_top_k: int,
    *,
    full_branch_limits: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Apply a strictly-causal exposure overlay onto daily route plans.

    For stateful ``vol_slot`` hysteresis, when ``full_branch_limits`` (covering
    the causal history prior to ``plans["trade_date"].min()``) is provided, the
    slot state machine is replayed across the full timeline and then joined back
    onto ``plans`` so results are invariant to backtest start date.
    """
    if plans.is_empty():
        return plans.with_columns(
            target_exposure=pl.lit(None, dtype=pl.Float64),
            exposure_mode=pl.lit(None, dtype=pl.String),
            exposure_deadband=pl.lit(None, dtype=pl.Float64),
            market_vol_20d=pl.lit(None, dtype=pl.Float64),
        )

    plan_cols = list(plans.columns)
    vol_frame = (
        market_vol.select("trade_date", "ew_vol_20d")
        .unique(subset=["trade_date"], keep="last", maintain_order=True)
        if not market_vol.is_empty()
        else pl.DataFrame(schema=MARKET_VOL_SCHEMA)
    )
    macro_frame = (
        macro_regimes.select("trade_date", "macro_regime").unique(
            subset=["trade_date"], keep="last", maintain_order=True
        )
        if macro_regimes is not None and not macro_regimes.is_empty()
        else pl.DataFrame(
            schema={"trade_date": pl.Date, "macro_regime": pl.String}
        )
    )

    if full_branch_limits is not None and not full_branch_limits.is_empty():
        timeline = full_branch_limits.select(
            "trade_date", "top_k", "sell_rank_buffer", "max_position_weight"
        ).sort("trade_date")
    else:
        timeline = plans.select(
            "trade_date", "top_k", "sell_rank_buffer", "max_position_weight"
        ).sort("trade_date")

    joined = (
        timeline.join(vol_frame, on="trade_date", how="left", validate="1:1")
        .join(macro_frame, on="trade_date", how="left", validate="1:1")
        .sort("trade_date")
    )

    cur_slots = base_top_k
    calm_streak = 0
    rows: list[tuple[object, ...]] = []

    for row in joined.iter_rows(named=True):
        day = row["trade_date"]
        row_top_k = int(row["top_k"]) if row["top_k"] is not None else 0
        row_buf = (
            int(row["sell_rank_buffer"])
            if row["sell_rank_buffer"] is not None
            else row_top_k
        )
        row_mw = _finite(row["max_position_weight"])
        vol_opt = _finite(row["ew_vol_20d"])
        v = vol_opt if vol_opt is not None else _FALLBACK_VOL
        macro = row["macro_regime"]
        is_bull = str(macro) == "MACRO_BULL" if macro is not None else False

        if overlay.mode == "vol_prop":
            raw_exp = min(
                1.0,
                max(overlay.min_exposure, overlay.target_vol / max(v, _VOL_FLOOR)),
            )
            if not is_bull:
                raw_exp = min(raw_exp, overlay.defensive_cap)
            eff_top_k = row_top_k if raw_exp > _PROP_MIN_ACTIVE_EXP else 0
            eff_buf = row_buf if eff_top_k > 0 else 0
            eff_mw = (raw_exp / eff_top_k) if eff_top_k > 0 else None
            target_exp = raw_exp
        else:
            raw_exp = min(1.0, overlay.target_vol / max(v, _VOL_FLOOR))
            vol_slots = max(
                overlay.min_slots,
                min(base_top_k, int(round(raw_exp * base_top_k))),
            )
            raw_slots = min(vol_slots, row_top_k)
            if raw_slots < cur_slots:
                cur_slots = raw_slots
                calm_streak = 0
            elif raw_slots > cur_slots:
                calm_streak += 1
                if calm_streak >= overlay.reentry_cooldown_days:
                    cur_slots = raw_slots
                    calm_streak = 0
            else:
                calm_streak = 0
            eff_top_k = cur_slots
            eff_buf = row_buf if eff_top_k > 0 else 0
            eff_mw = row_mw
            slot_weight = (
                row_mw
                if row_mw is not None
                else (1.0 / base_top_k if base_top_k > 0 else 0.0)
            )
            target_exp = min(1.0, eff_top_k * slot_weight)

        rows.append(
            (
                day,
                eff_top_k,
                eff_buf,
                eff_mw,
                target_exp,
                overlay.mode,
                overlay.deadband,
                vol_opt,
            )
        )

    schedule = pl.DataFrame(
        rows,
        schema={
            "trade_date": pl.Date,
            "top_k": pl.Int32,
            "sell_rank_buffer": pl.Int32,
            "max_position_weight": pl.Float64,
            "target_exposure": pl.Float64,
            "exposure_mode": pl.String,
            "exposure_deadband": pl.Float64,
            "market_vol_20d": pl.Float64,
        },
        orient="row",
    )

    base_cols = [c for c in plan_cols if c not in _OVERLAY_OUTPUT_COLS]
    result = plans.select(base_cols).join(
        schedule, on="trade_date", how="left", validate="1:1"
    )
    ordered = list(dict.fromkeys([*plan_cols, *_OVERLAY_OUTPUT_COLS]))
    return result.select(ordered)
