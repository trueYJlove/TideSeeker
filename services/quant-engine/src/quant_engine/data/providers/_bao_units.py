"""Causal reconciliation of corroborated BaoStock back-factor unit changes."""

import logging
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, timedelta
from math import isclose, isfinite

import polars as pl

from quant_engine.data.ashare_rules import (
    validate_adjustment_continuity,
    validate_stock_bar,
)
from quant_engine.data.base import DateRange, Row, number, required_date
from quant_engine.data.store import SnapshotReader
from quant_engine.data.sync_errors import MarketValidationError, ValidationCode

_RAW = ("open", "high", "low", "close", "pre_close", "volume", "amount")
_LOG = logging.getLogger(__name__)


def _reject(symbol: str, day: date) -> MarketValidationError:
    return MarketValidationError(
        ValidationCode.ADJUSTMENT,
        f"Unverified BaoStock units: {symbol} {day}",
        trade_date=day,
        check="adjustment",
    )


def _same_trade(old: Row, new: Row) -> bool:
    return (
        not old["is_suspended"]
        and not new["is_suspended"]
        and all(old[key] == new[key] for key in _RAW)
    )


def _resets(actions: list[Row]) -> dict[date, tuple[float, float]]:
    """Candidate only: unchanged forward factor, unique back-only event."""
    events = sorted(actions, key=lambda a: required_date(a["dividOperateDate"]))
    days = [required_date(a["dividOperateDate"]) for a in events]
    if len(days) != len(set(days)):
        return {}
    result: dict[date, tuple[float, float]] = {}
    for old, new in zip(events, events[1:], strict=False):
        before = number(old.get("backAdjustFactor"))
        after = number(new.get("backAdjustFactor"))
        forward = number(new.get("foreAdjustFactor"))
        if (
            before
            and after
            and before > 0
            and after > 0
            and before != after
            and forward
            and forward > 0
            and forward == number(old.get("foreAdjustFactor"))
        ):
            result[required_date(new["dividOperateDate"])] = (before, after)
    return result


