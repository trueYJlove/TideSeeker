import math
from datetime import date, timedelta
from pathlib import Path
from statistics import mean, stdev

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from quant_engine.data.store import ParquetStore
from quant_engine.factors import registry as factor_registry
from quant_engine.factors.registry import FactorRegistry
from quant_engine.factors.scorer import CrossSectionalScorer
from quant_engine.regime.classifier import MarketRegime
from quant_engine.strategy.router import StrategyRouter
from quant_engine.strategy.schema import (
    FactorWeight,
    SubStrategy,
    UniverseFilter,
    load_strategy,
)

_ROOT = Path(__file__).resolve().parents[4]
_TEMPLATE = _ROOT / "strategies/builtin/a_share_mf_focus_v3.yaml"
_DAY = date(2024, 1, 2)


def _market(count: int = 80, code: str = "000001.SZ") -> pl.DataFrame:
    close = [100.0 + 0.45 * i + (i % 5) * 2 for i in range(count)]
    factors = [1.0 if i < 37 else 2.0 for i in range(count)]
    raw = [price / factor for price, factor in zip(close, factors, strict=True)]
    return pl.DataFrame(
        {
            "ts_code": [code] * count,
            "trade_date": [_DAY + timedelta(days=i) for i in range(count)],
            "open": raw,
            "high": [price * 1.01 for price in raw],
            "low": [price * 0.98 for price in raw],
            "close": raw,
            "up_limit": [price * 1.1 for price in raw],
            "adj_factor": factors,
            "amount": [1000.0 + i * 14.0 for i in range(count)],
            "volume": [100.0] * count,
            "turnover_rate": [1.0 + i % 7 for i in range(count)],
            "total_mv": [200.0] * count,
            "is_suspended": [False] * count,
            "is_st": [False] * count,
            "circ_mv": [None] * count,
        },
        schema_overrides={"circ_mv": pl.Float64},
    )


def _financial() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "ts_code": ["000001.SZ"] * 2,
            "effective_date": [_DAY + timedelta(days=3), _DAY + timedelta(days=12)],
            "report_period": [date(2022, 12, 31), date(2023, 12, 31)],
            "ann_date": [_DAY + timedelta(days=2), _DAY + timedelta(days=11)],
            "net_profit_cum": [4.0, 16.0],
            "net_profit_cum_ly": [None, 4.0],
            "net_profit_ttm": [4.0, 16.0],
            "equity_begin": [None, 45.0],
            "equity_end": [45.0, 55.0],
            "roe_ann": [8.0, 24.0],
            "ocf_to_bv": [0.15, 0.35],
            "ocf_to_eps": [1.1, 1.8],
        },
        schema_overrides={
            "equity_begin": pl.Float64,
            "net_profit_cum_ly": pl.Float64,
            "roe_ann": pl.Float64,
            "ocf_to_bv": pl.Float64,
            "ocf_to_eps": pl.Float64,
        },
    )


