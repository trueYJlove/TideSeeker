from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from quant_engine.data.store import ParquetStore
from quant_engine.regime.classifier import (
    MarketRegime,
    classify_market,
    refresh_market_regime,
)
from quant_engine.regime.indicators import (
    INDEX_SHOCK,
    INDICATOR_COLUMNS,
    compute_indicators,
)


def _sessions(count: int) -> list[date]:
    days = (date(2024, 1, 2) + timedelta(days=i) for i in range(count * 2))
    return [day for day in days if day.weekday() < 5][:count]


def _market(count: int = 100) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    sessions = _sessions(count + 4)
    bars = []
    indices = []
    for i, day in enumerate(sessions[:count]):
        adjusted = 100.0 + i
        factor = 2.0 if i >= 20 else 1.0
        close = adjusted / factor
        bars.extend(
            [
                (
                    "000001.SZ",
                    day,
                    close,
                    (adjusted - 1) / factor,
                    0.9 * (adjusted - 1) / factor,
                    factor,
                    100.0 + 2 * i,
                    i == 4,
                    False,
                ),
                (
                    "000002.SZ",
                    day,
                    93.0 if i == 25 else 200.0 - i,
                    100.0 if i == 25 else 201.0 - i,
                    90.0,
                    1.0,
                    200.0,
                    False,
                    False,
                ),
                ("000003.SZ", day, 50.0, 100.0, 95.0, 1.0, 1_000_000.0, False, True),
            ]
        )
        if i >= 23:
            previous = 100.0 if i == 25 else 95.0
            limit = 95.0 if i == 25 else 85.5
            bars.append(
                ("000004.SZ", day, 95.0, previous, limit, 1.0, 50.0, False, False)
            )
        indices.extend(
            [
                ("000300.SH", day, 100.0 + i),
                ("000852.SH", day, 200.0 + 0.5 * i),
                ("000985.CSI", day, 3000.0 + i),
            ]
        )
    return (
        pl.DataFrame(
            bars,
            schema={
                "ts_code": pl.String,
                "trade_date": pl.Date,
                "close": pl.Float64,
                "pre_close": pl.Float64,
                "down_limit": pl.Float64,
                "adj_factor": pl.Float64,
                "amount": pl.Float64,
                "is_suspended": pl.Boolean,
                "is_st": pl.Boolean,
            },
            orient="row",
        ),
        pl.DataFrame(
            indices,
            schema={
                "index_code": pl.String,
                "trade_date": pl.Date,
                "close": pl.Float64,
            },
            orient="row",
        ),
        pl.DataFrame({"trade_date": sessions}),
    )


def test_six_observations_use_their_own_causal_windows_and_stock_universe() -> None:
    bars, indices, calendar = _market()
    signals = compute_indicators(bars.reverse(), indices.reverse(), calendar)
    row = signals.row(25, named=True)
    assert signals.height == 100
    assert row["breadth_ma20"] == 0.5
    assert row["comp_idx_dev"] == pytest.approx(
        ((125 - 115.5) / 115.5 + (212.5 - 207.75) / 207.75) / 2
    )
    assert row["comp_ma20_slope"] == pytest.approx(
        (115.5 / 110.5 - 1 + 207.75 / 205.25 - 1) / 2
    )
    assert row["style_spread_20d"] == pytest.approx(
        (125 / 105 - 1) - (212.5 / 202.5 - 1)
    )
    assert row["mkt_amt_ratio"] == pytest.approx(400 / 329)
    assert row["panic_drop_ratio"] == pytest.approx(2 / 3)
    assert signals["breadth_ma20"][19] == 0.0
    assert signals["breadth_ma20"][20] == 0.5
    assert signals["mkt_amt_ratio"][19] is None
    assert signals["mkt_amt_ratio"][20] is not None


