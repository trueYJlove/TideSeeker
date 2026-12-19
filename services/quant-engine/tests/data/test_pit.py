from datetime import date
from pathlib import Path

import polars as pl
import pytest

from quant_engine.data.base import Row, as_date
from quant_engine.data.pit import (
    build_financial_pit,
    earnings_yield,
    join_financial_asof,
)
from quant_engine.data.store import ParquetStore
from quant_engine.factors.registry import FactorRegistry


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


@pytest.mark.parametrize("disclosed", [False, True])
def test_annual_equity_revision_reaches_roe_only_on_effective_date(
    disclosed: bool, daily_bars: pl.DataFrame, workspace: Path
) -> None:
    days = tuple(date(2025, 6, i) for i in range(1, 9))
    fy = dict(_event("2024-12-31", "2025-06-02", 40), equity_end=100.0)
    q1 = dict(_event("2025-03-31", "2025-06-03", 15), equity_end=150.0)
    if disclosed:
        q1["equity_begin"] = 100.0
    history = build_financial_pit(
        [_event("2024-03-31", "2025-06-01", 10), fy, q1], [], days
    )
    updates = build_financial_pit(
        [dict(fy, ann_date="2025-06-06", equity_end=200.0)], history, days
    )
    financial = pl.DataFrame(updates).with_columns(
        pl.col("report_period", "ann_date", "effective_date").str.to_date()
    )
    quotes = daily_bars.with_columns(
        ts_code=pl.lit("600000.SH"),
        trade_date=pl.Series(days[4:7]),
        is_suspended=pl.lit(False),
    )
    store = ParquetStore(workspace / "data")
    financial = (
        financial.with_columns(
            pl.lit(None, dtype=pl.Int64).alias("revision_seq"),
            *(
                pl.lit(None, dtype=pl.Float64).alias(col)
                for col in store.schema("financial_pit").names()
                if col not in financial.columns and col != "revision_seq"
            ),
        )
        .select(store.schema("financial_pit").names())
        .cast(store.schema("financial_pit"))
    )
    store.write("financial_pit", financial)
    financial = store.read("financial_pit")
    joined = join_financial_asof(quotes, financial)
    assert joined["equity_begin"].to_list() == [100, 100, 100 if disclosed else 200]
    scored = FactorRegistry().compute(quotes, ["roe_ttm"], financial=financial)
    assert scored["raw_roe_ttm"].to_list() == pytest.approx(
        [0.36, 0.36, 0.36 if disclosed else 45 / 175]
    )

    # The original layout cannot distinguish an equal disclosed opening
    # from a derived one. Keep the historical result and withhold ambiguous ROE.
    legacy = workspace / "legacy" / "fundamental" / "financial_pit.parquet"
    legacy.parent.mkdir(parents=True)
    financial.drop("equity_begin_is_derived").write_parquet(
        legacy, metadata={"schema_version": "1"}
    )
    old = ParquetStore(workspace / "legacy").read("financial_pit")
    assert join_financial_asof(quotes, old)["equity_begin"].to_list() == [
        100,
        100,
        None,
    ]


def test_calendar_boundary_and_authoritative_same_day_revisions() -> None:
    days = tuple(date(2025, 6, d) for d in (3, 4, 5, 6))
    early = _event("2024-12-31", "2025-06-02", 90)
    options = {"history_start": date(2025, 1, 1), "sample_end": days[-1]}
    with pytest.raises(ValueError, match="calendar does not cover announcement"):
        build_financial_pit([early], [], days, **options)
    future = dict(early, ann_date="2025-06-06")
    assert build_financial_pit([future], [], days, **options) == []
    first = dict(early, ann_date="2025-06-03", revision_seq=1)
    later = dict(first, revision_seq=2, net_profit_cum=120)
    previous = build_financial_pit([first], [], days, **options)
    rows = build_financial_pit([later, first], previous, days, **options)
    assert [row["revision_seq"] for row in rows] == [1, 2]
    assert _aligned(rows, list(days))["net_profit_ttm"].to_list() == [
        None,
        120,
        120,
        120,
    ]
    ambiguous = dict(later, revision_seq=None)
    with pytest.raises(ValueError, match="lack a common revision order"):
        build_financial_pit([ambiguous], previous, days, **options)
    with pytest.raises(ValueError, match="without unique order"):
        build_financial_pit([dict(later, revision_seq=1)], previous, days, **options)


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


def test_persisted_future_period_is_not_used_for_historical_factors(
    financial_pit: pl.DataFrame,
) -> None:
    invalid = financial_pit.head(1).with_columns(
        pl.lit(date(2025, 12, 31)).alias("report_period")
    )
    daily = pl.DataFrame({"ts_code": ["000001.SZ"], "trade_date": [date(2025, 5, 1)]})
    with pytest.raises(ValueError, match="report period"):
        join_financial_asof(daily, invalid)


def test_persisted_effective_day_must_follow_announcement(
    financial_pit: pl.DataFrame,
) -> None:
    invalid = financial_pit.head(1).with_columns(
        pl.col("ann_date").alias("effective_date")
    )
    daily = pl.DataFrame({"ts_code": ["000001.SZ"], "trade_date": [date(2025, 4, 24)]})
    with pytest.raises(ValueError, match="effective date"):
        join_financial_asof(daily, invalid)
