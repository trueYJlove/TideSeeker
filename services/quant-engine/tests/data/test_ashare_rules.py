from datetime import date, timedelta
from math import isinf

import polars as pl
import pytest

from quant_engine.data.ashare_rules import (
    board_for_code,
    complete_daily_bars,
    normalize_code,
    price_limits,
)
from quant_engine.data.base import DateRange, Row
from quant_engine.data.providers._rows import portable_row


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("sh.688001", "688001.SH"),
        ("000001", "000001.SZ"),
        ("000000.SZ", "000000.SZ"),
        ("004999.SZ", "004999.SZ"),
        ("920001", "920001.BJ"),
        ("430001.bj", "430001.BJ"),
        ("830001", "830001.BJ"),
    ],
)
def test_stock_code(raw: str, expected: str) -> None:
    assert normalize_code(raw) == expected


def test_price_limit_rounding_and_board_boundaries() -> None:
    assert (
        price_limits(10.15, "MAIN", date(2024, 1, 2), is_st=False, listing_age=6)[0]
        == 11.17
    )
    assert price_limits(
        10, "CHINEXT", date(2020, 8, 21), is_st=True, listing_age=9
    ) == (10.5, 9.5)
    assert price_limits(
        10, "CHINEXT", date(2020, 8, 24), is_st=True, listing_age=9
    ) == (12, 8)
    assert price_limits(10, "STAR", date(2020, 8, 24), is_st=True, listing_age=5) == (
        12,
        8,
    )
    assert price_limits(10, "BSE", date(2024, 1, 3), is_st=True, listing_age=1) == (
        13,
        7,
    )
    assert isinf(
        price_limits(0, "BSE", date(2024, 1, 2), is_st=False, listing_age=0)[0]
    )
    assert price_limits(10, "MAIN", date(2023, 4, 7), is_st=False, listing_age=0) == (
        14.4,
        6.4,
    )
    assert price_limits(10, "MAIN", date(2023, 4, 10), is_st=False, listing_age=4) == (
        float("inf"),
        0,
    )
    assert price_limits(10, "MAIN", date(2023, 4, 10), is_st=False, listing_age=5) == (
        11,
        9,
    )


def test_adjustment_and_suspension_do_not_contaminate_rolling_observations(
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
) -> None:
    calendar = (date(2025, 6, 3), date(2025, 6, 4), date(2025, 6, 5), date(2025, 6, 6))
    source = [portable_row(row) for row in daily_bars.head(2).iter_rows(named=True)]
    later = dict(source[-1], trade_date="2025-06-06", close=51.0)
    rows, _ = complete_daily_bars(
        [portable_row(stock_basic.row(0, named=True))],
        [],
        [*source, later],
        [],
        calendar,
        DateRange(calendar[0], calendar[-1]),
    )
    before, ex_date, suspension, resumed = rows
    assert (
        suspension["is_suspended"] and suspension["volume"] == suspension["amount"] == 0
    )
    assert all(
        suspension[key] == ex_date[key]
        for key in (
            "open",
            "high",
            "low",
            "close",
            "pre_close",
            "adj_factor",
        )
    )
    assert before["close"] == 100 and ex_date["close"] == 50
    data = pl.DataFrame(rows).filter(~pl.col("is_suspended"))
    returns = data.select(
        (pl.col("close") * pl.col("adj_factor")).pct_change()
    ).to_series()
    assert returns.to_list() == pytest.approx([None, 0, 0.02], abs=1e-4)
    assert resumed["is_suspended"] is False


def test_historical_st_priority_and_no_lookahead(daily_bars: pl.DataFrame) -> None:
    start = date(2025, 1, 1)
    calendar = tuple(start + timedelta(days=offset) for offset in range(62))
    template = portable_row(daily_bars.row(0, named=True))
    stocks: list[Row] = [
        {"ts_code": "000001.SZ", "board": "MAIN", "list_date": "1991-04-03"}
    ]
    source = [
        dict(
            template,
            trade_date=day.isoformat(),
            close=105.0 if offset in (57, 59) else 100.0,
            high=106.0,
            is_st=None,
        )
        for offset, day in enumerate(calendar)
    ]
    source[60]["is_st"] = False
    intervals: list[Row] = [
        {
            "ts_code": "000001.SZ",
            "start_date": calendar[60].isoformat(),
            "end_date": calendar[60].isoformat(),
            "is_st": True,
        }
    ]
    rows, inferred = complete_daily_bars(
        stocks, [], source, intervals, calendar, DateRange(calendar[0], calendar[-1])
    )
    assert inferred
    assert [row["is_st"] for row in rows[58:]] == [False, True, True, True]
    rows, _ = complete_daily_bars(
        stocks, [], source, [], calendar, DateRange(calendar[0], calendar[-1])
    )
    assert rows[60]["is_st"] is False