def test_all_builtin_factors_match_independent_formulas() -> None:
    registry = FactorRegistry()
    market = _market()
    prices = (market["close"] * market["adj_factor"]).to_list()
    highs = (market["high"] * market["adj_factor"]).to_list()
    lows = (market["low"] * market["adj_factor"]).to_list()
    returns = [
        price / previous - 1
        for previous, price in zip(prices[:-1], prices[1:], strict=True)
    ][-20:]
    amounts = market["amount"].to_list()
    log_prices = [math.log(price) for price in prices[-60:]]
    center = mean(log_prices)
    covariance = sum(
        (i - 29.5) * (value - center) for i, value in enumerate(log_prices)
    )
    x_var = sum((i - 29.5) ** 2 for i in range(60))
    y_var = sum((value - center) ** 2 for value in log_prices)
    drawdown = max(
        1 - trough / peak
        for i, peak in enumerate(prices[-60:])
        for trough in prices[-60:][i:]
    )
    implied = sorted(
        a / (t / 100.0)
        for a, t in zip(
            amounts[-20:], market["turnover_rate"].to_list()[-20:], strict=True
        )
    )
    expected = {
        "rps_20d": prices[-1] / prices[-21] - 1,
        "trend_r2_slope_60d": covariance
        / x_var
        * 252
        * (covariance**2 / (x_var * y_var)),
        "dist_high_60d": prices[-1] / max(highs[-60:]),
        "ret_5d": prices[-1] / prices[-6] - 1,
        "bias_20d": (prices[-1] - mean(prices[-20:])) / mean(prices[-20:]),
        "price_pos_20d": (prices[-1] - min(lows[-20:]))
        / (max(highs[-20:]) - min(lows[-20:])),
        "vol_ratio_5_20": mean(amounts[-5:]) / mean(amounts[-20:]),
        "turnover_20d": mean(market["turnover_rate"].to_list()[-20:]),
        "up_vol_ratio_20d": sum(
            a for a, r in zip(amounts[-20:], returns, strict=True) if r > 0
        )
        / sum(amounts[-20:]),
        "implied_circ_mv_20d": (implied[9] + implied[10]) / 2,
        "vol_20d": stdev(returns) * math.sqrt(252),
        "downside_vol_20d": math.sqrt(mean([min(r, 0) ** 2 for r in returns]) * 252),
        "max_dd_60d": drawdown,
        "ep_ttm": 16 / 200,
        "roe_ttm": 16 / 50,
        "profit_yoy": (16 - 4) / 4,
        "roe_ann": 24.0,
        "ocf_to_bv": 0.35,
        "ocf_to_eps": 1.8,
        "ret_3d": prices[-1] / prices[-4] - 1,
        "vol_ratio_3_20": mean(amounts[-3:]) / mean(amounts[-20:]),
        "limit_up_count_10d": 0.0,
        "intraday_strength_5d": mean(
            (p - lo) / (h - lo + 1e-12)
            for p, lo, h in zip(prices[-5:], lows[-5:], highs[-5:], strict=True)
        ),
        "turnover_std_10d": stdev(market["turnover_rate"].to_list()[-10:]),
        "amp_5d": mean(
            (h - lo) / (prev + 1e-12)
            for h, lo, prev in zip(
                highs[-5:], lows[-5:], prices[-6:-1], strict=True
            )
        ),
        "ov_minus_id_10d": sum(
            (op / prev - 1.0) - (cl / op - 1.0)
            for op, cl, prev in zip(
                (market["open"] * market["adj_factor"]).to_list()[-10:],
                prices[-10:],
                prices[-11:-1],
                strict=True,
            )
        ),
        "corr_pv_10d": 0.0,
        "turnover_5d": mean(market["turnover_rate"].to_list()[-5:]),
        "log_price": math.log(market["close"][-1]),
    }
    metadata = {item.id: item for item in registry.all_metadata()}
    assert set(metadata) == set(expected)
    calculated = registry.compute(market, expected, financial=_financial())
    for factor_id, expected_value in expected.items():
        assert calculated[f"raw_{factor_id}"][-1] == pytest.approx(
            expected_value, abs=1e-9
        )
        first = metadata[factor_id].lookback_days - 2
        if first >= 0:
            assert calculated[f"raw_{factor_id}"][first] is None


def test_drawdown_does_not_reuse_peaks_before_the_window() -> None:
    prices = [200.0, 50.0, *([160.0] * 17), *([120.0] * 42)]
    market = _market(len(prices)).with_columns(
        pl.Series("close", prices),
        pl.lit(1.0).alias("adj_factor"),
    )
    actual = FactorRegistry().compute(market, ["max_dd_60d"])["raw_max_dd_60d"]
    assert actual[59] == pytest.approx(0.75)
    assert actual[60] == pytest.approx(0.25)


@pytest.mark.parametrize("slope", [0.0, 0.002, -0.001])
def test_closed_form_trend_on_flat_and_log_linear_paths(slope: float) -> None:
    prices = [20 * math.exp(slope * i) for i in range(80)]
    market = _market().with_columns(
        (pl.Series("close", prices) / pl.col("adj_factor")).alias("close"),
    )
    trend = FactorRegistry().compute(market, ["trend_r2_slope_60d"])[
        "raw_trend_r2_slope_60d"
    ]
    assert trend[58] is None
    assert trend[59:].to_list() == pytest.approx([252 * slope] * 21, abs=1e-9)