def test_indicators_are_start_invariant_after_warmup_and_do_not_look_ahead() -> None:
    bars, indices, calendar = _market()
    sessions = calendar["trade_date"].to_list()
    start, overlap, end = sessions[12], sessions[76], sessions[87]
    full = compute_indicators(bars, indices, calendar)
    warmed = compute_indicators(
        bars.filter(pl.col("trade_date") >= start),
        indices.filter(pl.col("trade_date") >= start),
        calendar,
    )
    assert_frame_equal(
        full.filter(pl.col("trade_date") >= overlap),
        warmed.filter(pl.col("trade_date") >= overlap),
    )
    prefix = compute_indicators(
        bars.filter(pl.col("trade_date") <= end),
        indices.filter(pl.col("trade_date") <= end),
        calendar,
    )
    assert_frame_equal(
        classify_market(full).filter(pl.col("trade_date") <= end),
        classify_market(prefix),
    )


def test_missing_session_is_not_skipped_in_market_or_index_windows() -> None:
    bars, indices, calendar = _market()
    missing = calendar["trade_date"][13]
    assert missing is not None
    sparse = compute_indicators(
        bars.filter(pl.col("trade_date") != missing),
        indices.filter(
            ~((pl.col("trade_date") == missing) & (pl.col("index_code") == "000300.SH"))
        ),
        calendar,
    )
    assert sparse["trade_date"][13] == missing
    assert sparse["breadth_ma20"][13] is None
    assert sparse["mkt_amt_ratio"][33] is None
    assert sparse["mkt_amt_ratio"][34] is not None
    assert sparse["comp_idx_dev"][32] is None
    assert sparse["comp_idx_dev"][33] is not None


def _signal(**overrides: float | bool | None) -> dict[str, float | bool | None]:
    return {
        "breadth_ma20": 0.5,
        "comp_idx_dev": 0.0,
        "comp_ma20_slope": 0.001,
        "style_spread_20d": 0.0,
        "mkt_amt_ratio": 1.0,
        "panic_drop_ratio": 0.0,
        INDEX_SHOCK: False,
        **overrides,
    }


def _replay(*signals: dict[str, float | bool | None]) -> pl.DataFrame:
    signals_frame = pl.DataFrame(
        list(signals),
        schema={
            **dict.fromkeys(INDICATOR_COLUMNS, pl.Float64),
            INDEX_SHOCK: pl.Boolean,
        },
    )
    return classify_market(
        signals_frame.with_columns(pl.Series("trade_date", _sessions(len(signals))))
    )


def _bull(spread: float = 0.025) -> dict[str, float | bool | None]:
    return _signal(
        breadth_ma20=0.58,
        comp_idx_dev=0.01,
        style_spread_20d=spread,
        mkt_amt_ratio=0.95,
    )


@pytest.mark.parametrize(
    ("signal", "expected"),
    [
        (_bull(), MarketRegime.BULL_LARGE),
        (_bull(-0.025), MarketRegime.BULL_SMALL),
        (_bull(0.0), MarketRegime.BULL_LARGE),
        ({**_bull(), "comp_ma20_slope": 0.0}, MarketRegime.OSC_LARGE),
        (_signal(style_spread_20d=-0.015, mkt_amt_ratio=0.85), MarketRegime.OSC_SMALL),
        (_signal(style_spread_20d=-0.015, mkt_amt_ratio=0.849), MarketRegime.OSC_LARGE),
        (
            _signal(breadth_ma20=0.319, comp_idx_dev=-0.021, comp_ma20_slope=-0.001),
            MarketRegime.BEAR_RISK_OFF,
        ),
        (
            _signal(breadth_ma20=0.32, comp_idx_dev=-0.021, comp_ma20_slope=-0.001),
            MarketRegime.OSC_LARGE,
        ),
        (
            _signal(breadth_ma20=0.31, comp_idx_dev=-0.02, comp_ma20_slope=-0.001),
            MarketRegime.OSC_LARGE,
        ),
        (
            _signal(breadth_ma20=0.31, comp_idx_dev=-0.03, comp_ma20_slope=0.0),
            MarketRegime.OSC_LARGE,
        ),
    ],
)
def test_entry_thresholds(
    signal: dict[str, float | bool | None], expected: MarketRegime
) -> None:
    row = _replay(signal).row(0, named=True)
    assert row["raw_regime"] == expected
    assert row["confirmed_regime"] == expected
    assert row["days_in_regime"] == 1


