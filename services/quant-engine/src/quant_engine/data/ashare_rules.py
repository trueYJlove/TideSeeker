"""Historical mainland A-share rules applied to unadjusted daily bars."""

import re
from bisect import bisect_left
from collections import defaultdict, deque
from collections.abc import Iterable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from math import isfinite
from typing import Literal

from quant_engine.data.base import DateRange, Row, as_date, number, required_date
from quant_engine.data.sync_errors import MarketValidationError, ValidationCode

Board = Literal["MAIN", "CHINEXT", "STAR", "BSE"]
_MAIN_REGISTRATION = date(2023, 4, 10)
_CHINEXT_REGISTRATION = date(2020, 8, 24)
_CENTS = Decimal("0.01")
_PRICE_COLUMNS = ("open", "high", "low", "close", "pre_close", "adj_factor")
_ADJUSTMENT_REFERENCE_TOLERANCE = 0.05


def normalize_code(value: str) -> str:
    code = value.strip().upper()
    match = re.fullmatch(r"(?:(SH|SZ|BJ)\.)?([0-9]{6})(?:\.(SH|SZ|BJ))?", code)
    if match is None:
        raise ValueError(f"Invalid A-share code: {value!r}")
    prefix, digits, suffix = match.groups()
    if digits.startswith(("600", "601", "603", "605", "688", "689")):
        exchange = "SH"
    elif digits.startswith(("00", "300", "301")):
        exchange = "SZ"
    elif digits.startswith(("43", "83", "87", "88", "920")):
        exchange = "BJ"
    else:
        raise ValueError(f"Unsupported A-share code: {value!r}")
    if any(part is not None and part != exchange for part in (prefix, suffix)):
        raise ValueError(f"Exchange does not match A-share code: {value!r}")
    return f"{digits}.{exchange}"


def is_a_share_code(value: str) -> bool:
    try:
        normalize_code(value)
    except ValueError:
        return False
    return True


def board_for_code(code: str) -> Board:
    code = normalize_code(code)
    if code.endswith(".BJ"):
        return "BSE"
    if code.startswith("68"):
        return "STAR"
    if code.startswith("30"):
        return "CHINEXT"
    return "MAIN"


def price_limits(
    pre_close: float,
    board: str,
    day: date,
    *,
    is_st: bool,
    listing_age: int,
    listed_on: date | None = None,
) -> tuple[float, float]:
    """Return upper/lower prices, with listing_age zero on the first session."""
    if board == "BSE":
        unlimited, up, down = listing_age == 0, "1.30", "0.70"
    elif board == "STAR" or (board == "CHINEXT" and day >= _CHINEXT_REGISTRATION):
        unlimited = listing_age < 5 and (
            board == "STAR" or (listed_on or day) >= _CHINEXT_REGISTRATION
        )
        up, down = "1.20", "0.80"
    elif board in ("MAIN", "CHINEXT"):
        unlimited = (
            board == "MAIN"
            and (listed_on or day) >= _MAIN_REGISTRATION
            and listing_age < 5
        )
        if listing_age == 0:
            up, down = "1.44", "0.64"
        else:
            up, down = ("1.05", "0.95") if is_st else ("1.10", "0.90")
    else:
        raise ValueError(f"Unsupported board: {board!r}")

    if unlimited:
        return float("inf"), 0.0
    if not isfinite(pre_close) or pre_close <= 0:
        raise ValueError("Price limits require a positive unadjusted pre_close")
    previous = Decimal(str(pre_close))
    return (
        float((previous * Decimal(up)).quantize(_CENTS, rounding=ROUND_HALF_UP)),
        float((previous * Decimal(down)).quantize(_CENTS, rounding=ROUND_HALF_UP)),
    )


def is_st_name(name: str) -> bool:
    return re.match(r"^(?:[SN])?\*?ST", name.strip().upper()) is not None


def _historical_st(intervals: list[Row], day: date) -> bool | None:
    for row in reversed(intervals):
        start, end = required_date(row["start_date"]), as_date(row.get("end_date"))
        if start <= day and (end is None or day <= end):
            return bool(row["is_st"])
    return None