def test_factor_windows_skip_suspensions_and_do_not_mix_symbols() -> None:
    market = _market(30).with_columns(
        is_suspended=pl.col("trade_date") == _DAY + timedelta(days=9),
        close=pl.when(pl.col("trade_date") == _DAY + timedelta(days=9))
        .then(100_000.0)
        .otherwise(pl.col("close")),
    )
    second = _market(30, "000002.SZ")
    registry = FactorRegistry()
    selection = ["ret_5d", "rps_20d"]
    combined = registry.compute(pl.concat([market, second]).reverse(), selection)
    first = combined.filter(pl.col("ts_code") == "000001.SZ").sort("trade_date")
    expected_second = registry.compute(second, selection)
    assert_frame_equal(
        combined.filter(pl.col("ts_code") == "000002.SZ").sort("trade_date"),
        expected_second,
    )
    assert first["raw_ret_5d"][9] is None
    assert first["raw_rps_20d"][9] is None
    assert first["raw_rps_20d"][20] is None
    assert first["raw_rps_20d"][21] == pytest.approx(
        first["close"][21] / first["close"][0] - 1
    )


def test_market_only_strategy_does_not_join_financials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected(*args: object) -> pl.DataFrame:
        raise AssertionError("PIT join should be lazy")

    monkeypatch.setattr(factor_registry, "join_financial_asof", unexpected)
    frame = FactorRegistry().compute(_market(), ["rps_20d"], financial=_financial())
    assert frame["raw_rps_20d"][-1] is not None


def test_financial_factors_only_see_effective_reports_and_use_pe_fallback() -> None:
    day = _DAY + timedelta(days=12)
    market = _market(15).with_columns(
        total_mv=pl.when(pl.col("trade_date") == day).then(None).otherwise(200.0),
    )
    valuation = pl.DataFrame(
        {"ts_code": ["000001.SZ"], "trade_date": [day], "pe_ttm": [20.0]}
    )
    frame = FactorRegistry().compute(
        market,
        ["ep_ttm", "roe_ttm", "profit_yoy"],
        financial=_financial(),
        valuation=valuation,
    )
    assert frame["raw_ep_ttm"][2] is None
    assert frame["raw_ep_ttm"][11] == pytest.approx(4 / 200)
    assert frame["raw_ep_ttm"][12] == pytest.approx(1 / 20)
    assert frame["raw_ep_ttm"][13] == pytest.approx(16 / 200)
    assert frame["raw_profit_yoy"][11] is None
    assert frame["raw_profit_yoy"][12] == pytest.approx(3.0)


def test_scoring_winsorizes_by_date_and_preserves_raw_values_and_ties() -> None:
    registry = FactorRegistry()
    strategy = SubStrategy(top_k=2, factors=[FactorWeight(id="rps_20d", weight=1.0)])
    source = pl.DataFrame(
        {
            "trade_date": [_DAY] * 6 + [_DAY + timedelta(days=1)],
            "ts_code": ["A", "B", "C", "D", "E", "F", "F"],
            "raw_rps_20d": [0.0, 1.0, 2.0, 50.0, 500.0, 1e7, 1e7],
            "is_st": [False] * 5 + [True, False],
        }
    )
    ranked = CrossSectionalScorer(registry).score(
        source.reverse(),
        strategy,
        [UniverseFilter(field="is_st", op="eq", value=False)],
    )
    assert ranked["ts_code"].to_list() == ["D", "E", "C", "B", "A", "F"]
    assert ranked["raw_rps_20d"].to_list()[:2] == [50, 500]
    assert ranked["pct_rps_20d"].to_list() == [87.5, 87.5, 50, 25, 0, 50]
    assert ranked["total_score"].to_list() == ranked["contrib_rps_20d"].to_list()
    assert ranked["rank_no"].to_list() == [1, 2, 3, 4, 5, 1]
    assert ranked.schema["rank_no"] == pl.Int32


def test_scoring_uses_exact_missing_cutoff_and_preserves_values_when_mad_is_zero() -> (
    None
):
    ids = ["rps_20d", "ret_5d", "bias_20d", "vol_20d", "ep_ttm"]
    plan = SubStrategy(
        top_k=5, factors=[FactorWeight(id=item, weight=0.2) for item in ids]
    )
    source = pl.DataFrame(
        {
            "trade_date": [_DAY] * 5,
            "ts_code": ["A", "B", "C", "D", "E"],
            "raw_rps_20d": [0.0, 0.0, 100.0, 0.0, None],
            "raw_ret_5d": [1.0, 3.0, 2.0, float("inf"), float("nan")],
            "raw_bias_20d": [3.0, 3.0, 3.0, float("-inf"), None],
            "raw_vol_20d": [3.0, 3.0, 3.0, 3.0, 3.0],
            "raw_ep_ttm": [2.0, 2.0, 2.0, 2.0, 2.0],
        }
    )
    ranked = CrossSectionalScorer(FactorRegistry()).score(source, plan).sort("ts_code")
    assert ranked["ts_code"].to_list() == ["A", "B", "C", "D"]
    assert ranked["raw_ret_5d"][3] is None
    assert ranked["pct_ret_5d"].to_list() == pytest.approx([100, 0, 50, 50])
    assert ranked["pct_rps_20d"][2] == 100
    assert ranked["total_score"].to_list() == pytest.approx(
        [
            sum(value for name, value in row.items() if name.startswith("contrib_"))
            for row in ranked.iter_rows(named=True)
        ]
    )


