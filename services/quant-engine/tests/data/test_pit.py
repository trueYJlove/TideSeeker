from datetime import date

import polars as pl

from quant_engine.data.base import Row, as_date
from quant_engine.data.pit import (
    build_financial_pit,
    earnings_yield,
    join_financial_asof,
)


def _event(period: str, announced: str | None, value: float) -> Row:
    return {
        "ts_code": "600000.SH",
        "report_period": period,
        "ann_date": announced,
        "net_profit_cum": value,
        "equity_end": 200.0,
    }


def _aligned(rows: list[Row], days: list[date]) -> pl.DataFrame:
    financial = pl.DataFrame(
        [
            {
                **row,
                **{
                    field: as_date(row.get(field))
                    for field in ("ann_date", "effective_date", "report_period")
                },
            }
            for row in rows
        ]
    )
    daily = pl.DataFrame({"ts_code": ["600000.SH"] * len(days), "trade_date": days})
    return join_financial_asof(daily, financial)


def test_announcements_and_statutory_dates_remain_invisible_until_next_session() -> (
    None
):
    calendar = tuple(
        date.fromisoformat(day)
        for day in (
            "2025-04-24",
            "2025-04-25",
            "2025-04-30",
            "2025-05-01",
            "2025-05-06",
            "2025-05-07",
        )
    )
    report = _event("2024-12-31", "2025-04-24", 100.0)
    correction = _event("2024-12-31", "2025-04-30", 110.0)
    rows = build_financial_pit([report, correction], [], calendar)
    assert [row["effective_date"] for row in rows] == ["2025-04-25", "2025-05-01"]
    aligned = _aligned(rows, list(calendar))
    assert aligned["net_profit_ttm"].to_list() == [None, 100, 100, 110, 110, 110]

    fallback = build_financial_pit([dict(report, ann_date=None)], [], calendar)
    assert fallback[0]["is_statutory_fallback"] is True
    assert _aligned(fallback, list(calendar))["net_profit_ttm"].to_list() == [
        None
    ] * 4 + [100, 100]


def test_ttm_requires_visible_components_and_retains_original_report() -> None:
    calendar = tuple(
        date.fromisoformat(day)
        for day in (
            "2024-04-26",
            "2024-04-29",
            "2025-03-20",
            "2025-03-21",
            "2025-04-24",
            "2025-04-25",
            "2025-05-07",
            "2025-05-08",
        )
    )
    q1_2024 = _event("2024-03-31", "2024-04-26", 10)
    fy_2024 = _event("2024-12-31", "2025-03-20", 40)
    q1_2025 = _event("2025-03-31", "2025-04-24", 15)
    correction = _event("2024-03-31", "2025-05-07", 12)

    original = build_financial_pit([fy_2024, q1_2025, q1_2024], [], calendar)
    rows = build_financial_pit([correction], original, calendar)
    assert [(row["net_profit_cum"], row["net_profit_ttm"]) for row in rows] == [
        (10, None),
        (40, 40),
        (15, 45),
        (12, None),
    ]
    asof = _aligned(rows, list(calendar[-3:]))
    assert asof["net_profit_ttm"].to_list() == [45, 45, 43]
    assert asof["report_period"].to_list() == [date(2025, 3, 31)] * 3
    assert earnings_yield(None, None, 20.0) == 0.05
    assert earnings_yield(20.0, 200.0, 20.0) == 0.1
    assert earnings_yield(20.0, None, 0) is None