def _st_observation(row: Row, day: date) -> tuple[bool, bool]:
    close, previous = number(row.get("close")), number(row.get("pre_close"))
    if close is None or previous is None or previous <= 0:
        return False, False
    upper, lower = price_limits(previous, "MAIN", day, is_st=True, listing_age=5)
    at_limit = close in (upper, lower)
    breach = (not at_limit) and (close > upper + 1e-12 or close < lower - 1e-12)
    return at_limit, breach


def validate_stock_bar(row: Row) -> None:
    """Validate a traded stock day before using its prices or quantities."""
    prices = {column: number(row.get(column)) for column in _PRICE_COLUMNS}
    for column, value in prices.items():
        if value is None or value < 0 or (value == 0 and column != "pre_close"):
            raise MarketValidationError(
                ValidationCode.PRICE,
                f"Invalid {column} for {row['ts_code']} on {row['trade_date']}",
                trade_date=as_date(row.get("trade_date")),
                check="ohlc",
            )
    opening, high, low, close = (
        prices[key] for key in ("open", "high", "low", "close")
    )
    assert opening is not None and high is not None
    assert low is not None and close is not None
    if not (low <= opening <= high and low <= close <= high):
        raise MarketValidationError(
            ValidationCode.PRICE,
            f"Invalid OHLC envelope for {row['ts_code']} on {row['trade_date']}",
            trade_date=as_date(row.get("trade_date")),
            check="ohlc",
        )
    volume, amount = number(row.get("volume")), number(row.get("amount"))
    if (
        volume is None
        or volume <= 0
        or amount is None
        or not low * 0.99 <= amount / volume <= high * 1.01
    ):
        raise MarketValidationError(
            ValidationCode.UNITS,
            f"Invalid amount/volume for {row['ts_code']} on {row['trade_date']}",
            trade_date=as_date(row.get("trade_date")),
            check="amount_volume",
        )


def validate_index_bar(row: Row) -> None:
    """Reject non-finite, non-positive or inconsistent index OHLC bars."""
    close = number(row.get("close"))
    if close is None or close <= 0:
        raise MarketValidationError(
            ValidationCode.PRICE,
            f"Invalid index close for {row.get('index_code')} on "
            f"{row.get('trade_date')}",
        )
    ohlc_columns = ("open", "high", "low")
    if all(row.get(column) is None for column in ohlc_columns):
        return
    prices: dict[str, float] = {}
    for column in ohlc_columns:
        value = number(row.get(column))
        if value is None or value <= 0:
            raise MarketValidationError(
                ValidationCode.PRICE,
                f"Invalid index {column} for {row.get('index_code')} on "
                f"{row.get('trade_date')}",
            )
        prices[column] = value
    opening, high, low = prices["open"], prices["high"], prices["low"]
    if not (low <= opening <= high and low <= close <= high):
        raise MarketValidationError(
            ValidationCode.PRICE,
            f"Invalid index OHLC envelope for {row.get('index_code')} on "
            f"{row.get('trade_date')}",
        )


def validate_adjustment_continuity(previous: Row, current: Row) -> None:
    """Reject a daily adjustment factor that breaks the adjusted reference price."""
    previous_close = number(previous.get("close"))
    previous_factor = number(previous.get("adj_factor"))
    reference_price = number(current.get("pre_close"))
    current_factor = number(current.get("adj_factor"))
    if (
        previous_close is None
        or previous_factor is None
        or reference_price is None
        or current_factor is None
        or previous_close <= 0
        or previous_factor <= 0
        or reference_price <= 0
        or current_factor <= 0
    ):
        return

    previous_adjusted_close = previous_close * previous_factor
    current_adjusted_reference = reference_price * current_factor
    ratio = current_adjusted_reference / previous_adjusted_close
    if not isfinite(ratio) or not (
        1 - _ADJUSTMENT_REFERENCE_TOLERANCE
        <= ratio
        <= 1 + _ADJUSTMENT_REFERENCE_TOLERANCE
    ):
        raise MarketValidationError(
            ValidationCode.ADJUSTMENT,
            "Adjustment factor continuity failed for "
            f"{current.get('ts_code')} on {current.get('trade_date')}: "
            f"adjusted pre_close is {ratio:.6g} times the previous adjusted close "
            f"({previous.get('trade_date')})",
            trade_date=as_date(current.get("trade_date")),
            check="adjustment",
        )


