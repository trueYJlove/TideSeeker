"""Explicit BaoStock corrections backed by a cited source, never a validation bypass."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from math import isclose, isfinite
from typing import Literal

from quant_engine.data.ashare_rules import (
    validate_adjustment_continuity,
    validate_stock_bar,
)
from quant_engine.data.base import Row, number, required_date
from quant_engine.data.sync_errors import MarketValidationError, ValidationCode


class RepairUnavailable(ValueError):
    """The original run cannot be repaired while preserving its checkpoints."""


@dataclass(frozen=True)
class TradeTotals:
    observed_volume: int
    observed_amount: float
    volume: int
    amount: float


@dataclass(frozen=True)
class MarketCorrection:
    ts_code: str
    trade_date: date
    kind: Literal["suspension", "ex_reference", "trade_totals"]
    previous_close: float
    reference_price: float
    source_url: str
    totals: TradeTotals | None = None


def _mismatch(entry: MarketCorrection) -> MarketValidationError:
    return MarketValidationError(
        ValidationCode.REPAIR_MISMATCH,
        "Correction evidence does not match the downloaded bars",
        trade_date=entry.trade_date,
        check="repair_evidence",
    )


def repair_suspensions(
    bars: list[Row],
    entries: Sequence[MarketCorrection],
) -> None:
    """Zero only stale quantities in a verified no-trade placeholder bar."""
    halts = {entry.trade_date: entry for entry in entries if entry.kind == "suspension"}
    previous: Row | None = None
    for row in bars:
        day = required_date(row["trade_date"])
        entry = halts.pop(day, None)
        if entry is not None:
            if not (
                previous is not None
                and row["is_suspended"]
                and row["amount"] == 0
                and row["volume"] == previous["volume"]
                and (number(row["volume"]) or 0) > 0
                and row["turnover_rate"] == previous["turnover_rate"]
                and entry.previous_close == entry.reference_price == previous["close"]
                and all(
                    row[key] == entry.reference_price
                    for key in (
                        "open",
                        "high",
                        "low",
                        "close",
                        "pre_close",
                    )
                )
            ):
                raise _mismatch(entry)
            row["volume"] = 0
            row["turnover_rate"] = 0
        elif not row["is_suspended"]:
            previous = row
    if halts:
        raise _mismatch(next(iter(halts.values())))


def repair_adjustments(
    bars: list[Row],
    entries: Sequence[MarketCorrection],
    source_events: frozenset[date] = frozenset(),
) -> float:
    """Correct only a documented event and the subsequent factor units."""
    actions = {
        entry.trade_date: entry for entry in entries if entry.kind == "ex_reference"
    }
    if not actions:
        return 1.0
    scale = 1.0
    previous: Row | None = None
    catch_up: tuple[date, float] | None = None
    for row in bars:
        day = required_date(row["trade_date"])
        entry = actions.pop(day, None)
        native = number(row["adj_factor"])
        if native is None or native <= 0:
            raise _mismatch(
                entry or next(e for e in entries if e.kind == "ex_reference")
            )
        if catch_up and (day - catch_up[0]).days > 10:
            catch_up = None
        if (
            catch_up
            and not entry
            and previous
            and not row["is_suspended"]
            and row["pre_close"] == previous["close"]
            and any(
                required_date(previous["trade_date"]) < event <= day
                for event in source_events
            )
            and isclose(
                native * catch_up[1],
                number(previous["adj_factor"]) or 0,
                rel_tol=0.0001,
            )
        ):
            # BaoStock sometimes records a proved event on the next session.
            # Do not apply it twice when its own factor catches up.
            scale = catch_up[1]
            catch_up = None
        row["adj_factor"] = native * scale
        if entry:
            if not (
                previous
                and not row["is_suspended"]
                and previous["close"] == entry.previous_close
                and row["pre_close"] == entry.reference_price
            ):
                raise _mismatch(entry)
            validate_stock_bar(previous)
            validate_stock_bar(row)
            prior_factor = number(previous.get("adj_factor"))
            if prior_factor is None or prior_factor <= 0:
                raise _mismatch(entry)
            factor = prior_factor * entry.previous_close / entry.reference_price
            if isclose(number(row["adj_factor"]) or 0, factor, rel_tol=0.0001):
                raise _mismatch(entry)  # Stale or unnecessary evidence.
            catch_up = day, scale
            scale = factor / native
            if not isfinite(scale) or not isfinite(factor) or scale <= 0:
                raise _mismatch(entry)
            row["adj_factor"] = factor
            validate_adjustment_continuity(previous, row)
        normalized = number(row["adj_factor"])
        if normalized is None or normalized <= 0:
            raise _mismatch(
                entry or next(e for e in entries if e.kind == "ex_reference")
            )
        if not row["is_suspended"]:
            previous = row
    if actions:
        raise _mismatch(next(iter(actions.values())))
    return 1.0 if isclose(scale, 1.0, rel_tol=1e-12) else scale


def repair_trade_totals(bars: list[Row], entries: Sequence[MarketCorrection]) -> None:
    """Use externally verified totals only for a proved inconsistency."""
    changes = {
        entry.trade_date: entry for entry in entries if entry.kind == "trade_totals"
    }
    if not changes:
        return
    previous: Row | None = None
    for row in bars:
        entry = changes.pop(required_date(row["trade_date"]), None)
        if entry is not None:
            totals = entry.totals
            if not (
                previous is not None
                and totals is not None
                and row["is_suspended"] is False
                and row["volume"] == totals.observed_volume
                and row["amount"] == totals.observed_amount
                and previous["close"] == entry.previous_close
                and row["pre_close"] == entry.reference_price
            ):
                raise _mismatch(entry)
            try:
                validate_stock_bar(row)
            except MarketValidationError as error:
                if error.code != ValidationCode.UNITS:
                    raise
            else:
                raise _mismatch(entry)
            corrected = dict(row, volume=totals.volume, amount=totals.amount)
            # No trade volume, price change, or suspension override by inference.
            validate_stock_bar(corrected)
            # A changed volume makes a provider turnover field unsupported.
            if totals.volume != totals.observed_volume:
                corrected["turnover_rate"] = None
            row.update(corrected)
        if not row["is_suspended"]:
            previous = row
    if changes:
        raise _mismatch(next(iter(changes.values())))