def reconcile_ex_discontinuities(
    symbol: str,
    bars: list[Row],
    actions: list[Row],
    raw_natives: list[float],
    *,
    has_left_anchor: bool,
) -> None:
    """Reconcile late-dated, pre-first-action, or missing ex-rights BaoStock factors."""
    if not bars or not actions:
        return
    action_entries: list[tuple[date, float, float | None]] = []
    for action in actions:
        back = number(action.get("backAdjustFactor"))
        if back is None or back <= 0:
            continue
        fore = number(action.get("foreAdjustFactor"))
        action_entries.append((required_date(action["dividOperateDate"]), back, fore))
    if not action_entries:
        return
    action_entries.sort(key=lambda item: item[0])
    first_action_date, first_action_back, first_action_fore = action_entries[0]

    traded = [
        idx
        for idx, bar in enumerate(bars)
        if not bar["is_suspended"]
        and not (not bar["volume"] and not bar["amount"] and not bar["close"])
    ]
    for prev_idx, curr_idx in zip(traded, traded[1:], strict=False):
        prev = bars[prev_idx]
        curr = bars[curr_idx]
        try:
            validate_adjustment_continuity(prev, curr)
        except MarketValidationError:
            pass
        else:
            continue
        try:
            validate_stock_bar(prev)
            validate_stock_bar(curr)
        except MarketValidationError:
            continue
        prev_close = number(prev["close"])
        pre_close = number(curr["pre_close"])
        prev_factor = number(prev["adj_factor"])
        curr_factor = number(curr["adj_factor"])
        if (
            prev_close is None
            or prev_close <= 0
            or pre_close is None
            or pre_close <= 0
            or prev_factor is None
            or prev_factor <= 0
            or curr_factor is None
            or curr_factor <= 0
        ):
            continue
        price_ratio = pre_close / prev_close
        prev_day = required_date(prev["trade_date"])
        curr_day = required_date(curr["trade_date"])
        prev_native = raw_natives[prev_idx]
        curr_native = raw_natives[curr_idx]

        # Pattern A: Late-recorded ex-rights factor within 10 calendar days.
        if 0.20 <= price_ratio < 1.0 and isclose(
            curr_native, prev_native, rel_tol=1e-12
        ):
            expected_jump = prev_close / pre_close
            late_match: tuple[date, float] | None = None
            for action_day, action_back, _ in action_entries:
                if curr_day < action_day <= curr_day + timedelta(days=10) and isclose(
                    action_back / curr_native, expected_jump, rel_tol=0.01
                ):
                    late_match = (action_day, action_back)
                    break
            if late_match is not None:
                late_day, late_back = late_match
                ratio = late_back / curr_native
                for j in range(curr_idx, len(bars)):
                    if required_date(bars[j]["trade_date"]) >= late_day:
                        break
                    bars[j]["adj_factor"] = (
                        number(bars[j]["adj_factor"]) or 0.0
                    ) * ratio
                    raw_natives[j] = late_back
                _LOG.warning(
                    "BAOSTOCK_LATE_EX_FACTOR_ALIGNED %s %s -> %s ratio=%.6f",
                    symbol,
                    curr_day,
                    late_day,
                    ratio,
                )
                continue

        # Pattern B: Re-coded stock first-action jump from synthetic 1.0 placeholder.
        if (
            prev_day < first_action_date <= curr_day
            and first_action_fore is not None
            and 0 < first_action_fore <= 1.0
            and not has_left_anchor
            and (
                isclose(pre_close, prev_close, rel_tol=1e-12)
                or 0.20 <= price_ratio < 1.0
            )
        ):
            prefix_scale = (curr_factor * price_ratio) / prev_factor
            if isfinite(prefix_scale) and prefix_scale > 0:
                for j in range(0, curr_idx):
                    bars[j]["adj_factor"] = (
                        number(bars[j]["adj_factor"]) or 0.0
                    ) * prefix_scale
                _LOG.warning(
                    "BAOSTOCK_PRE_FIRST_FACTOR_ANCHORED %s %s scale=%.6f",
                    symbol,
                    curr_day,
                    prefix_scale,
                )
                continue

        # Pattern C: Pre-first-action ex-dividend / ex-rights on a re-coded stock
        # before BaoStock starts emitting query_adjust_factor records.
        if (
            curr_day < first_action_date
            and first_action_fore is not None
            and 0 < first_action_fore <= 1.0
            and first_action_back > 1.0
            and not has_left_anchor
            and 0.20 <= price_ratio < 1.0
            and isclose(curr_native, prev_native, rel_tol=1e-12)
        ):
            prefix_scale = (curr_factor * price_ratio) / prev_factor
            if isfinite(prefix_scale) and prefix_scale > 0:
                for j in range(0, curr_idx):
                    bars[j]["adj_factor"] = (
                        number(bars[j]["adj_factor"]) or 0.0
                    ) * prefix_scale
                _LOG.warning(
                    "BAOSTOCK_MISSING_EX_FACTOR_REPAIRED %s %s "
                    "prev_close=%.4f pre_close=%.4f",
                    symbol,
                    curr_day,
                    prev_close,
                    pre_close,
                )


