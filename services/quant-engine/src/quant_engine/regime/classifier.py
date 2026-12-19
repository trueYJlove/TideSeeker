"""Replay the five market regimes and publish the daily classification."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from math import isfinite

import polars as pl

from quant_engine.data.store import ParquetStore
from quant_engine.regime.indicators import (
    INDEX_SHOCK,
    INDICATOR_COLUMNS,
    compute_indicators,
)


class MarketRegime(StrEnum):
    BULL_LARGE = "BULL_LARGE"
    BULL_SMALL = "BULL_SMALL"
    OSC_LARGE = "OSC_LARGE"
    OSC_SMALL = "OSC_SMALL"
    BEAR_RISK_OFF = "BEAR_RISK_OFF"


_BULL = (MarketRegime.BULL_LARGE, MarketRegime.BULL_SMALL)
_SMALL = (MarketRegime.BULL_SMALL, MarketRegime.OSC_SMALL)
_CONFIRM_DAYS = 3
_COOLDOWN_DAYS = 5
_STATE_COLUMNS = {
    "raw_regime": pl.String,
    "confirmed_regime": pl.String,
    "is_circuit_breaker": pl.Boolean,
    "days_in_regime": pl.Int32,
    "cooldown_remaining": pl.Int32,
}


@dataclass(frozen=True, slots=True)
class _Observation:
    breadth: float | None
    deviation: float | None
    slope: float | None
    spread: float | None
    volume: float | None
    panic: float | None
    index_shock: bool

    @property
    def breaker(self) -> bool:
        return self.index_shock or (
            self.panic is not None
            and self.panic >= 0.04
            and self.breadth is not None
            and self.breadth < 0.40
        )

    def raw_regime(self, prefer_small: bool) -> MarketRegime | None:
        breadth, deviation, slope, spread, volume = (
            self.breadth,
            self.deviation,
            self.slope,
            self.spread,
            self.volume,
        )
        if breadth is None or deviation is None or slope is None:
            return None
        if breadth < 0.32 and deviation < -0.02 and slope < 0:
            return MarketRegime.BEAR_RISK_OFF
        if spread is None or volume is None:
            return None
        if breadth >= 0.58 and deviation >= 0.01 and slope > 0 and volume >= 0.95:
            small = spread <= -0.025 or (spread < 0.025 and prefer_small)
            return MarketRegime.BULL_SMALL if small else MarketRegime.BULL_LARGE
        small = spread <= -0.015 or (spread < 0.015 and prefer_small)
        return (
            MarketRegime.OSC_SMALL
            if small and volume >= 0.85
            else MarketRegime.OSC_LARGE
        )

    def holds(self, current: MarketRegime, candidate: MarketRegime) -> bool:
        breadth, deviation, spread, volume = (
            self.breadth,
            self.deviation,
            self.spread,
            self.volume,
        )
        if current == MarketRegime.BEAR_RISK_OFF:
            return not (
                breadth is not None
                and breadth >= 0.42
                and deviation is not None
                and deviation >= 0
            )
        assert breadth is not None and deviation is not None
        assert spread is not None and volume is not None
        if current == MarketRegime.BULL_LARGE:
            return breadth >= 0.45 and deviation >= -0.01 and spread > -0.01
        if current == MarketRegime.BULL_SMALL:
            return breadth >= 0.45 and deviation >= -0.01 and spread < 0.01
        return (
            current == MarketRegime.OSC_SMALL
            and candidate == MarketRegime.OSC_LARGE
            and spread < 0.015
            and volume >= 0.75
        )


@dataclass(slots=True)
class _Replay:
    confirmed: MarketRegime | None = None
    pending: MarketRegime | None = None
    pending_days: int = 0
    days: int = 0
    cooldown: int = 0
    prefer_small: bool = False

    def _candidate(
        self, raw: MarketRegime | None, obs: _Observation
    ) -> MarketRegime | None:
        if raw is None or raw == self.confirmed:
            return self.confirmed
        if raw == MarketRegime.BEAR_RISK_OFF:
            return raw
        if self.cooldown and raw in _BULL:
            return self.confirmed
        current = self.confirmed
        if current is not None and obs.holds(current, raw):
            return current
        return raw

    def _commit(self, candidate: MarketRegime) -> None:
        if candidate != self.confirmed:
            self.days = 0
        self.confirmed = candidate
        if candidate != MarketRegime.BEAR_RISK_OFF:
            self.prefer_small = candidate in _SMALL
        self.pending = None
        self.pending_days = 0

    def advance(
        self, obs: _Observation
    ) -> tuple[str | None, str | None, bool, int, int]:
        breaker = obs.breaker
        raw: MarketRegime | None
        if breaker:
            raw = MarketRegime.BEAR_RISK_OFF
            self.cooldown = _COOLDOWN_DAYS
            self._commit(raw)
        else:
            raw = obs.raw_regime(self.prefer_small)
            candidate = self._candidate(raw, obs)
            if candidate is None or candidate == self.confirmed:
                self.pending = None
                self.pending_days = 0
            else:
                self.pending_days = (
                    self.pending_days + 1 if candidate == self.pending else 1
                )
                self.pending = candidate
                if self.confirmed is None or self.pending_days == _CONFIRM_DAYS:
                    self._commit(candidate)
            self.cooldown = max(0, self.cooldown - 1)
        if self.confirmed is not None:
            self.days += 1
        return (
            raw.value if raw is not None else None,
            self.confirmed.value if self.confirmed is not None else None,
            breaker,
            self.days,
            self.cooldown,
        )


def classify_market(observations: pl.DataFrame) -> pl.DataFrame:
    """Replay complete history in order before slicing to a reporting window."""
    ordered = observations.select("trade_date", *INDICATOR_COLUMNS, INDEX_SHOCK).sort(
        "trade_date"
    )
    if (
        ordered["trade_date"].null_count()
        or ordered["trade_date"].is_duplicated().any()
    ):
        raise ValueError("The classifier requires one observation per trading date")
    replay = _Replay()
    states = []
    for *values, index_shock in ordered.select(
        *INDICATOR_COLUMNS, INDEX_SHOCK
    ).iter_rows():
        breadth, deviation, slope, spread, volume, panic = (
            value if value is not None and isfinite(value) else None for value in values
        )
        states.append(
            replay.advance(
                _Observation(
                    breadth, deviation, slope, spread, volume, panic, bool(index_shock)
                )
            )
        )
    daily_states = pl.DataFrame(states, schema=_STATE_COLUMNS, orient="row")
    return (
        ordered.hstack(daily_states)
        .with_columns(pl.lit(None, dtype=pl.Float64).alias("confidence_score"))
        .select("trade_date", *_STATE_COLUMNS, "confidence_score", *INDICATOR_COLUMNS)
    )


_REGIME_BAR_COLUMNS = (
    "ts_code",
    "trade_date",
    "close",
    "pre_close",
    "adj_factor",
    "down_limit",
    "amount",
    "is_st",
    "is_suspended",
)


def build_market_regime(read: Callable[[str], pl.DataFrame]) -> pl.DataFrame:
    scan = getattr(read, "scan", None)
    if callable(scan):
        lazy = scan("daily_bars")
        schema = lazy.collect_schema()
        selected = [col for col in _REGIME_BAR_COLUMNS if col in schema]
        bars = lazy.select(selected).collect() if selected else lazy.collect()
    else:
        bars = read("daily_bars")
    observations = compute_indicators(
        bars, read("index_daily"), read("trade_calendar")
    )
    return classify_market(observations)


def snapshot_market_regime(read: Callable[[str], pl.DataFrame]) -> pl.DataFrame:
    daily = read("market_regime_daily")
    return build_market_regime(read) if daily.is_empty() else daily


def refresh_market_regime(store: ParquetStore) -> None:
    """Recompute the derived table from one locked workspace snapshot."""
    store.apply_updates(
        lambda read: [("market_regime_daily", build_market_regime(read), None)]
    )