@pytest.mark.parametrize("spread", [-0.025, 0.025])
def test_bull_schmitt_dead_zone_confirms_only_after_three_exit_days(
    spread: float,
) -> None:
    initial = _bull(spread)
    size = MarketRegime.BULL_SMALL if spread < 0 else MarketRegime.BULL_LARGE
    retained = _signal(
        breadth_ma20=0.45,
        comp_idx_dev=-0.01,
        style_spread_20d=0.009 if spread < 0 else -0.009,
    )
    outside = _signal(
        breadth_ma20=0.45,
        comp_idx_dev=-0.01,
        style_spread_20d=0.01 if spread < 0 else -0.01,
    )
    result = _replay(initial, retained, outside, outside, outside)
    expected = MarketRegime.OSC_SMALL if spread < 0 else MarketRegime.OSC_LARGE
    assert result["confirmed_regime"].to_list() == [size] * 4 + [expected]


def test_debounce_resets_on_either_a_different_candidate_or_missing_observation() -> (
    None
):
    base, bull = _signal(), _bull()
    missing = _signal(comp_idx_dev=None)
    result = _replay(base, bull, bull, base, bull, missing, bull, bull, bull)
    assert result["raw_regime"][5] is None
    assert result["confirmed_regime"].to_list() == [MarketRegime.OSC_LARGE] * 8 + [
        MarketRegime.BULL_LARGE
    ]
    assert result["days_in_regime"].to_list() == [1, 2, 3, 4, 5, 6, 7, 8, 1]


def test_osc_small_low_volume_requires_three_consecutive_downgrade_days() -> None:
    small = _signal(style_spread_20d=-0.015, mkt_amt_ratio=0.85)
    neutral = _signal(style_spread_20d=0.0, mkt_amt_ratio=0.75)
    low = _signal(style_spread_20d=-0.02, mkt_amt_ratio=0.749)
    result = _replay(small, low, low, neutral, low, low, low)
    assert result["confirmed_regime"].to_list() == [MarketRegime.OSC_SMALL] * 6 + [
        MarketRegime.OSC_LARGE
    ]


def test_osc_keeps_confirmed_style_inside_neutral_spread() -> None:
    small = _signal(style_spread_20d=-0.015)
    inside = _signal(style_spread_20d=0.0149)
    large = _signal(style_spread_20d=0.015)
    result = _replay(small, inside, large, large, large)
    assert (
        result["raw_regime"].to_list()
        == [MarketRegime.OSC_SMALL] * 2 + [MarketRegime.OSC_LARGE] * 3
    )
    assert result["confirmed_regime"].to_list() == [MarketRegime.OSC_SMALL] * 4 + [
        MarketRegime.OSC_LARGE
    ]


def test_trend_break_and_bear_release_both_require_confirmation() -> None:
    weak = _signal(breadth_ma20=0.30, comp_idx_dev=-0.03, comp_ma20_slope=-0.01)
    denied = _signal(breadth_ma20=0.419)
    release = _signal(breadth_ma20=0.42, comp_idx_dev=0.0)
    result = _replay(_bull(), weak, weak, weak, denied, release, release, release)
    assert result["confirmed_regime"].to_list() == (
        [MarketRegime.BULL_LARGE] * 3
        + [MarketRegime.BEAR_RISK_OFF] * 4
        + [MarketRegime.OSC_LARGE]
    )
    assert not result["is_circuit_breaker"].any()
    assert result["cooldown_remaining"].sum() == 0