def test_builtin_strategy_routes_all_states_and_applies_manual_override() -> None:
    registry = FactorRegistry()
    template = load_strategy(_TEMPLATE, registry)
    router = StrategyRouter(template, registry)
    routes = [router.route(state) for state in MarketRegime]
    assert [route.active_sub_strategy for route in routes if route is not None] == [
        "bull_all_a",
        "bull_all_a",
        "defensive_main",
        "defensive_main",
        "defensive_main",
    ]
    change = router.route(MarketRegime.BULL_LARGE, MarketRegime.BEAR_RISK_OFF)
    assert change is not None
    assert change.auto_regime == MarketRegime.BULL_LARGE
    assert change.is_manual_override and change.sub_strategy.top_k == 5
    assert change.sub_strategy.sell_rank_buffer == 25
    assert router.route(None) is None


def test_workspace_screen_reads_confirmed_regime_and_returns_daily_attribution(
    tmp_path: Path,
) -> None:
    registry = FactorRegistry()
    template = load_strategy(_TEMPLATE, registry)
    store = ParquetStore(tmp_path)
    bars = pl.concat([_market(), _market(code="000002.SZ")]).with_columns(
        amount=pl.lit(50_000_000.0)
    )
    day = bars["trade_date"].max()
    assert isinstance(day, date)
    schema = store.schema("daily_bars")
    bars = bars.with_columns(
        pl.lit(None, dtype=dtype).alias(name)
        for name, dtype in schema.items()
        if name not in bars.columns
    )
    store.write("daily_bars", bars.select(schema.names()), year=day.year)
    fin_schema = store.schema("financial_pit")
    fin_both = pl.concat(
        [_financial(), _financial().with_columns(ts_code=pl.lit("000002.SZ"))]
    )
    fin_both = fin_both.with_columns(
        pl.lit("FY").alias("report_type"),
        pl.lit(False).alias("is_statutory_fallback"),
        pl.lit(False).alias("equity_begin_is_derived"),
        pl.lit(0, dtype=pl.Int64).alias("revision_seq"),
        pl.lit(None, dtype=pl.Float64).alias("revenue_yoy"),
        pl.lit(None, dtype=pl.Float64).alias("profit_yoy_reported"),
        pl.lit(None, dtype=pl.Float64).alias("gross_margin"),
    ).select(fin_schema.names())
    store.write("financial_pit", fin_both)
    store.write(
        "valuation_daily",
        bars.select("ts_code", "trade_date")
        .with_columns(
            pl.lit(15.0, dtype=pl.Float64).alias("pe_ttm"),
            *(
                pl.lit(None, dtype=dtype).alias(name)
                for name, dtype in store.schema("valuation_daily").items()
                if name not in ("ts_code", "trade_date", "pe_ttm")
            ),
        )
        .select(store.schema("valuation_daily").names()),
    )
    stock_schema = store.schema("stock_basic")
    store.write(
        "stock_basic",
        pl.DataFrame(
            {
                "ts_code": ["000001.SZ", "000002.SZ"],
                "exchange": ["SZ", "SZ"],
                "board": ["MAIN", "MAIN"],
                "list_date": [date(2020, 1, 2), date(2020, 1, 2)],
            }
        )
        .with_columns(
            pl.lit(None, dtype=dtype).alias(name)
            for name, dtype in stock_schema.items()
            if name not in ("ts_code", "exchange", "board", "list_date")
        )
        .select(stock_schema.names()),
    )
    schema = store.schema("market_regime_daily")
    labels = pl.DataFrame(
        [
            {
                "trade_date": day,
                "raw_regime": "BEAR_RISK_OFF",
                "confirmed_regime": "OSC_SMALL",
            }
        ],
        schema=schema,
    )
    store.write("market_regime_daily", labels)
    router = StrategyRouter(template, registry)
    result = router.screen_day(store, day)
    assert (
        result.route is not None
        and result.route.active_sub_strategy == "defensive_main"
    )
    assert result.ranking["ts_code"].to_list() == ["000001.SZ", "000002.SZ"]
    assert result.candidates["total_score"].to_list() == [50.0, 50.0]
    assert (
        router.screen_day(store, day, manual_override="BEAR_RISK_OFF")
        .candidates.height
        == 2
    )