def test_inconsistent_market_units_are_rejected(daily_bars: pl.DataFrame) -> None:
    day = date(2025, 6, 3)
    raw = portable_row(daily_bars.row(0, named=True))
    raw["amount"] = 100.0
    with pytest.raises(ValueError, match="amount/volume"):
        complete_daily_bars(
            [{"ts_code": "000001.SZ", "board": "MAIN", "list_date": "1991-04-03"}],
            [],
            [raw],
            [],
            (day,),
            DateRange(day, day),
        )


@pytest.mark.parametrize(
    "code",
    [
        "900901.SH",
        "200002.SZ",
        "510300.SH",
        "159915.SZ",
        "000300.SH",
        "399001.SZ",
        "600001.SZ",
        "999999",
    ],
)
def test_non_a_share_codes_have_no_stock_board(code: str) -> None:
    with pytest.raises(ValueError):
        board_for_code(code)


def test_star_cdr_689_normalizes_to_star_board() -> None:
    from quant_engine.data.ashare_rules import board_for_code, normalize_code

    assert normalize_code("689009") == "689009.SH"
    assert board_for_code("689009.SH") == "STAR"


def test_low_priced_st_limit_touch_is_not_flagged_as_breach() -> None:
    from quant_engine.data.ashare_rules import _st_observation

    # 1.10 * 1.05 = 1.155 -> ROUND_HALF_UP 1.16 (+5.45% > 5.2% raw ratio)
    at_limit, breach = _st_observation(
        {"close": 1.16, "pre_close": 1.10}, date(2025, 1, 2)
    )
    assert at_limit is True
    assert breach is False


def test_suspended_bar_after_zero_pre_close_ipo_uses_close_for_limits() -> None:
    from quant_engine.data.ashare_rules import _build_completed_bar

    bar = _build_completed_bar(
        {
            "ts_code": "600001.SH",
            "trade_date": "2020-01-02",
            "open": 10.0,
            "high": 10.0,
            "low": 10.0,
            "close": 10.0,
            "pre_close": 0.0,
            "adj_factor": 1.0,
            "volume": 100.0,
            "amount": 1000.0,
        },
        code="600001.SH",
        board="MAIN",
        day=date(2020, 1, 3),
        pos=6,
        first=0,
        listed=date(2020, 1, 2),
        calendar_start=date(2020, 1, 1),
        is_st=False,
        suspended=True,
        raw=None,
    )
    assert bar["up_limit"] == 11.0
    assert bar["down_limit"] == 9.0


def test_suspended_bar_computes_price_limits_from_last_close() -> None:
    day0, day1 = date(2025, 6, 3), date(2025, 6, 4)
    stocks: list[Row] = [
        {
            "ts_code": "000001.SZ",
            "board": "MAIN",
            "list_date": "2020-01-02",
            "delist_date": None,
        }
    ]
    history: list[Row] = [
        {
            "ts_code": "000001.SZ",
            "trade_date": day0.isoformat(),
            "open": 10.0,
            "high": 11.0,
            "low": 10.0,
            "close": 11.0,
            "pre_close": 10.0,
            "adj_factor": 1.0,
            "volume": 1000.0,
            "amount": 10500.0,
            "turnover_rate": 1.0,
            "total_mv": 1e9,
            "circ_mv": 1e9,
            "is_suspended": False,
            "is_st": False,
        }
    ]
    completed, _ = complete_daily_bars(
        stocks, history, [], [], (day0, day1), DateRange(day1, day1)
    )
    assert len(completed) == 1
    row = completed[0]
    assert row["is_suspended"] is True
    assert row["pre_close"] == 10.0
    assert row["up_limit"] == 12.1
    assert row["down_limit"] == 9.9