def test_panic_immediate_cooling_allows_osc_and_blocks_bull_confirmation() -> None:
    small_bull = _bull(-0.025)
    panic = _signal(breadth_ma20=0.399, panic_drop_ratio=0.04)
    neutral_osc = _signal(breadth_ma20=0.42)
    neutral_bull = _bull(0.0)
    result = _replay(
        small_bull,
        panic,
        neutral_osc,
        neutral_osc,
        neutral_osc,
        neutral_bull,
        neutral_bull,
        neutral_bull,
        neutral_bull,
        neutral_bull,
    )
    assert result["confirmed_regime"].to_list() == (
        [MarketRegime.BULL_SMALL]
        + [MarketRegime.BEAR_RISK_OFF] * 3
        + [MarketRegime.OSC_SMALL] * 5
        + [MarketRegime.BULL_SMALL]
    )
    assert result["cooldown_remaining"].to_list() == [0, 5, 4, 3, 2, 1, 0, 0, 0, 0]
    assert result["is_circuit_breaker"].to_list() == [False, True] + [False] * 8


def test_panic_breadth_boundary_and_cooldown_restart() -> None:
    at_boundary = _signal(breadth_ma20=0.40, panic_drop_ratio=0.04)
    breaker = _signal(index_shock=True, breadth_ma20=None)
    result = _replay(_signal(), at_boundary, breaker, _signal(), breaker)
    assert result["is_circuit_breaker"].to_list() == [False, False, True, False, True]
    assert result["cooldown_remaining"].to_list() == [0, 0, 5, 4, 5]
    assert result["days_in_regime"].to_list() == [1, 2, 1, 2, 3]


@pytest.mark.parametrize("index_code", ["000300.SH", "000852.SH"])
def test_either_index_triggers_at_exact_threshold_after_ma60(
    index_code: str,
) -> None:
    bars, indices, calendar = _market(61)
    day = calendar["trade_date"][59]
    early = calendar["trade_date"][30]
    assert day is not None
    assert early is not None
    prices = indices.with_columns(
        pl.when(
            (pl.col("index_code") == index_code)
            & pl.col("trade_date").is_in([early, day])
        )
        .then(97.5)
        .otherwise(100.0)
        .alias("close")
    )
    bars = bars.with_columns(
        pre_close=pl.col("close"), down_limit=0.9 * pl.col("close")
    )
    result = classify_market(compute_indicators(bars, prices, calendar))
    assert not result.head(59)["is_circuit_breaker"].any()
    assert result["is_circuit_breaker"][59] is True
    assert result["confirmed_regime"][59] == MarketRegime.BEAR_RISK_OFF
    assert result["cooldown_remaining"][59] == 5


def test_index_drop_above_ma60_does_not_trigger() -> None:
    bars, indices, calendar = _market(61)
    previous, day = calendar["trade_date"].slice(58, 2).to_list()
    prices = indices.with_columns(
        pl.when(
            (pl.col("index_code") == "000300.SH") & (pl.col("trade_date") == previous)
        )
        .then(110.0)
        .when((pl.col("index_code") == "000300.SH") & (pl.col("trade_date") == day))
        .then(107.0)
        .otherwise(100.0)
        .alias("close")
    )
    assert compute_indicators(bars, prices, calendar)[INDEX_SHOCK][59] is False


def test_refresh_publishes_the_declared_workspace_schema(tmp_path: Path) -> None:
    bars, indices, calendar = _market()
    store = ParquetStore(tmp_path / "data")
    for table, frame, year in (
        ("daily_bars", bars, 2024),
        ("index_daily", indices, None),
        ("trade_calendar", calendar, None),
    ):
        schema = store.schema(table)
        filled = frame.with_columns(
            pl.lit(None, dtype=dtype).alias(name)
            for name, dtype in schema.items()
            if name not in frame.columns
        )
        store.write(table, filled.select(schema.names()), year=year)
    refresh_market_regime(store)
    actual = store.read("market_regime_daily")
    assert actual.schema == store.schema("market_regime_daily")
    assert actual["confirmed_regime"][0] is None
    assert actual["confirmed_regime"][-1] is not None
    assert actual["confidence_score"].null_count() == actual.height
    assert_frame_equal(
        actual, classify_market(compute_indicators(bars, indices, calendar))
    )