def test_scoring_cannot_fill_an_empty_daily_factor_from_another_date() -> None:
    ids = ["rps_20d", "ret_5d", "ep_ttm"]
    plan = SubStrategy(
        top_k=3, factors=[FactorWeight(id=item, weight=1 / 3) for item in ids]
    )
    second_day = _DAY + timedelta(days=1)
    daily = pl.DataFrame(
        {
            "trade_date": [_DAY, _DAY, second_day, second_day],
            "ts_code": ["A", "B", "A", "B"],
            "raw_rps_20d": [1.0, 2.0, 1.0, 2.0],
            "raw_ret_5d": [3.0, 2.0, 3.0, 2.0],
            "raw_ep_ttm": [None, None, 0.1, 0.2],
            "total_mv": [100.0, 100.0, float("nan"), 100.0],
        }
    )
    ranked = CrossSectionalScorer(FactorRegistry()).score(
        daily,
        plan,
        [UniverseFilter(field="total_mv", op="gt", value=0)],
    )
    assert ranked["trade_date"].to_list() == [_DAY, _DAY, second_day]
    first_day = ranked.filter(pl.col("trade_date") == _DAY)
    assert sorted(first_day["ts_code"].to_list()) == ["A", "B"]
    assert first_day["raw_ep_ttm"].to_list() == [None, None]
    assert first_day["pct_ep_ttm"].to_list() == [50.0, 50.0]
    next_day = ranked.filter(pl.col("trade_date") == second_day)
    assert next_day["ts_code"].to_list() == ["B"]
    assert next_day["raw_ep_ttm"].to_list() == [0.2]
    assert next_day["pct_ep_ttm"].to_list() == [50.0]
    assert next_day["total_score"].to_list() == pytest.approx([50.0])


def test_factor_history_crosses_year_and_long_suspension(tmp_path: Path) -> None:
    store = ParquetStore(tmp_path)
    day = date(2025, 6, 2)
    before = _market(80)
    resumed = before.tail(1).with_columns(pl.lit(day).alias("trade_date"))
    stalled = resumed.with_columns(
        pl.lit(date(2025, 1, 2)).alias("trade_date"), is_suspended=True
    )
    frames = [before, pl.concat([stalled, resumed])]
    schema = store.schema("daily_bars")
    for frame in frames:
        frame = frame.with_columns(
            pl.lit(None, dtype=dtype).alias(name)
            for name, dtype in schema.items()
            if name not in frame.columns
        )
        store.write(
            "daily_bars", frame.select(schema.names()), year=frame["trade_date"][0].year
        )
    with store.read_snapshot() as read:
        actual = read.factor_history(day, 60)
        full = read("daily_bars").filter(~pl.col("is_suspended")).tail(60)
        assert_frame_equal(actual, full)


def test_ep_ttm_falls_back_to_pe_ttm_when_net_profit_is_missing() -> None:
    registry = FactorRegistry()
    market = _market(5).with_columns(pl.lit(100.0).alias("total_mv"))
    valuation = market.select(
        "ts_code", "trade_date", pl.lit(20.0).alias("pe_ttm")
    )
    calculated = registry.compute(
        market, ["ep_ttm"], financial=None, valuation=valuation
    )
    assert calculated["raw_ep_ttm"][-1] == pytest.approx(0.05)


