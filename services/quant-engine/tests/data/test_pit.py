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


def test_join_financial_asof_matches_reference_replay_on_mixed_panel() -> None:
    from datetime import timedelta
    from time import perf_counter

    from polars.testing import assert_frame_equal

    from quant_engine.data.pit import _replay_visible_snapshots

    # Mix 5 edge cases in a single panel:
    # - 000001.SZ: monotonic quarterly disclosures (fast path)
    # - 000002.SZ: same-day multiple revision_seq (replay path)
    # - 000003.SZ: retroactive restatement of prior FY (replay path)
    # - 000004.SZ: legacy equity_begin_is_derived=None ambiguity (replay path)
    # - 000005.SZ: statutory fallback with ann_date=None (fast path)
    fin_rows: list[dict[str, object]] = [
        # 000001.SZ monotonic
        {
            "ts_code": "000001.SZ",
            "report_period": date(2023, 12, 31),
            "ann_date": date(2024, 3, 20),
            "effective_date": date(2024, 3, 21),
            "revision_seq": 0,
            "net_profit_cum": 100.0,
            "net_profit_ttm": None,
            "net_profit_cum_ly": None,
            "equity_begin": 500.0,
            "equity_end": 600.0,
            "equity_begin_is_derived": False,
        },
        {
            "ts_code": "000001.SZ",
            "report_period": date(2024, 3, 31),
            "ann_date": date(2024, 4, 25),
            "effective_date": date(2024, 4, 26),
            "revision_seq": 0,
            "net_profit_cum": 30.0,
            "net_profit_ttm": None,
            "net_profit_cum_ly": None,
            "equity_begin": None,
            "equity_end": 630.0,
            "equity_begin_is_derived": True,
        },
        {
            "ts_code": "000001.SZ",
            "report_period": date(2024, 12, 31),
            "ann_date": date(2025, 3, 20),
            "effective_date": date(2025, 3, 21),
            "revision_seq": 0,
            "net_profit_cum": 140.0,
            "net_profit_ttm": None,
            "net_profit_cum_ly": None,
            "equity_begin": None,
            "equity_end": 740.0,
            "equity_begin_is_derived": True,
        },
        {
            "ts_code": "000001.SZ",
            "report_period": date(2025, 3, 31),
            "ann_date": date(2025, 4, 25),
            "effective_date": date(2025, 4, 26),
            "revision_seq": 0,
            "net_profit_cum": 40.0,
            "net_profit_ttm": None,
            "net_profit_cum_ly": None,
            "equity_begin": None,
            "equity_end": 780.0,
            "equity_begin_is_derived": True,
        },
        # 000002.SZ same-day revision_seq
        {
            "ts_code": "000002.SZ",
            "report_period": date(2024, 12, 31),
            "ann_date": date(2025, 3, 20),
            "effective_date": date(2025, 3, 21),
            "revision_seq": 1,
            "net_profit_cum": 80.0,
            "net_profit_ttm": None,
            "net_profit_cum_ly": None,
            "equity_begin": 300.0,
            "equity_end": 380.0,
            "equity_begin_is_derived": False,
        },
        {
            "ts_code": "000002.SZ",
            "report_period": date(2024, 12, 31),
            "ann_date": date(2025, 3, 20),
            "effective_date": date(2025, 3, 21),
            "revision_seq": 2,
            "net_profit_cum": 95.0,
            "net_profit_ttm": None,
            "net_profit_cum_ly": None,
            "equity_begin": 300.0,
            "equity_end": 395.0,
            "equity_begin_is_derived": False,
        },
        # 000003.SZ retroactive restatement
        {
            "ts_code": "000003.SZ",
            "report_period": date(2024, 12, 31),
            "ann_date": date(2025, 3, 18),
            "effective_date": date(2025, 3, 19),
            "revision_seq": 0,
            "net_profit_cum": 200.0,
            "net_profit_ttm": None,
            "net_profit_cum_ly": None,
            "equity_begin": 800.0,
            "equity_end": 1000.0,
            "equity_begin_is_derived": False,
        },
        {
            "ts_code": "000003.SZ",
            "report_period": date(2025, 3, 31),
            "ann_date": date(2025, 4, 20),
            "effective_date": date(2025, 4, 21),
            "revision_seq": 0,
            "net_profit_cum": 60.0,
            "net_profit_ttm": None,
            "net_profit_cum_ly": None,
            "equity_begin": None,
            "equity_end": 1060.0,
            "equity_begin_is_derived": True,
        },
        {
            "ts_code": "000003.SZ",
            "report_period": date(2024, 12, 31),
            "ann_date": date(2025, 4, 28),
            "effective_date": date(2025, 4, 29),
            "revision_seq": 1,
            "net_profit_cum": 180.0,
            "net_profit_ttm": None,
            "net_profit_cum_ly": None,
            "equity_begin": 800.0,
            "equity_end": 980.0,
            "equity_begin_is_derived": False,
        },
        # 000004.SZ legacy provenance None
        {
            "ts_code": "000004.SZ",
            "report_period": date(2024, 12, 31),
            "ann_date": date(2025, 3, 20),
            "effective_date": date(2025, 3, 21),
            "revision_seq": None,
            "net_profit_cum": 50.0,
            "net_profit_ttm": None,
            "net_profit_cum_ly": None,
            "equity_begin": None,
            "equity_end": 400.0,
            "equity_begin_is_derived": None,
        },
        {
            "ts_code": "000004.SZ",
            "report_period": date(2025, 3, 31),
            "ann_date": date(2025, 4, 22),
            "effective_date": date(2025, 4, 23),
            "revision_seq": None,
            "net_profit_cum": 12.0,
            "net_profit_ttm": None,
            "net_profit_cum_ly": None,
            "equity_begin": 400.0,
            "equity_end": 412.0,
            "equity_begin_is_derived": None,
        },
        # 000005.SZ statutory fallback (ann_date=None)
        {
            "ts_code": "000005.SZ",
            "report_period": date(2024, 12, 31),
            "ann_date": None,
            "effective_date": date(2025, 5, 6),
            "revision_seq": 0,
            "net_profit_cum": 70.0,
            "net_profit_ttm": None,
            "net_profit_cum_ly": None,
            "equity_begin": 200.0,
            "equity_end": 270.0,
            "equity_begin_is_derived": False,
        },
    ]
    schema = {
        "ts_code": pl.String,
        "report_period": pl.Date,
        "ann_date": pl.Date,
        "effective_date": pl.Date,
        "revision_seq": pl.Int64,
        "net_profit_cum": pl.Float64,
        "net_profit_ttm": pl.Float64,
        "net_profit_cum_ly": pl.Float64,
        "equity_begin": pl.Float64,
        "equity_end": pl.Float64,
        "equity_begin_is_derived": pl.Boolean,
    }
    financial = pl.DataFrame(fin_rows, schema=schema, orient="row")
    days = [
        date(2024, 3, 25),
        date(2024, 5, 1),
        date(2025, 3, 21),
        date(2025, 4, 23),
        date(2025, 4, 26),
        date(2025, 4, 30),
        date(2025, 5, 6),
    ]
    daily = pl.DataFrame(
        {
            "ts_code": [
                f"00000{i}.SZ" for i in range(1, 6) for _ in days
            ],
            "trade_date": days * 5,
        }
    )
    actual = join_financial_asof(daily, financial).sort(["ts_code", "trade_date"])
    ref_vis = _replay_visible_snapshots(
        financial.sort(
            ["ts_code", "effective_date", "report_period", "ann_date", "revision_seq"]
        )
    )
    expected = (
        daily.sort(["trade_date", "ts_code"])
        .join_asof(
            ref_vis.sort(["effective_date", "ts_code"]),
            left_on="trade_date",
            right_on="effective_date",
            by="ts_code",
            strategy="backward",
            check_sortedness=False,
        )
        .sort(["ts_code", "trade_date"])
    )
    assert_frame_equal(actual, expected)

    # Throughput check: 30,000 financial rows x 100,000 daily rows under 1.0s.
    n_stocks = 2000
    codes = [f"{i + 1:06d}.SZ" for i in range(n_stocks)]
    periods = [
        date(y, m, d)
        for y in (2021, 2022, 2023, 2024)
        for m, d in ((3, 31), (6, 30), (9, 30), (12, 31))
    ][:15]
    big_fin = pl.DataFrame({"ts_code": codes}).join(
        pl.DataFrame(
            {
                "report_period": periods,
                "ann_date": [p + timedelta(days=20) for p in periods],
                "effective_date": [p + timedelta(days=25) for p in periods],
            }
        ),
        how="cross",
    ).with_columns(
        revision_seq=pl.lit(0, dtype=pl.Int64),
        net_profit_cum=pl.lit(1e8, dtype=pl.Float64),
        net_profit_ttm=pl.lit(None, dtype=pl.Float64),
        net_profit_cum_ly=pl.lit(None, dtype=pl.Float64),
        equity_begin=pl.lit(None, dtype=pl.Float64),
        equity_end=pl.lit(5e8, dtype=pl.Float64),
        equity_begin_is_derived=pl.lit(True, dtype=pl.Boolean),
    )
    trade_days = [date(2024, 1, 2) + timedelta(days=i) for i in range(50)]
    big_daily = pl.DataFrame({"ts_code": codes}).join(
        pl.DataFrame({"trade_date": trade_days}), how="cross"
    )
    started = perf_counter()
    joined = join_financial_asof(big_daily, big_fin)
    elapsed = perf_counter() - started
    assert joined.height == big_daily.height
    assert elapsed < 1.0, f"join_financial_asof took {elapsed:.3f}s"