@dataclass
class FactorContext:
    """Only the edges of the original immutable generation, pinned by sync."""

    preceding: dict[date, date] = field(default_factory=dict)
    start: date | None = None
    end: date | None = None
    following: date | None = None
    edges: dict[tuple[str, date], Row] = field(default_factory=dict)
    later: set[str] = field(default_factory=set)
    trusted: bool = False

    @classmethod
    def load(
        cls,
        read: SnapshotReader,
        window: DateRange,
        calendar: tuple[date, ...],
        *,
        trusted: bool,
    ) -> "FactorContext":
        sessions = [day for day in calendar if window.start <= day <= window.end]
        if not sessions:
            return cls()
        dates = dict(zip(calendar[1:], calendar, strict=False))
        first, last = sessions[0], sessions[-1]
        following = next((d for d in calendar if d > last), None)
        edge_days: set[date] = {first, last}
        if following is not None:
            edge_days.add(following)
        # A pending increment can follow a suspension, so keep the last
        # actual trade available in SDK warmup, not just yesterday's row.
        anchors = (
            read.scan("daily_bars", start=window.warmup_start, end=first)
            .filter(pl.col("trade_date") < first, ~pl.col("is_suspended"))
            .select("ts_code", "trade_date", "adj_factor", "is_suspended", *_RAW)
            .sort("trade_date")
            .group_by("ts_code")
            .tail(1)
            .collect()
        )
        edge_rows = (
            read.scan("daily_bars", start=min(edge_days), end=max(edge_days))
            .filter(pl.col("trade_date").is_in(list(edge_days)))
            .select("ts_code", "trade_date", "adj_factor", "is_suspended", *_RAW)
            .collect()
        )
        later = (
            read.scan("daily_bars", start=last)
            .filter(pl.col("trade_date") > last)
            .select(pl.col("ts_code").unique())
            .collect()
        )
        return cls(
            dates,
            first,
            last,
            following,
            {
                (r["ts_code"], r["trade_date"]): r
                for r in pl.concat([anchors, edge_rows]).iter_rows(named=True)
            },
            set(later["ts_code"]),
            trusted,
        )

    def _carry(
        self,
        symbol: str,
        bars: list[Row],
        resets: dict[date, tuple[float, float]],
    ) -> set[date]:
        """Identify already proved resets from an overlapping published trade."""
        if self.start is None:
            return set()
        for row in bars:
            day = required_date(row["trade_date"])
            if day > self.start:
                break
            if day == self.start and day in resets:
                continue
            old = self.edges.get((symbol, day))
            if not old or not _same_trade(old, row):
                continue
            native = number(row["adj_factor"])
            published = number(old["adj_factor"])
            if not native or not published or native == published:
                return set()
            # Matching raw prices alone never authorize an arbitrary ratio.
            eligible = [split for split in sorted(resets) if split <= day]
            for order in (reversed(eligible), eligible):
                scale = 1.0
                carried: set[date] = set()
                for split in order:
                    before, after = resets[split]
                    carried.add(split)
                    scale *= before / after
                    if self.trusted and isclose(
                        native * scale, published, rel_tol=1e-12
                    ):
                        return carried
            raise _reject(symbol, day)
        return set()

    def repair(
        self,
        symbol: str,
        bars: list[Row],
        actions: list[Row],
        window: DateRange,
    ) -> None:
        resets = _resets(actions)
        if not bars or not resets:
            return
        carried = self._carry(symbol, bars, resets)
        scale = 1.0
        # Apply a stored correction to its own segment, not to the whole
        # warmup: a roll immediately after an event still sees the old prefix.
        first = required_date(bars[0]["trade_date"])
        for split in sorted(carried):
            if split <= first:
                before, after = resets[split]
                scale *= before / after
                carried.remove(split)
        seen: set[date] = set()
        previous: Row | None = None
        native = None
        for row in bars:
            day = required_date(row["trade_date"])
            native = number(row["adj_factor"])
            if previous and day <= required_date(previous["trade_date"]):
                raise _reject(symbol, day)
            if day in resets and (day >= window.start or day in carried):
                seen.add(day)
                before, after = resets[day]
                if (
                    not previous
                    or previous["is_suspended"]
                    or row["is_suspended"]
                    or native != after
                    or previous["adj_factor"] != before * scale
                    or previous["close"] != row["pre_close"]
                    or (
                        self.preceding
                        and self.preceding.get(day)
                        != required_date(previous["trade_date"])
                    )
                ):
                    raise _reject(symbol, day)
                validate_stock_bar(previous)
                validate_stock_bar(row)
                # Only today's and subsequent units change. Never revise the
                # prefix based on a later price or follow a full-sample base.
                scale *= before / after
                _LOG.warning("BAOSTOCK_FACTOR_UNIT_RESET %s %s", symbol, day)
            if native and scale != 1:
                row["adj_factor"] = native * scale
            previous = row

        if not carried.issubset(seen):
            raise _reject(symbol, first)
        if self.end is None or symbol not in self.later:
            return
        old = self.edges.get((symbol, self.end))
        last = bars[-1]
        if required_date(last["trade_date"]) != self.end:
            if scale != 1:
                raise _reject(symbol, self.end)
            return
        if old and isclose(
            number(old["adj_factor"]) or 0,
            number(last["adj_factor"]) or 0,
            rel_tol=1e-12,
        ):
            return
        if scale != 1:
            if not (
                self.trusted
                and old
                and _same_trade(old, last)
                and old["adj_factor"] == native
            ):
                raise _reject(symbol, self.end)
            validate_stock_bar(last)
            last["_bao_rebase"] = scale
        elif old and _same_trade(old, last):
            raise _reject(symbol, self.end)

    def repair_right_seam(
        self,
        symbol: str,
        native: Row,
        corrected: Row,
        scale: float,
    ) -> None:
        """Require a provable overlap before propagating a corrected unit."""
        if self.end is None or symbol not in self.later:
            return
        old = self.edges.get((symbol, self.end))
        if not (
            self.trusted
            and old
            and required_date(corrected["trade_date"]) == self.end
            and _same_trade(old, corrected)
        ):
            raise _reject(symbol, self.end)
        if isclose(
            number(old["adj_factor"]) or 0,
            number(corrected["adj_factor"]) or 0,
            rel_tol=1e-12,
        ):
            corrected.pop("_bao_rebase", None)
            return
        native_rebase = number(native.get("_bao_rebase")) or 1.0
        combined = native_rebase * scale
        anchored = (number(old["adj_factor"]) or 0) * combined
        if not isclose(anchored, number(corrected["adj_factor"]) or 0, rel_tol=1e-12):
            raise _reject(symbol, self.end)
        validate_stock_bar(corrected)
        corrected["adj_factor"] = anchored
        corrected["_bao_rebase"] = combined

    def updates(
        self,
        read: SnapshotReader,
        bars: list[Row],
    ) -> Iterator[tuple[str, pl.DataFrame, int]]:
        """Check the right seam; convert retained suffixes in the new snapshot only."""
        if self.end is None or not self.later:
            return
        latest: dict[str, Row] = {}
        scales: dict[str, float] = {}
        for row in bars:
            symbol = str(row["ts_code"])
            if symbol not in self.later or row["is_suspended"]:
                continue
            if required_date(row["trade_date"]) != self.end:
                continue
            latest[symbol] = row
            scale = number(row.get("_bao_rebase"))
            if scale is not None:
                old = self.edges.get((symbol, self.end))
                if not (
                    self.trusted
                    and scale > 0
                    and old
                    and _same_trade(old, row)
                    and (number(old["adj_factor"]) or 0) * scale == row["adj_factor"]
                ):
                    raise _reject(symbol, self.end)
                scales[symbol] = scale
            elif self.following:
                nxt = self.edges.get((symbol, self.following))
                if nxt and not nxt["is_suspended"]:
                    validate_adjustment_continuity(row, nxt)
        if not scales:
            return
        suffix = (
            read.scan("daily_bars")
            .filter(
                pl.col("trade_date") > self.end, pl.col("ts_code").is_in(list(scales))
            )
            .select("ts_code", "trade_date", "adj_factor", "is_suspended", *_RAW)
            .sort("ts_code", "trade_date")
            .collect()
        )
        for bar in suffix.iter_rows(named=True):
            code = str(bar["ts_code"])
            value = (number(bar["adj_factor"]) or 0) * scales[code]
            if not isfinite(value) or value <= 0:
                raise _reject(code, self.end)
            bar["adj_factor"] = value
            if not bar["is_suspended"]:
                validate_stock_bar(bar)
                validate_adjustment_continuity(latest[code], bar)
                latest[code] = bar
        for year in sorted(suffix["trade_date"].dt.year().unique().to_list()):
            old_year = read.scan(
                "daily_bars", start=date(year, 1, 1), end=date(year, 12, 31)
            ).collect()
            scale_by_code = pl.col("ts_code").replace_strict(
                scales, default=1.0, return_dtype=pl.Float64
            )
            yield (
                "daily_bars",
                old_year.with_columns(
                    pl.when(pl.col("trade_date") > self.end)
                    .then(pl.col("adj_factor") * scale_by_code)
                    .otherwise(pl.col("adj_factor"))
                    .alias("adj_factor")
                ),
                year,
            )