def test_prior_factor_bars_skips_years_before_listing_date(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ParquetStore(tmp_path)
    schema = store.schema("daily_bars")
    for year, code in ((2023, "OLD.SZ"), (2024, "OLD.SZ"), (2025, "NEW.SZ")):
        frame = _market(2, code=code).with_columns(
            pl.Series("trade_date", [date(year, 6, 2), date(year, 6, 3)])
        )
        filled = frame.with_columns(
            pl.lit(None, dtype=dtype).alias(name)
            for name, dtype in schema.items()
            if name not in frame.columns
        ).select(schema.names())
        store.write("daily_bars", filled, year=year)
    stock_schema = store.schema("stock_basic")
    stocks = pl.DataFrame(
        {
            "ts_code": ["NEW.SZ"],
            "list_date": [date(2025, 1, 2)],
        }
    )
    stocks = stocks.with_columns(
        pl.lit(None, dtype=dtype).alias(name)
        for name, dtype in stock_schema.items()
        if name not in stocks.columns
    ).select(stock_schema.names())
    store.write("stock_basic", stocks)

    scanned_years: list[int] = []
    with store.read_snapshot() as read:
        real_scan = read.scan

        def tracking_scan(
            name: str, *, start: date | None = None, end: date | None = None
        ) -> pl.LazyFrame:
            if name == "daily_bars" and start is not None:
                scanned_years.append(start.year)
            return real_scan(name, start=start, end=end)

        monkeypatch.setattr(read, "scan", tracking_scan)
        result = read.prior_factor_bars(date(2025, 6, 10), ["NEW.SZ"], 5)
    assert scanned_years == [2025]
    assert result["ts_code"].to_list() == ["NEW.SZ", "NEW.SZ"]


def test_new_multifactor_builtins_and_med_amount_pass_truncation_guard() -> None:
    registry = FactorRegistry()
    ids = ("implied_circ_mv_20d", "roe_ann", "ocf_to_bv", "ocf_to_eps")
    for fid in ids:
        assert fid in {m.id for m in registry.all_metadata()}
        factor_registry._assert_causal(registry._factors[fid])

    # Confirm med_amount_20d and implied_circ_mv_20d use circ_mv fallback cleanly
    daily = _market(30).with_columns(
        circ_mv=pl.lit(None, dtype=pl.Float64),
        pre_close=pl.col("close"),
        up_limit=pl.col("close") * 1.1,
        down_limit=pl.col("close") * 0.9,
    )
    out = registry.compute(
        daily,
        ["implied_circ_mv_20d"],
        include_med_amount_20d=True,
    )
    assert "raw_implied_circ_mv_20d" in out.columns
    assert "med_amount_20d" in out.columns
    assert out["raw_implied_circ_mv_20d"][-1] is not None
def test_short_term_builtins_and_one_word_limit_up_filter() -> None:
    registry = FactorRegistry()
    for fid in (
        "ret_3d",
        "vol_ratio_3_20",
        "limit_up_count_10d",
        "intraday_strength_5d",
        "turnover_std_10d",
        "amp_5d",
        "ov_minus_id_10d",
        "corr_pv_10d",
    ):
        assert fid in {m.id for m in registry.all_metadata()}
        factor_registry._assert_causal(registry._factors[fid])

    days = [_DAY + timedelta(days=i) for i in range(12)]
    daily = pl.DataFrame(
        {
            "ts_code": ["000001.SZ"] * 12,
            "trade_date": days,
            "open": [10.0] * 10 + [11.0, 10.5],
            "high": [10.2] * 10 + [11.0, 11.0],
            "low": [9.8] * 10 + [11.0, 10.2],
            "close": [10.0] * 10 + [11.0, 11.0],
            "pre_close": [10.0] * 12,
            "adj_factor": [1.0] * 12,
            "volume": [1000.0] * 12,
            "amount": [10_000.0] * 12,
            "turnover_rate": [2.0] * 12,
            "total_mv": [1e9] * 12,
            "circ_mv": [1e9] * 12,
            "up_limit": [11.0] * 12,
            "down_limit": [9.0] * 12,
            "is_suspended": [False] * 12,
            "is_st": [False] * 12,
        }
    )
    out = registry.compute(
        daily,
        ["limit_up_count_10d"],
        include_one_word_limit_up=True,
    )
    assert out["is_one_word_limit_up"][10] is True
    assert out["is_one_word_limit_up"][11] is False
    assert out["raw_limit_up_count_10d"][-1] == pytest.approx(2.0)


def test_corr_pv_10d_is_invariant_to_stock_split() -> None:
    registry = FactorRegistry()
    days = [_DAY + timedelta(days=i) for i in range(20)]

    def build(do_split: bool) -> pl.DataFrame:
        rows: list[dict[str, object]] = []
        for idx, day in enumerate(days):
            adj_price = 20.0 + idx * 0.5
            adj_vol = 1000.0 + (idx % 5) * 100.0
            factor = 2.0 if (do_split and idx >= 12) else 1.0
            close = adj_price / factor
            volume = adj_vol * factor
            rows.append(
                {
                    "ts_code": "000001.SZ",
                    "trade_date": day,
                    "open": close,
                    "high": close * 1.01,
                    "low": close * 0.99,
                    "close": close,
                    "pre_close": close,
                    "adj_factor": factor,
                    "volume": volume,
                    "amount": close * volume,
                    "turnover_rate": 2.0,
                    "total_mv": 1e9,
                    "circ_mv": 1e9,
                    "up_limit": close * 1.1,
                    "down_limit": close * 0.9,
                    "is_suspended": False,
                    "is_st": False,
                }
            )
        return pl.DataFrame(rows)

    no_split = registry.compute(build(False), ["corr_pv_10d"])["raw_corr_pv_10d"][-1]
    with_split = registry.compute(build(True), ["corr_pv_10d"])["raw_corr_pv_10d"][-1]
    assert no_split is not None and with_split is not None
    assert abs(with_split - no_split) < 1e-12


def test_industry_amt_share_pct_is_strictly_causal() -> None:
    days = [_DAY + timedelta(days=i) for i in range(12)]
    stocks = pl.DataFrame(
        {
            "ts_code": ["000001.SZ", "000002.SZ", "000003.SZ"],
            "industry_l1": ["电子", "银行", "医药"],
        }
    )
    rows: list[dict[str, object]] = []
    for i, d in enumerate(days):
        # Day 0..8: 电子 dominates turnover; day 9..11: 医药 surges
        amts = (
            (500.0, 200.0, 100.0)
            if i < 9
            else (100.0, 100.0, 2000.0)
        )
        for code, amt in zip(
            ["000001.SZ", "000002.SZ", "000003.SZ"], amts, strict=True
        ):
            rows.append(
                {
                    "ts_code": code,
                    "trade_date": d,
                    "amount": amt,
                    "is_suspended": False,
                    "is_st": False,
                }
            )
    daily = pl.DataFrame(rows)
    full = factor_registry.compute_industry_amt_share_pct(daily, stocks)
    day6 = full.filter(pl.col("trade_date") == days[6]).sort(
        "industry_amt_share_pct", descending=True
    )
    assert day6["industry_l1"][0] == "电子"
    assert day6["industry_amt_share_pct"][0] == pytest.approx(1.0)
    cutoff = days[7]
    truncated = factor_registry.compute_industry_amt_share_pct(
        daily.filter(pl.col("trade_date") <= cutoff), stocks
    )
    assert_frame_equal(
        full.filter(pl.col("trade_date") <= cutoff).sort(
            ["industry_l1", "trade_date"]
        ),
        truncated.sort(["industry_l1", "trade_date"]),
    )


def test_ocf_to_eps_masks_non_positive_net_profit() -> None:
    registry = FactorRegistry()
    market = _market(5, "000001.SZ")
    fin = _financial().with_columns(pl.lit(-10.0).alias("net_profit_cum"))
    out = registry.compute(market, ["ocf_to_eps"], financial=fin)
    assert out["raw_ocf_to_eps"].null_count() == out.height


def test_industry_amt_share_pct_normalizes_headcount_bias() -> None:
    days = [_DAY + timedelta(days=i) for i in range(6)]
    codes = [f"0000{i:02d}.SZ" for i in range(11)]
    # 10 stocks in big industry (each 100 amt -> total 1000, avg 100)
    # 1 stock in small hot industry (300 amt -> total 300, avg 300)
    stocks = pl.DataFrame(
        {
            "ts_code": codes,
            "industry_l1": ["大行业"] * 10 + ["小主线"],
        }
    )
    rows = [
        {
            "ts_code": code,
            "trade_date": d,
            "amount": 100.0 if i < 10 else 300.0,
            "is_suspended": False,
            "is_st": False,
        }
        for d in days
        for i, code in enumerate(codes)
    ]
    out = factor_registry.compute_industry_amt_share_pct(pl.DataFrame(rows), stocks)
    day5 = out.filter(pl.col("trade_date") == days[5]).sort(
        "industry_amt_share_pct", descending=True
    )
    assert day5["industry_l1"][0] == "小主线"
    assert day5["industry_amt_share_pct"][0] == pytest.approx(1.0)