def _resolve_is_st(
    intervals: list[Row],
    raw: Row | None,
    board: str,
    day: date,
    observations: deque[tuple[bool, bool]],
) -> tuple[bool, bool]:
    known = _historical_st(intervals, day)
    if known is not None:
        return known, False
    native = raw.get("is_st") if raw is not None else None
    if isinstance(native, bool):
        return native, False
    is_st = (
        board == "MAIN"
        and len(observations) == 60
        and sum(touch for touch, _ in observations) >= 2
        and not any(breach for _, breach in observations)
    )
    return is_st, True


def _build_completed_bar(
    previous: Row,
    *,
    code: str,
    board: str,
    day: date,
    pos: int,
    first: int,
    listed: date,
    calendar_start: date,
    is_st: bool,
    suspended: bool,
    raw: Row | None,
) -> Row:
    bar = dict(previous)
    bar.update(
        ts_code=code,
        trade_date=day.isoformat(),
        is_st=is_st,
        is_suspended=suspended,
    )
    listing_age = pos - first if listed >= calendar_start else max(pos - first, 5)
    previous_close = number(bar["pre_close"])
    assert previous_close is not None
    if suspended and previous_close <= 0:
        fallback_close = number(bar.get("close"))
        if fallback_close is not None and fallback_close > 0:
            previous_close = fallback_close
    bar["up_limit"], bar["down_limit"] = price_limits(
        previous_close,
        board,
        day,
        is_st=is_st,
        listing_age=listing_age,
        listed_on=listed,
    )
    if suspended:
        # Prices may carry over from the last trade, market caps may not.
        same_day = (
            raw if raw and number(raw.get("close")) == number(bar["close"]) else {}
        )
        bar.update(
            volume=0.0,
            amount=0.0,
            turnover_rate=0.0,
            pe_ttm=None,
            total_mv=same_day.get("total_mv"),
            circ_mv=same_day.get("circ_mv"),
        )
    return bar


def complete_daily_bars(
    stocks: Iterable[Row],
    history: Iterable[Row],
    incoming: Iterable[Row],
    intervals: Iterable[Row],
    calendar: tuple[date, ...],
    window: DateRange,
) -> tuple[list[Row], bool]:
    """Apply historical rules to a complete, successfully fetched market window."""
    source: dict[str, dict[date, Row]] = defaultdict(dict)
    st_intervals: dict[str, list[Row]] = defaultdict(list)
    for row in history:
        source[str(row["ts_code"])][required_date(row["trade_date"])] = row
    for row in incoming:
        source[str(row["ts_code"])][required_date(row["trade_date"])] = row
    for row in sorted(intervals, key=lambda item: str(item["start_date"])):
        st_intervals[str(row["ts_code"])].append(row)

    begin = bisect_left(calendar, window.start)
    result: list[Row] = []
    inferred = False
    for stock in stocks:
        code, board = str(stock["ts_code"]), str(stock["board"])
        listed = required_date(stock["list_date"])
        delisted = as_date(stock.get("delist_date"))
        first = bisect_left(calendar, listed)
        observations: deque[tuple[bool, bool]] = deque(maxlen=60)
        bars = source[code]
        active_before = [
            day
            for day, row in bars.items()
            if day < window.start
            and not row.get("is_suspended")
            and number(row["volume"])
        ]
        previous = bars[max(active_before)] if active_before else None
        previous_validated = False
        for pos in range(max(first, begin - 59), len(calendar)):
            day = calendar[pos]
            if day > window.end or (delisted is not None and day >= delisted):
                break
            raw = bars.get(day)
            volume = number(raw.get("volume")) if raw is not None else None
            suspended = raw is None or volume == 0 or bool(raw.get("is_suspended"))
            observations.append(
                _st_observation(raw, day) if not suspended and raw else (False, False)
            )
            if day < window.start:
                continue
            if not suspended and raw is not None:
                validate_stock_bar(raw)
                previous = raw
                previous_validated = True
            if previous is None:
                continue
            if not previous_validated:
                validate_stock_bar(previous)
                previous_validated = True

            is_st, used_inferred = _resolve_is_st(
                st_intervals[code], raw, board, day, observations
            )
            inferred = inferred or used_inferred
            result.append(
                _build_completed_bar(
                    previous,
                    code=code,
                    board=board,
                    day=day,
                    pos=pos,
                    first=first,
                    listed=listed,
                    calendar_start=calendar[0],
                    is_st=is_st,
                    suspended=suspended,
                    raw=raw,
                )
            )
    return result, inferred
