import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from quant_engine.backtest.labels import build_labels, prepare_quotes
from quant_engine.backtest.portfolio import (
    PortfolioSettings,
    default_regime_rebalance,
    rebalance_interval,
    simulate_portfolio,
)
from quant_engine.backtest.run import (
    _rank_signals,
    run_backtest,
    validate_ranked_signals,
)
from quant_engine.config import WorkspaceConfig, initialize_workspace
from quant_engine.data.store import ParquetStore
from quant_engine.factors.registry import FactorRegistry
from quant_engine.regime.classifier import MarketRegime, refresh_market_regime
from quant_engine.strategy.router import StrategyRouter
from quant_engine.strategy.schema import (
    BUILTIN_STRATEGIES,
    StrategyConfig,
    load_strategy,
)

_ZERO = PortfolioSettings(slippage_bps=0, commission_rate=0, stamp_duty_rate=0)
_LARGE = "BULL_LARGE"
_RISK = "BEAR_RISK_OFF"


def _dates(count: int) -> tuple[date, ...]:
    return tuple(date(2025, 1, 2) + timedelta(days=i) for i in range(count))


def _bars(
    count: int,
    tickers: str = "A",
    overrides: dict[tuple[int, str], dict[str, Any]] | None = None,
    *,
    omit: set[tuple[int, str]] | None = None,
) -> pl.DataFrame:
    result = []
    for i, day in enumerate(_dates(count)):
        for code in tickers:
            if omit is not None and (i, code) in omit:
                continue
            row = {
                "ts_code": code,
                "trade_date": day,
                "open": 10.0,
                "close": 10.0,
                "adj_factor": 1.0,
                "is_suspended": False,
                "volume": 1000.0,
                "up_limit": 11.0,
                "down_limit": 9.0,
            }
            row.update((overrides or {}).get((i, code), {}))
            result.append(row)
    return pl.DataFrame(result)


def _signals(
    count: int, entries: dict[int, str], sizes: dict[int, int] | None = None
) -> tuple[pl.DataFrame, pl.DataFrame]:
    days = _dates(count)
    ranked = pl.DataFrame(
        [
            (days[session], code, rank)
            for session, codes in entries.items()
            for rank, code in enumerate(codes, start=1)
        ],
        schema={"trade_date": pl.Date, "ts_code": pl.String, "rank_no": pl.Int32},
        orient="row",
    )
    plans = pl.DataFrame(
        [
            (
                days[session],
                _LARGE if (slots := (sizes or {}).get(session, 1)) else _RISK,
                slots,
            )
            for session in entries.keys() | (sizes or {}).keys()
        ],
        schema={
            "trade_date": pl.Date,
            "confirmed_regime": pl.String,
            "top_k": pl.Int32,
        },
        orient="row",
    )
    return ranked, plans


def _simulate(
    bars: pl.DataFrame,
    count: int,
    entries: dict[int, str],
    sizes: dict[int, int] | None = None,
    *,
    stocks: pl.DataFrame | None = None,
    settings: PortfolioSettings = _ZERO,
    factor_coverage_summary: dict[str, dict[str, float | int | None]] | None = None,
) -> Any:
    ranked, plans = _signals(count, entries, sizes)
    dates = _dates(count)
    return simulate_portfolio(
        prepare_quotes(bars, dates),
        ranked,
        plans,
        dates,
        start=dates[0],
        end=dates[-1],
        stocks=stocks,
        settings=settings,
        factor_coverage_summary=factor_coverage_summary,
    )


def test_tc02_buys_next_open_instead_of_signal_close() -> None:
    result = _simulate(
        _bars(3, overrides={(1, "A"): {"open": 10.80}}),
        3,
        {0: "A"},
        settings=PortfolioSettings(),
    )
    assert result.trades["trade_date"].to_list() == [_dates(3)[1]]
    assert result.trades["fill_price"].to_list() == pytest.approx([10.8 * 1.001])


@pytest.mark.parametrize("both_blocked", [False, True])
def test_tc03_limit_up_uses_next_rank_but_never_exceeds_scan(
    both_blocked: bool,
) -> None:
    overrides = {(1, "A"): {"open": 11.0}}
    if both_blocked:
        overrides[(1, "B")] = {"open": 11.0}
    result = _simulate(_bars(3, "ABC", overrides), 3, {0: "ABC"})
    assert result.audit["blocked_buy_limit_up"] == (2 if both_blocked else 1)
    assert result.trades["ts_code"].to_list() == ([] if both_blocked else ["B"])


def test_tc04_limit_down_keeps_pending_until_an_open_above_the_limit() -> None:
    locked = {"open": 9.0, "close": 9.0}
    bars = _bars(5, overrides={(2, "A"): locked, (3, "A"): locked})
    result = _simulate(bars, 5, {0: "A", 2: "A", 3: "A"}, {1: 0})
    assert result.daily_nav["pending_sells"].to_list() == [0, 0, 1, 1, 0]
    assert result.audit["blocked_sell_limit_down"] == 2
    assert result.trades["side"].to_list() == ["BUY", "SELL"]
    assert result.trades["trade_date"].to_list()[-1] == _dates(5)[4]
    assert result.audit["entry_regime_attribution"] == {
        _LARGE: {"closed": 1, "open": 0, "realized_pnl": 0.0}
    }


def test_tc05_suspension_marks_at_last_valid_close_and_realizes_gap() -> None:
    suspended = {"is_suspended": True, "volume": 0.0, "close": 70.0}
    bars = _bars(
        5,
        overrides={
            (2, "A"): suspended,
            (3, "A"): suspended,
            (4, "A"): {"open": 8.0, "down_limit": 7.0},
        },
    )
    result = _simulate(bars, 5, {0: "A"}, {1: 0})
    assert result.daily_nav["nav"].to_list() == pytest.approx([1, 1, 1, 1, 0.8])
    assert result.audit["blocked_sell_suspended"] == 2


def test_tc06_split_keeps_adjusted_shares_and_equity_constant() -> None:
    split = {
        "open": 5.0,
        "close": 5.0,
        "adj_factor": 2.0,
        "up_limit": 5.5,
        "down_limit": 4.5,
    }
    bars = _bars(4, overrides={(2, "A"): split, (3, "A"): split})
    result = _simulate(bars, 4, {0: "A"})
    assert result.daily_nav["nav"].to_list() == pytest.approx([1] * 4, abs=1e-9)
    assert result.trades["adj_shares"].to_list() == [10_000.0]


def test_tc07_close_circuit_breaker_only_sells_on_next_open() -> None:
    result = _simulate(_bars(4), 4, {0: "A"}, {1: 0})
    assert result.trades["side"].to_list() == ["BUY", "SELL"]
    assert result.trades["trade_date"].to_list() == list(_dates(4)[1:3])
    assert result.trades["signal_date"].to_list() == list(_dates(4)[:2])


def test_tc08_turnover_costs_conserve_cash_to_the_cent() -> None:
    settings = PortfolioSettings()
    result = _simulate(_bars(4), 4, {0: "A"}, {1: 0}, settings=settings)
    buy_value = settings.initial_cash / (1 + settings.commission_rate)
    sell_value = buy_value / 1.001 * 0.999
    expected = sell_value * (1 - settings.commission_rate - settings.stamp_duty_rate)
    assert result.daily_nav["cash"][-1] == pytest.approx(expected, abs=0.01)
    assert result.trades["stamp_duty"].to_list() == pytest.approx(
        [0.0, sell_value * settings.stamp_duty_rate]
    )
    assert sum(result.trades["cash_change"]) + settings.initial_cash == pytest.approx(
        expected, abs=0.01
    )
    attribution = result.audit["entry_regime_attribution"][_LARGE]
    assert attribution["realized_pnl"] == pytest.approx(
        expected - settings.initial_cash
    )
    assert attribution["closed"] == 1
    assert attribution["open"] == 0


def test_audit_summarizes_costs_turnover_signal_days_and_factor_coverage() -> None:
    coverage: dict[str, dict[str, float | int | None]] = {
        "rps_20d": {"average": 0.8, "minimum": 0.5, "sample_days": 3}
    }
    result = _simulate(
        _bars(4),
        4,
        {0: "A"},
        {1: 0, 2: 1},
        settings=PortfolioSettings(),
        factor_coverage_summary=coverage,
    )

    assert result.audit["total_commission"] == pytest.approx(
        result.trades["commission"].sum()
    )
    assert result.audit["total_stamp_duty"] == pytest.approx(
        result.trades["stamp_duty"].sum()
    )
    expected_slippage = sum(
        abs(fill - opening) * shares
        for opening, fill, shares in result.trades.select(
            "raw_open", "fill_price", "adj_shares"
        ).iter_rows()
        if opening is not None
    )
    assert result.audit["estimated_slippage_cost"] == pytest.approx(expected_slippage)
    assert result.audit["total_turnover"] == pytest.approx(
        result.trades["gross_value"].sum() / result.daily_nav["equity"].mean()
    )
    assert result.audit["active_signal_days"] == 1
    assert result.audit["empty_signal_days"] == 1
    assert result.audit["factor_coverage_summary"] == coverage


def test_tc09_delisting_settles_the_last_valid_close_at_a_haircut() -> None:
    bars = _bars(
        5,
        overrides={
            (2, "A"): {"open": 9.0, "close": 9.0},
            (3, "A"): {"open": 8.0, "close": 8.0, "down_limit": 8.0},
        },
        omit={(4, "A")},
    )
    stocks = pl.DataFrame({"ts_code": ["A"], "delist_date": [_dates(5)[4]]})
    settings = PortfolioSettings(
        slippage_bps=0, commission_rate=0, stamp_duty_rate=0, delist_haircut=0.25
    )
    result = _simulate(bars, 5, {0: "A"}, {1: 0}, stocks=stocks, settings=settings)
    assert result.trades["reason"].to_list()[-1] == "DELIST"
    assert result.daily_nav["nav"].to_list() == pytest.approx([1, 1, 0.9, 0.8, 0.6])
    assert result.audit["delist_liquidations"] == 1


def test_lot_and_minimum_commission_apply_to_raw_share_count() -> None:
    settings = PortfolioSettings(
        initial_cash=1200.0, lot_size_100=True, minimum_commission=5.0, slippage_bps=0
    )
    bars = _bars(3, overrides={(1, "A"): {"adj_factor": 2.0}})
    result = _simulate(bars, 3, {0: "A"}, settings=settings)
    assert result.trades["adj_shares"].to_list() == [50.0]
    assert result.trades["gross_value"].to_list() == [1000.0]
    assert result.trades["commission"].to_list() == [5.0]
    assert result.daily_nav["cash"][-1] == 195.0


def test_labels_keep_next_open_but_find_the_first_resume_and_settle_delistings() -> (
    None
):
    dates = _dates(7)
    bars = _bars(
        7,
        "ABC",
        {
            (1, "A"): {"open": 11.0},
            (4, "A"): {"is_suspended": True, "volume": 0.0},
            (5, "A"): {"open": 12.0},
            (1, "B"): {"is_suspended": True, "volume": 0.0},
            (3, "C"): {"close": 8.0, "adj_factor": 2.0},
        },
        omit={(j, "C") for j in range(4, 7)} | {(4, "B")},
    )
    stocks = pl.DataFrame({"ts_code": ["C"], "delist_date": [dates[4]]})
    result = build_labels(prepare_quotes(bars, dates), dates, stocks).filter(
        pl.col("trade_date") == dates[0]
    )
    assert result["entry_tradable"].to_list() == [False, False, True]
    assert result["return_3"].to_list() == pytest.approx([12 / 11 - 1, 0, 16 / 10 - 1])


def _write_workbench(root: Path, count: int) -> WorkspaceConfig:
    config = WorkspaceConfig(root, {}, None)
    store = ParquetStore(config.data_dir)
    bars = (
        _bars(count, "ABCDE")
        .with_columns(
            close=(pl.col("trade_date") - _dates(1)[0]).dt.total_days() * 0.02 + 10,
        )
        .with_columns(
            open=pl.col("close"),
            high=pl.col("close"),
            low=pl.col("close"),
            pre_close=pl.col("close") - 0.02,
            amount=1000 * pl.col("close"),
            up_limit=pl.col("close") * 1.1,
            down_limit=pl.col("close") * 0.9,
            is_st=pl.lit(False),
        )
    )
    indices = pl.DataFrame(
        [
            (code, day, 100 * (1 + growth) ** index)
            for index, day in enumerate(_dates(count))
            for code, growth in (("000300.SH", 0.008), ("000852.SH", 0.003))
        ],
        schema={"index_code": pl.String, "trade_date": pl.Date, "close": pl.Float64},
        orient="row",
    )
    for table, frame, year in (
        ("daily_bars", bars, 2025),
        ("index_daily", indices, None),
        ("trade_calendar", pl.DataFrame({"trade_date": _dates(count)}), None),
    ):
        schema = store.schema(table)
        ready = frame.with_columns(
            pl.lit(None, dtype=dtype).alias(name)
            for name, dtype in schema.items()
            if name not in frame.columns
        )
        store.write(table, ready.select(schema.names()), year=year)
    return config


def test_mf_builtins_and_sell_rank_buffer(tmp_path: Path) -> None:
    registry = FactorRegistry()
    mf = load_strategy(BUILTIN_STRATEGIES / "a_share_mf_focus_v3.yaml", registry)
    st = load_strategy(BUILTIN_STRATEGIES / "a_share_st_focus_v2.yaml", registry)
    assert rebalance_interval(mf.id) == 20
    assert rebalance_interval(mf.id, 7) == 7
    assert rebalance_interval(st.id) == 5
    assert rebalance_interval("custom_alpha") == 5
    assert default_regime_rebalance(mf.id) is True
    assert default_regime_rebalance(mf.id, False) is False
    assert default_regime_rebalance(st.id) is True
    assert default_regime_rebalance("custom_alpha") is True
    assert all(
        b.top_k == 5 and b.sell_rank_buffer == 25
        for b in mf.sub_strategies.values()
    )
    assert st.sub_strategies["bull_all_a"].top_k == 3
    assert st.sub_strategies["defensive_main"].top_k == 2
    # Verify sell_rank_buffer retains a held stock ranked between top_k and buffer.
    days = _dates(6)
    bars_rows = []
    for code in ("000001.SZ", "000002.SZ", "000003.SZ"):
        for d in days:
            bars_rows.append(
                {
                    "ts_code": code,
                    "trade_date": d,
                    "open": 10.0,
                    "close": 10.0,
                    "adj_factor": 1.0,
                    "volume": 1000.0,
                    "is_suspended": False,
                    "up_limit": 11.0,
                    "down_limit": 9.0,
                }
            )
    market = prepare_quotes(pl.DataFrame(bars_rows), days)
    ranked = pl.DataFrame(
        {
            "trade_date": [d for d in days for _ in range(3)],
            "rank_no": pl.Series([2, 1, 3] * len(days), dtype=pl.Int32),
            "ts_code": ["000001.SZ", "000002.SZ", "000003.SZ"] * len(days),
            "total_score": [80.0, 90.0, 70.0] * len(days),
        }
    ).with_columns(
        rank_no=pl.when(pl.col("trade_date") == days[0])
        .then(
            pl.when(pl.col("ts_code") == "000001.SZ")
            .then(pl.lit(1, dtype=pl.Int32))
            .when(pl.col("ts_code") == "000002.SZ")
            .then(pl.lit(2, dtype=pl.Int32))
            .otherwise(pl.lit(3, dtype=pl.Int32))
        )
        .otherwise(pl.col("rank_no"))
    )
    plans = pl.DataFrame(
        {
            "trade_date": days,
            "confirmed_regime": ["BULL_LARGE"] * len(days),
            "top_k": pl.Series([1] * len(days), dtype=pl.Int32),
            "sell_rank_buffer": pl.Series([2] * len(days), dtype=pl.Int32),
        }
    )
    sim = simulate_portfolio(
        market,
        ranked,
        plans,
        days,
        start=days[0],
        end=days[-1],
        settings=PortfolioSettings(rebalance_period_days=1),
    )
    # 000001.SZ starts rank 1 (bought), slips to rank 2 (within buffer=2) -> NOT sold!
    sells = sim.trades.filter(pl.col("side") == "SELL")
    assert sells.height == 0
    assert sim.trades["ts_code"].to_list() == ["000001.SZ"]


def test_regime_change_rebalances_only_when_branch_changes() -> None:
    days = _dates(6)
    rows = []
    for code in ("000001.SZ", "000002.SZ"):
        for day in days:
            rows.append(
                {
                    "ts_code": code,
                    "trade_date": day,
                    "open": 10.0,
                    "close": 10.0,
                    "adj_factor": 1.0,
                    "volume": 1000.0,
                    "is_suspended": False,
                    "up_limit": 11.0,
                    "down_limit": 9.0,
                }
            )
    market = prepare_quotes(pl.DataFrame(rows), days)
    ranked = pl.DataFrame(
        {
            "ts_code": ["000001.SZ", "000002.SZ"] * len(days),
            "trade_date": [day for day in days for _ in range(2)],
            "rank_no": pl.Series(
                [1, 2] + [2, 1] * (len(days) - 1),
                dtype=pl.Int32,
            ),
            "total_score": [90.0, 80.0] + [70.0, 95.0] * (len(days) - 1),
        }
    )
    settings = PortfolioSettings(
        rebalance_period_days=10, rebalance_on_regime_change=True
    )

    # Case A: regime flips across days, same branch -> no off-schedule rebalance.
    same_branch_plans = pl.DataFrame(
        {
            "trade_date": days,
            "confirmed_regime": [
                "BULL_LARGE",
                "BULL_LARGE",
                "OSC_SMALL",
                "OSC_SMALL",
                "BEAR_RISK_OFF",
                "BEAR_RISK_OFF",
            ],
            "branch": ["all_weather"] * len(days),
            "top_k": pl.Series([1] * len(days), dtype=pl.Int32),
        }
    )
    same_sim = simulate_portfolio(
        market,
        ranked,
        same_branch_plans,
        days,
        start=days[0],
        end=days[-1],
        settings=settings,
    )
    assert same_sim.trades.filter(pl.col("side") == "SELL").height == 0
    assert same_sim.trades["ts_code"].to_list() == ["000001.SZ"]

    # Case B: regime flips AND routed branch changes on day 2 -> rebalance on day 3.
    diff_branch_plans = pl.DataFrame(
        {
            "trade_date": days,
            "confirmed_regime": [
                "BULL_LARGE",
                "BULL_LARGE",
                "OSC_SMALL",
                "OSC_SMALL",
                "OSC_SMALL",
                "OSC_SMALL",
            ],
            "branch": [
                "bull_small",
                "bull_small",
                "osc_large",
                "osc_large",
                "osc_large",
                "osc_large",
            ],
            "top_k": pl.Series([1] * len(days), dtype=pl.Int32),
        }
    )
    diff_sim = simulate_portfolio(
        market,
        ranked,
        diff_branch_plans,
        days,
        start=days[0],
        end=days[-1],
        settings=settings,
    )
    assert diff_sim.trades.select("trade_date", "side", "ts_code").rows() == [
        (days[1], "BUY", "000001.SZ"),
        (days[3], "SELL", "000001.SZ"),
        (days[3], "BUY", "000002.SZ"),
    ]

    # Case C: legacy plans without branch column fall back to confirmed_regime.
    legacy_plans = diff_branch_plans.drop("branch")
    legacy_sim = simulate_portfolio(
        market,
        ranked,
        legacy_plans,
        days,
        start=days[0],
        end=days[-1],
        settings=settings,
    )
    assert legacy_sim.trades.select("trade_date", "side", "ts_code").rows() == [
        (days[1], "BUY", "000001.SZ"),
        (days[3], "SELL", "000001.SZ"),
        (days[3], "BUY", "000002.SZ"),
    ]


def test_macro_routes_apply_branch_universe_filters_in_backtest_and_router(
    tmp_path: Path,
) -> None:
    registry = FactorRegistry()
    strategy = load_strategy(BUILTIN_STRATEGIES / "a_share_mf_focus_v3.yaml", registry)
    days = _dates(25)
    stocks = pl.DataFrame(
        {
            "ts_code": ["600001.SH", "300001.SZ"],
            "name": ["主板样本", "创业板样本"],
            "exchange": ["SH", "SZ"],
            "board": ["MAIN", "CHINEXT"],
            "industry_l1": ["制造", "科技"],
            "list_date": [date(2010, 1, 1), date(2010, 1, 1)],
            "delist_date": pl.Series([None, None], dtype=pl.Date),
            "is_delisted": [False, False],
        }
    )
    bar_rows = []
    val_rows = []
    for code, turn in (("600001.SH", 2.0), ("300001.SZ", 1.0)):
        for day in days:
            bar_rows.append(
                {
                    "ts_code": code,
                    "trade_date": day,
                    "open": 10.0,
                    "high": 10.2,
                    "low": 9.8,
                    "close": 10.0,
                    "pre_close": 10.0,
                    "adj_factor": 1.0,
                    "volume": 5_000_000.0,
                    "amount": 50_000_000.0,
                    "turnover_rate": turn,
                    "total_mv": 10_000_000_000.0,
                    "circ_mv": 8_000_000_000.0,
                    "up_limit": 11.0,
                    "down_limit": 9.0,
                    "is_suspended": False,
                    "is_st": False,
                }
            )
            val_rows.append({"ts_code": code, "trade_date": day, "pe_ttm": 10.0})
    daily = pl.DataFrame(bar_rows)
    valuation = pl.DataFrame(val_rows)
    regimes = pl.DataFrame(
        {
            "trade_date": days[-2:],
            "confirmed_regime": ["OSC_SMALL", "OSC_SMALL"],
        }
    )
    macro_regimes = pl.DataFrame(
        {
            "trade_date": days[-2:],
            "macro_regime": ["MACRO_BULL", "MACRO_DEFENSIVE"],
        }
    )
    ranked, plans, _ = _rank_signals(
        strategy,
        registry,
        regimes,
        daily,
        None,
        valuation,
        stocks,
        macro_regimes=macro_regimes,
    )
    assert plans["branch"].to_list() == ["bull_all_a", "defensive_main"]
    bull_codes = set(
        ranked.filter(pl.col("trade_date") == days[-2])["ts_code"].to_list()
    )
    def_codes = set(
        ranked.filter(pl.col("trade_date") == days[-1])["ts_code"].to_list()
    )
    assert bull_codes == {"600001.SH", "300001.SZ"}
    assert def_codes == {"600001.SH"}

    # Verify StrategyRouter.screen_day applies the same macro/branch filtering.
    store = ParquetStore(tmp_path / "data")
    store.write("stock_basic", stocks.cast(store.schema("stock_basic")))
    for year in sorted({d.year for d in days}):
        part = daily.filter(pl.col("trade_date").dt.year() == year)
        store.write("daily_bars", part.cast(store.schema("daily_bars")), year=year)
    store.write("valuation_daily", valuation.cast(store.schema("valuation_daily")))
    store.write("trade_calendar", pl.DataFrame({"trade_date": days}))
    store.write(
        "index_daily",
        pl.DataFrame(
            {
                "index_code": ["000985.CSI"] * len(days),
                "trade_date": days,
                "open": [4000.0] * len(days),
                "high": [4010.0] * len(days),
                "low": [3990.0] * len(days),
                "close": [4000.0] * len(days),
                "pct_chg": [0.0] * len(days),
                "amount": [1e11] * len(days),
            }
        ).cast(store.schema("index_daily")),
    )
    store.write(
        "market_regime_daily",
        pl.DataFrame(
            {
                "trade_date": days,
                "raw_regime": ["OSC_SMALL"] * len(days),
                "confirmed_regime": ["OSC_SMALL"] * len(days),
                "is_circuit_breaker": [False] * len(days),
                "days_in_regime": pl.Series([1] * len(days), dtype=pl.Int32),
                "cooldown_remaining": pl.Series([0] * len(days), dtype=pl.Int32),
                "confidence_score": [1.0] * len(days),
                "breadth_ma20": [0.4] * len(days),
                "comp_idx_dev": [0.0] * len(days),
                "comp_ma20_slope": [0.0] * len(days),
                "style_spread_20d": [0.0] * len(days),
                "mkt_amt_ratio": [1.0] * len(days),
                "panic_drop_ratio": [0.0] * len(days),
            }
        ).cast(store.schema("market_regime_daily")),
    )
    router = StrategyRouter(strategy, registry)
    def_screen = router.screen_day(store, days[-1])
    assert def_screen.route is not None
    assert def_screen.route.active_sub_strategy == "defensive_main"
    assert set(def_screen.ranking["ts_code"].to_list()) == {"600001.SH"}

    bull_screen = router.screen_day(store, days[-1], manual_override="BULL_LARGE")
    assert bull_screen.route is not None
    assert bull_screen.route.active_sub_strategy == "bull_all_a"
    assert set(bull_screen.ranking["ts_code"].to_list()) == {"600001.SH", "300001.SZ"}


def test_screen_and_backtest_keep_bull_route_through_prolonged_neutral_market(
    tmp_path: Path,
) -> None:
    days = _dates(322)
    config = _write_workbench(tmp_path, len(days))
    store = ParquetStore(config.data_dir)
    index = store.read("index_daily")
    plateau = index.filter(pl.col("trade_date") == days[70]).select(
        "index_code", pl.col("close").alias("plateau")
    )
    index = (
        index.join(plateau, on="index_code")
        .with_columns(
            pl.when(pl.col("trade_date") > days[70])
            .then("plateau")
            .otherwise("close")
            .alias("close")
        )
        .drop("plateau")
    )
    store.write("index_daily", index)
    refresh_market_regime(store)
    strategy = StrategyConfig.model_validate(
        {
            "id": "deadband",
            "version": "1",
            "routes": {
                state.value: ("bull" if state == MarketRegime.BULL_LARGE else "cash")
                for state in MarketRegime
            },
            "sub_strategies": {
                "bull": {"top_k": 1, "factors": [{"id": "rps_20d", "weight": 1.0}]},
                "cash": {"top_k": 0, "factors": []},
            },
        }
    )
    registry = FactorRegistry()
    day = days[-2]
    screened = StrategyRouter(strategy, registry).screen_day(store, day)
    assert screened.route and screened.route.effective_regime == MarketRegime.BULL_LARGE
    top = screened.candidates.item(0, "ts_code")
    pinned = (config.data_dir / "CURRENT").read_text(encoding="ascii")

    def publish_during_scoring(_: float, stage: str, __: str) -> None:
        if stage == "SCORING":
            store.write("index_daily", index)

    run = run_backtest(
        config,
        strategy,
        registry,
        day,
        days[-1],
        progress_callback=publish_during_scoring,
    )
    assert (config.data_dir / "CURRENT").read_text(encoding="ascii") != pinned
    audit = json.loads((run.artifact_dir / "audit_summary.json").read_bytes())
    assert audit["market_generation"] == pinned
    assert run.ranking.filter(pl.col("trade_date") == day).item(0, "ts_code") == top
    buys = run.validation.portfolio.trades.filter(pl.col("side") == "BUY")
    assert buys.select("signal_date", "trade_date", "ts_code").rows() == [
        (day, days[-1], top)
    ]


def test_tc01_prefix_consistency_and_workspace_artifacts(tmp_path: Path) -> None:
    strategy = StrategyConfig.model_validate(
        {
            "id": "prefix",
            "version": "1",
            "routes": {
                state: "score"
                for state in (
                    "BULL_LARGE",
                    "BULL_SMALL",
                    "OSC_LARGE",
                    "OSC_SMALL",
                    "BEAR_RISK_OFF",
                )
            },
            "sub_strategies": {
                "score": {"top_k": 2, "factors": [{"id": "rps_20d", "weight": 1.0}]}
            },
        }
    )
    registry = FactorRegistry()
    days = _dates(120)
    full = run_backtest(
        _write_workbench(tmp_path / "full", 120), strategy, registry, days[25], days[-1]
    )
    short = run_backtest(
        _write_workbench(tmp_path / "short", 90), strategy, registry, days[25], days[89]
    )
    assert short.ranking.height > 0 and short.validation.portfolio.trades.height > 0
    for left, right, keys in (
        (full.ranking, short.ranking, ["trade_date", "ts_code"]),
        (
            full.validation.portfolio.trades,
            short.validation.portfolio.trades,
            ["trade_date", "ts_code"],
        ),
        (
            full.validation.portfolio.daily_nav,
            short.validation.portfolio.daily_nav,
            ["trade_date"],
        ),
    ):
        prefix = pl.col("trade_date") <= days[88]
        assert_frame_equal(
            left.filter(prefix).sort(keys),
            right.filter(prefix).sort(keys),
            abs_tol=1e-12,
            rel_tol=0,
        )
    assert {path.name for path in full.artifact_dir.iterdir()} == {
        "quantile_stats.parquet",
        "daily_nav.parquet",
        "trades.parquet",
        "audit_summary.json",
    }
    summary = json.loads(
        (full.artifact_dir / "audit_summary.json").read_text(encoding="utf-8")
    )
    assert summary["run_id"] == full.run_id
    assert summary["active_signal_days"] > 0
    assert summary["empty_signal_days"] == 0
    assert summary["total_commission"] >= 0
    assert summary["total_stamp_duty"] >= 0
    assert summary["estimated_slippage_cost"] >= 0
    assert summary["total_turnover"] > 0
    assert summary["factor_coverage_summary"]["rps_20d"]["average"] > 0
    assert summary["factor_coverage_summary"]["rps_20d"]["warmup_low_days"] == 0
    # Force an active branch from the first bar, before regime warmup would end.
    _, _, coverage = _rank_signals(
        strategy,
        registry,
        pl.DataFrame({"trade_date": days, "confirmed_regime": [_LARGE] * len(days)}),
        _bars(120),
        None,
        None,
        pl.DataFrame(),
    )
    assert coverage["rps_20d"]["warmup_low_days"] == 20
    assert coverage["rps_20d"]["low_days"] == 20
    assert (
        summary["factor_coverage_summary"]["rps_20d"]["minimum"]
        <= summary["factor_coverage_summary"]["rps_20d"]["average"]
    )


def test_tc10_perfect_factor_returns_unit_monotonicity_and_rank_ic() -> None:
    days = _dates(26)
    bars = _bars(
        26,
        "ABCDE",
        {
            (i, code): {"open": 10 + i * (5 - rank) * 0.1, "up_limit": 50.0}
            for i in range(26)
            for rank, code in enumerate("ABCDE")
        },
    )
    ranked, plans = _signals(26, {i: "ABCDE" for i in range(10)})
    result = validate_ranked_signals(
        bars, ranked, plans, days, start=days[0], end=days[-1]
    )
    stats = result.quantile_stats
    assert set(stats["scope"]) == {"ALL", "REGIME", "YEAR"}
    assert set(stats["universe"]) == {"theoretical", "tradable"}
    assert stats["monotonicity"].to_list() == pytest.approx([1.0] * stats.height)
    assert stats["rank_ic"].to_list() == pytest.approx([1.0] * stats.height)


def test_limit_up_signal_remains_in_the_theoretical_quantile_only() -> None:
    dates = _dates(6)
    bars = _bars(6, "ABCDE", {(1, "A"): {"open": 11.0}, (4, "A"): {"open": 12.0}})
    ranked, plans = _signals(6, {0: "ABCDE"})
    outcome = validate_ranked_signals(
        bars, ranked, plans, dates, start=dates[0], end=dates[-1]
    )
    scope = outcome.quantile_stats.filter(
        (pl.col("scope") == "ALL") & (pl.col("horizon") == 3)
    )
    theoretical = scope.filter(pl.col("universe") == "theoretical")
    executable = scope.filter(pl.col("universe") == "tradable")
    assert theoretical["quantile"].to_list() == [1, 2, 3, 4, 5]
    assert executable["quantile"].to_list() == [2, 3, 4, 5]
    assert theoretical["mean_return"][0] == pytest.approx(12 / 11 - 1)
    assert outcome.portfolio.trades["ts_code"].to_list() == ["B"]


@pytest.mark.parametrize("offset", [0, 3])
def test_resumed_stock_ranks_like_same_day_screen_after_long_suspension(
    tmp_path: Path, offset: int
) -> None:
    days = _dates(322)
    config = _write_workbench(tmp_path, len(days))
    store = ParquetStore(config.data_dir)
    resumed = days[-2]
    ticker, date_col = pl.col("ts_code"), pl.col("trade_date")
    paused = (ticker == "A") & date_col.is_between(days[95], resumed, closed="left")
    bars = store.read("daily_bars").with_columns(
        is_suspended=paused,
        volume=pl.when(paused).then(0.0).otherwise("volume"),
        amount=pl.when(paused).then(0.0).otherwise("amount"),
    )
    store.write("daily_bars", bars, year=2025)
    refresh_market_regime(store)
    strategy = StrategyConfig.model_validate(
        {
            "id": "resumption",
            "version": "1",
            "routes": {state.value: "score" for state in MarketRegime},
            "sub_strategies": {
                "score": {"top_k": 1, "factors": [{"id": "rps_20d", "weight": 1.0}]}
            },
        }
    )
    registry = FactorRegistry()
    screen = StrategyRouter(strategy, registry).screen_day(store, resumed)
    expected = screen.ranking["ts_code"].to_list()
    assert expected == list("ABCDE")
    run = run_backtest(config, strategy, registry, days[-2 - offset], days[-1])
    assert run.ranking.filter(date_col == resumed)["ts_code"].to_list() == expected
    if not offset:
        trades = run.validation.portfolio.trades
        assert trades.select("trade_date", "ts_code").rows() == [(days[-1], "A")]


def test_long_suspension_to_later_delisting_settles_short_horizon_labels() -> None:
    from quant_engine.backtest.labels import build_labels, prepare_quotes

    days = _dates(16)
    overrides: dict[tuple[int, str], dict[str, object]] = {
        (i, "A"): {
            "open": 10.0,
            "close": 8.0 if i == 1 else 10.0,
            "is_suspended": i >= 2,
            "volume": 0.0 if i >= 2 else 1000.0,
        }
        for i in range(16)
    }
    bars = _bars(16, "A", overrides)
    stocks = pl.DataFrame(
        {"ts_code": ["A"], "delist_date": [days[12]], "is_delisted": [True]}
    )
    market = prepare_quotes(bars, days)
    labels = build_labels(market, days, stocks)
    day0 = labels.filter(pl.col("trade_date") == days[0])
    # Entered at day 1 (open=10.0, last close=8.0), suspended until delist at day 12.
    # Horizon 3/5 must settle at last valid close (8.0 -> -20%), not null.
    assert day0["return_3"][0] == pytest.approx(-0.2)
    assert day0["return_5"][0] == pytest.approx(-0.2)


def test_short_term_defaults_and_rule_based_exits() -> None:
    assert rebalance_interval("a_share_st_focus_v2") == 5
    assert rebalance_interval("a_share_st_focus_v2", 3) == 3
    assert default_regime_rebalance("a_share_st_focus_v2") is True

    days = _dates(10)
    # Stock A: steady price -> should hit MAX_HOLD at day 6 (bought at day 1 open).
    # Stock B: drops -9% on day 2 close -> should hit STOP_LOSS at day 3 open.
    # Stock C: rallies +12% on day 2, pulls back -7% on day 3 -> TRAILING_STOP day 4.
    overrides: dict[tuple[int, str], dict[str, object]] = {
        (2, "B"): {"close": 9.1, "open": 10.0, "down_limit": 8.0},
        (3, "B"): {"open": 9.1, "close": 9.1, "down_limit": 8.0},
        (2, "C"): {"close": 11.2, "open": 10.0, "up_limit": 12.0},
        (3, "C"): {"close": 10.3, "open": 11.0, "up_limit": 12.0},
        (4, "C"): {"open": 10.2, "close": 10.2, "up_limit": 12.0},
    }
    bars = _bars(10, "ABCD", overrides)
    market = prepare_quotes(bars, days)
    ranked = pl.DataFrame(
        [
            {
                "trade_date": day,
                "ts_code": code,
                "rank_no": idx + 1,
                "total_score": 100.0 - idx,
            }
            for day in days
            for idx, code in enumerate("ABCD")
        ]
    )
    plans = pl.DataFrame(
        {
            "trade_date": days,
            "confirmed_regime": ["BULL_LARGE"] * 10,
            "branch": ["bull"] * 10,
            "top_k": [3] * 10,
            "sell_rank_buffer": [3] * 10,
            "max_position_weight": [0.3334] * 10,
            "exit_mode": ["rules"] * 10,
            "max_holding_days": [5] * 10,
            "stop_loss_pct": [0.08] * 10,
            "trailing_stop_activate_pct": [0.10] * 10,
            "trailing_stop_drawdown_pct": [0.06] * 10,
        }
    )
    sim = simulate_portfolio(
        market,
        ranked,
        plans,
        days,
        start=days[0],
        end=days[-1],
        settings=PortfolioSettings(
            initial_cash=100_000.0,
            rebalance_period_days=1,
            rebalance_on_regime_change=True,
            slippage_bps=0.0,
            commission_rate=0.0,
            stamp_duty_rate=0.0,
        ),
    )
    sells = {
        (row["ts_code"], row["reason"]): row["trade_date"]
        for row in sim.trades.filter(pl.col("side") == "SELL").iter_rows(named=True)
    }
    assert sells[("B", "STOP_LOSS")] == days[3]
    assert sells[("C", "TRAILING_STOP")] == days[4]
    assert sells[("A", "MAX_HOLD")] == days[6]
    # A must not be rebought on the exact same open it was sold for MAX_HOLD.
    same_day_rebuy = sim.trades.filter(
        (pl.col("trade_date") == days[6])
        & (pl.col("ts_code") == "A")
        & (pl.col("side") == "BUY")
    )
    assert same_day_rebuy.is_empty()


def test_rule_mode_regime_exit_trim_and_weight_cap() -> None:
    days = _dates(6)
    bars = _bars(6, "ABC")
    market = prepare_quotes(bars, days)
    ranked = pl.DataFrame(
        [
            {
                "trade_date": day,
                "ts_code": code,
                "rank_no": idx + 1,
                "total_score": 100.0 - idx,
            }
            for day in days
            for idx, code in enumerate("ABC")
        ]
    )
    # Signal day 0: top_k=3 (buy ABC on day 1 open)
    # Signal day 1: top_k=2, max_weight=0.25 (trim 1 on day 2 open)
    # Signal day 2: top_k=0 (REGIME_EXIT remaining on day 3 open)
    # Signal day 3: top_k=2, max_weight=0.25 (buy 2 on day 4 open, ~50% cash kept)
    plans = pl.DataFrame(
        {
            "trade_date": days,
            "confirmed_regime": [
                "BULL_LARGE",
                "OSC_SMALL",
                "BEAR_RISK_OFF",
                "BEAR_RISK_OFF",
                "BEAR_RISK_OFF",
                "BEAR_RISK_OFF",
            ],
            "branch": ["bull", "osc", "cash", "bear", "bear", "bear"],
            "top_k": [3, 2, 0, 2, 2, 2],
            "sell_rank_buffer": [3, 2, 0, 2, 2, 2],
            "max_position_weight": [0.3334, 0.3334, None, 0.25, 0.25, 0.25],
            "exit_mode": ["rules", "rules", "rank", "rules", "rules", "rules"],
            "max_holding_days": [5, 5, None, 5, 5, 5],
            "stop_loss_pct": [0.08, 0.05, None, 0.05, 0.05, 0.05],
            "trailing_stop_activate_pct": [0.10, 0.06, None, 0.06, 0.06, 0.06],
            "trailing_stop_drawdown_pct": [0.06, 0.04, None, 0.04, 0.04, 0.04],
        }
    )
    sim = simulate_portfolio(
        market,
        ranked,
        plans,
        days,
        start=days[0],
        end=days[-1],
        settings=PortfolioSettings(
            initial_cash=100_000.0,
            rebalance_period_days=1,
            rebalance_on_regime_change=True,
            slippage_bps=0.0,
            commission_rate=0.0,
            stamp_duty_rate=0.0,
        ),
    )
    trim_rows = sim.trades.filter(
        (pl.col("trade_date") == days[2]) & (pl.col("reason") == "REGIME_TRIM")
    )
    assert trim_rows.height == 1
    exit_rows = sim.trades.filter(
        (pl.col("trade_date") == days[3]) & (pl.col("side") == "SELL")
    )
    assert exit_rows.height == 2
    assert sim.daily_nav.filter(pl.col("trade_date") == days[3])["positions"][0] == 0
    # Day 4 holds 2 positions capped at 25% each -> ~50% cash cushion.
    day4 = sim.daily_nav.filter(pl.col("trade_date") == days[4])
    assert day4["positions"][0] == 2
    assert day4["cash"][0] / day4["equity"][0] == pytest.approx(0.50, abs=0.02)


def test_short_term_strategy_end_to_end_backtest(
    workspace: Path,
) -> None:
    config = initialize_workspace()
    store = ParquetStore(config.data_dir)
    days = _dates(70)
    codes = ["600001.SH", "600002.SH", "600003.SH", "300001.SZ"]
    stocks = pl.DataFrame(
        {
            "ts_code": codes,
            "name": ["甲", "乙", "丙", "丁"],
            "exchange": ["SH", "SH", "SH", "SZ"],
            "board": ["MAIN", "MAIN", "MAIN", "CHINEXT"],
            "industry_l1": ["制造", "消费", "金融", "科技"],
            "list_date": [date(2015, 1, 1)] * 4,
            "delist_date": pl.Series([None] * 4, dtype=pl.Date),
            "is_delisted": [False] * 4,
        }
    )
    bar_rows: list[dict[str, object]] = []
    for idx, code in enumerate(codes):
        prev = 10.0 + idx
        for t, day in enumerate(days):
            close = round(prev * (1.008 + 0.002 * (idx % 2)), 2)
            up_lim = round(prev * 1.1, 2)
            dn_lim = round(prev * 0.9, 2)
            bar_rows.append(
                {
                    "ts_code": code,
                    "trade_date": day,
                    "open": prev,
                    "high": round(max(prev, close) * 1.01, 2),
                    "low": round(min(prev, close) * 0.99, 2),
                    "close": close,
                    "pre_close": prev,
                    "adj_factor": 1.0,
                    "volume": 10_000_000.0,
                    "amount": 120_000_000.0 + t * 1_000_000.0,
                    "turnover_rate": 3.0,
                    "total_mv": 10_000_000_000.0,
                    "circ_mv": 8_000_000_000.0,
                    "up_limit": up_lim,
                    "down_limit": dn_lim,
                    "is_suspended": False,
                    "is_st": False,
                }
            )
            prev = close
    index_rows: list[dict[str, object]] = []
    val_rows: list[dict[str, object]] = []
    for code in codes:
        for day in days:
            val_rows.append(
                {
                    "ts_code": code,
                    "trade_date": day,
                    "pe_ttm": 15.0,
                    "pb": None,
                    "ps_ttm": None,
                    "dv_ttm": None,
                    "total_mv": 10_000_000_000.0,
                    "circ_mv": 8_000_000_000.0,
                }
            )
    for index_code in ("000300.SH", "000852.SH"):
        for t, day in enumerate(days):
            val = 3000.0 * (1.004**t)
            index_rows.append(
                {
                    "index_code": index_code,
                    "trade_date": day,
                    "open": val,
                    "high": val * 1.005,
                    "low": val * 0.995,
                    "close": val,
                    "pct_chg": 0.4,
                    "amount": 1e11,
                }
            )
    store.write("stock_basic", stocks)
    store.write("daily_bars", pl.DataFrame(bar_rows), year=2025)
    store.write(
        "index_daily",
        pl.DataFrame(index_rows, schema=store.schema("index_daily")),
    )
    store.write(
        "valuation_daily",
        pl.DataFrame(val_rows, schema=store.schema("valuation_daily")),
    )
    store.write(
        "trade_calendar",
        pl.DataFrame(
            {"trade_date": list(days)}, schema=store.schema("trade_calendar")
        ),
    )
    refresh_market_regime(store)

    registry = FactorRegistry()
    strategy = load_strategy(
        BUILTIN_STRATEGIES / "a_share_st_focus_v2.yaml", registry
    )
    run = run_backtest(config, strategy, registry, days[40], days[-1])
    assert (run.artifact_dir / "audit_summary.json").is_file()
    summary = json.loads((run.artifact_dir / "audit_summary.json").read_text("utf-8"))
    assert summary["portfolio_settings"]["rebalance_period_days"] == 5
    assert max(run.validation.portfolio.daily_nav["positions"].to_list()) <= 3


def test_sentiment_hold_through_non_panic_and_panic_regime_exit() -> None:
    days = _dates(10)
    bars = _bars(10, "ABC")
    market = prepare_quotes(bars, days)
    ranked = pl.DataFrame(
        [
            {
                "trade_date": day,
                "ts_code": code,
                "rank_no": idx + 1,
                "total_score": 100.0 - idx,
            }
            for day in days
            for idx, code in enumerate("ABC")
        ]
    )
    # Day 0: ST_BULL_ACTIVE (top_k=2, max_hold=5) -> buy A, B on day 1 open
    # Days 1..4: quiet ST_CASH_DEFENSE (is_panic_veto=False) -> hold A, B, no new buys
    # Day 5: still quiet -> MAX_HOLD sells A, B on day 6 open
    # Day 6: ST_BULL_ACTIVE -> buy A, B on day 7 open
    # Day 7: panic ST_CASH_DEFENSE (is_panic_veto=True) -> REGIME_EXIT on day 8 open
    plans = pl.DataFrame(
        {
            "trade_date": days,
            "confirmed_regime": [
                "BULL_LARGE",
                "BEAR_RISK_OFF",
                "BEAR_RISK_OFF",
                "BEAR_RISK_OFF",
                "BEAR_RISK_OFF",
                "BEAR_RISK_OFF",
                "BULL_LARGE",
                "BULL_LARGE",
                "BEAR_RISK_OFF",
                "BEAR_RISK_OFF",
            ],
            "branch": [
                "bull",
                "cash",
                "cash",
                "cash",
                "cash",
                "cash",
                "bull",
                "cash",
                "cash",
                "cash",
            ],
            "top_k": [2, 0, 0, 0, 0, 0, 2, 0, 0, 0],
            "sell_rank_buffer": [2, 0, 0, 0, 0, 0, 2, 0, 0, 0],
            "max_position_weight": [
                0.3334,
                None,
                None,
                None,
                None,
                None,
                0.3334,
                None,
                None,
                None,
            ],
            "exit_mode": [
                "rules",
                "rank",
                "rank",
                "rank",
                "rank",
                "rank",
                "rules",
                "rank",
                "rank",
                "rank",
            ],
            "max_holding_days": [5, None, None, None, None, None, 5, None, None, None],
            "stop_loss_pct": [
                0.08,
                None,
                None,
                None,
                None,
                None,
                0.08,
                None,
                None,
                None,
            ],
            "trailing_stop_activate_pct": pl.Series([None] * 10, dtype=pl.Float64),
            "trailing_stop_drawdown_pct": pl.Series([None] * 10, dtype=pl.Float64),
            "is_panic_veto": [
                False,
                False,
                False,
                False,
                False,
                False,
                False,
                True,
                False,
                False,
            ],
        }
    )
    sim = simulate_portfolio(
        market,
        ranked,
        plans,
        days,
        start=days[0],
        end=days[-1],
        settings=PortfolioSettings(
            initial_cash=100_000.0,
            rebalance_period_days=1,
            rebalance_on_regime_change=True,
            slippage_bps=0.0,
            commission_rate=0.0,
            stamp_duty_rate=0.0,
        ),
    )
    sells = sim.trades.filter(pl.col("side") == "SELL")
    assert sells.filter(pl.col("reason") == "MAX_HOLD")["trade_date"].to_list() == [
        days[6],
        days[6],
    ]
    assert sells.filter(pl.col("reason") == "REGIME_EXIT")["trade_date"].to_list() == [
        days[8],
        days[8],
    ]
    assert sim.daily_nav.filter(pl.col("trade_date") == days[3])["positions"][0] == 2
    assert sim.daily_nav.filter(pl.col("trade_date") == days[8])["positions"][0] == 0


def test_sentiment_rank_mode_trims_worst_rank_and_exits_immediately() -> None:
    days = _dates(6)
    bars = _bars(6, "ABC")
    market = prepare_quotes(bars, days)
    # Day 0: ranks A=1, B=2, C=3 -> buy A, B, C on day 1 open
    # Day 2: ranks B=1, C=2, A=3, top_k 3->2 -> trim A (worst rank) on day 3 open
    # Day 3: top_k=0 (non-panic cash) -> immediate REGIME_EXIT of B, C on day 4 open
    ranked_rows = []
    for i, day in enumerate(days):
        order = ("B", "C", "A") if i >= 2 else ("A", "B", "C")
        for idx, code in enumerate(order):
            ranked_rows.append(
                {
                    "trade_date": day,
                    "ts_code": code,
                    "rank_no": idx + 1,
                    "total_score": 100.0 - idx,
                }
            )
    ranked = pl.DataFrame(ranked_rows)
    plans = pl.DataFrame(
        {
            "trade_date": days,
            "confirmed_regime": ["BULL_SMALL"] * 6,
            "branch": [
                "bull_momentum",
                "bull_momentum",
                "osc_pullback",
                "cash_defense",
                "cash_defense",
                "cash_defense",
            ],
            "top_k": [3, 3, 2, 0, 0, 0],
            "sell_rank_buffer": [400, 400, 400, 0, 0, 0],
            "max_position_weight": [0.3334, 0.3334, 0.3334, None, None, None],
            "exit_mode": ["rank"] * 6,
            "max_holding_days": pl.Series([None] * 6, dtype=pl.Int32),
            "stop_loss_pct": pl.Series([None] * 6, dtype=pl.Float64),
            "trailing_stop_activate_pct": pl.Series([None] * 6, dtype=pl.Float64),
            "trailing_stop_drawdown_pct": pl.Series([None] * 6, dtype=pl.Float64),
            "is_panic_veto": [False] * 6,
        }
    )
    sim = simulate_portfolio(
        market,
        ranked,
        plans,
        days,
        start=days[0],
        end=days[-1],
        settings=PortfolioSettings(
            initial_cash=100_000.0,
            rebalance_period_days=1,
            rebalance_on_regime_change=True,
            slippage_bps=0.0,
            commission_rate=0.0,
            stamp_duty_rate=0.0,
        ),
    )
    sells = sim.trades.filter(pl.col("side") == "SELL").sort(["trade_date", "ts_code"])
    trim = sells.filter(pl.col("reason") == "REGIME_TRIM")
    assert trim["ts_code"].to_list() == ["A"]
    assert trim["trade_date"].to_list() == [days[3]]
    exits = sells.filter(pl.col("reason") == "REGIME_EXIT")
    assert exits["ts_code"].to_list() == ["B", "C"]
    assert exits["trade_date"].to_list() == [days[4], days[4]]
    assert sim.daily_nav.filter(pl.col("trade_date") == days[4])["positions"][0] == 0


def test_st_20cm_main_theme_backtest_runs_without_financials(workspace: Path) -> None:
    config = initialize_workspace()
    store = ParquetStore(config.data_dir)
    days = tuple(date(2025, 1, 2) + timedelta(days=i) for i in range(60))
    codes = ["300001.SZ", "300002.SZ", "688001.SH", "600001.SH"]
    stocks = pl.DataFrame(
        {
            "ts_code": codes,
            "name": ["创甲", "创乙", "科甲", "主甲"],
            "exchange": ["SZ", "SZ", "SH", "SH"],
            "board": ["CHINEXT", "CHINEXT", "STAR", "MAIN"],
            "industry_l1": ["电子", "电子", "医药", "银行"],
            "list_date": [date(2020, 1, 1)] * 4,
            "delist_date": pl.Series([None] * 4, dtype=pl.Date),
            "is_delisted": [False] * 4,
        }
    )
    bar_rows: list[dict[str, object]] = []
    val_rows: list[dict[str, object]] = []
    for idx, code in enumerate(codes):
        prev = 10.0 + idx
        for t, day in enumerate(days):
            close = round(prev * 1.006, 2)
            amt = 200_000_000.0 if code.startswith("300") else 80_000_000.0
            bar_rows.append(
                {
                    "ts_code": code,
                    "trade_date": day,
                    "open": prev,
                    "high": round(max(prev, close) * 1.01, 2),
                    "low": round(min(prev, close) * 0.99, 2),
                    "close": close,
                    "pre_close": prev,
                    "adj_factor": 1.0,
                    "volume": 10_000_000.0,
                    "amount": amt + t * 500_000.0,
                    "turnover_rate": 3.0,
                    "total_mv": 10_000_000_000.0,
                    "circ_mv": 8_000_000_000.0,
                    "up_limit": round(prev * (1.2 if idx < 3 else 1.1), 2),
                    "down_limit": round(prev * (0.8 if idx < 3 else 0.9), 2),
                    "is_suspended": False,
                    "is_st": False,
                }
            )
            val_rows.append(
                {
                    "ts_code": code,
                    "trade_date": day,
                    "pe_ttm": 20.0,
                    "pb": None,
                    "ps_ttm": None,
                    "dv_ttm": None,
                    "total_mv": 10_000_000_000.0,
                    "circ_mv": 8_000_000_000.0,
                }
            )
            prev = close
    index_rows = [
        {
            "index_code": ic,
            "trade_date": day,
            "open": 3000.0 * (1.004**t),
            "high": 3000.0 * (1.004**t) * 1.005,
            "low": 3000.0 * (1.004**t) * 0.995,
            "close": 3000.0 * (1.004**t),
            "pct_chg": 0.4,
            "amount": 1e11,
        }
        for ic in ("000300.SH", "000852.SH")
        for t, day in enumerate(days)
    ]
    store.write("stock_basic", stocks)
    store.write("daily_bars", pl.DataFrame(bar_rows), year=2025)
    store.write(
        "index_daily",
        pl.DataFrame(index_rows, schema=store.schema("index_daily")),
    )
    store.write(
        "valuation_daily",
        pl.DataFrame(val_rows, schema=store.schema("valuation_daily")),
    )
    store.write(
        "trade_calendar",
        pl.DataFrame(
            {"trade_date": list(days)}, schema=store.schema("trade_calendar")
        ),
    )
    refresh_market_regime(store)

    registry = FactorRegistry()
    strategy = load_strategy(BUILTIN_STRATEGIES / "a_share_st_focus_v2.yaml", registry)
    run = run_backtest(config, strategy, registry, days[40], days[-1])
    summary = json.loads((run.artifact_dir / "audit_summary.json").read_text("utf-8"))
    assert summary["portfolio_settings"]["rebalance_period_days"] == 5
    assert max(run.validation.portfolio.daily_nav["positions"].to_list()) <= 3


def test_max_industry_positions_and_rank_regime_trim() -> None:
    days = [date(2025, 1, 2) + timedelta(days=i) for i in range(6)]
    codes = ["000001.SZ", "000002.SZ", "000003.SZ", "000004.SZ"]
    stocks = pl.DataFrame(
        {
            "ts_code": codes,
            "industry_l1": ["银行", "银行", "电子", "医药"],
            "delist_date": [None] * 4,
        }
    )
    market_rows = [
        {
            "ts_code": code,
            "trade_date": day,
            "_session": s,
            "open": 10.0,
            "close": 10.0,
            "adj_factor": 1.0,
            "volume": 1_000_000.0,
            "is_suspended": False,
            "up_limit": 11.0,
            "down_limit": 9.0,
        }
        for code in codes
        for s, day in enumerate(days)
    ]
    market = pl.DataFrame(market_rows).with_columns(pl.col("_session").cast(pl.Int32))
    ranked = pl.DataFrame(
        [
            {
                "ts_code": code,
                "trade_date": day,
                "rank_no": idx + 1,
                "total_score": 100.0 - idx * 5.0,
            }
            for day in days
            for idx, code in enumerate(codes)
        ]
    ).with_columns(pl.col("rank_no").cast(pl.Int32))
    # Days 0..2: top_k=3 with max_industry_positions=1 picks 000001/000003/000004.
    # Days 3..5: 5-state route shrinks to top_k=2 -> REGIME_TRIM worst holding.
    plans = pl.DataFrame(
        {
            "trade_date": days,
            "confirmed_regime": ["BULL_LARGE"] * 3 + ["BEAR_RISK_OFF"] * 3,
            "branch": ["bull"] * 3 + ["bear"] * 3,
            "top_k": [3, 3, 3, 2, 2, 2],
            "sell_rank_buffer": [10, 10, 10, 10, 10, 10],
            "max_industry_positions": [1, 1, 1, 1, 1, 1],
        }
    ).with_columns(
        pl.col("top_k").cast(pl.Int32),
        pl.col("sell_rank_buffer").cast(pl.Int32),
        pl.col("max_industry_positions").cast(pl.Int32),
    )
    res = simulate_portfolio(
        market,
        ranked,
        plans,
        days,
        start=days[0],
        end=days[-1],
        stocks=stocks,
        settings=PortfolioSettings(
            initial_cash=100_000.0,
            rebalance_period_days=1,
            rebalance_on_regime_change=True,
            slippage_bps=0.0,
            commission_rate=0.0,
            stamp_duty_rate=0.0,
        ),
    )
    buys = res.trades.filter(pl.col("side") == "BUY")["ts_code"].to_list()
    assert buys == ["000001.SZ", "000003.SZ", "000004.SZ"]
    sells = res.trades.filter(pl.col("side") == "SELL")
    assert sells.height == 1
    assert sells["ts_code"][0] == "000004.SZ"
    assert sells["reason"][0] == "REGIME_TRIM"
    assert res.daily_nav["positions"][-1] == 2


def test_new_builtin_rebalance_intervals() -> None:
    assert rebalance_interval("a_share_mf_focus_v3") == 20
    assert default_regime_rebalance("a_share_mf_focus_v3") is True
    assert rebalance_interval("a_share_st_focus_v2") == 5
    assert default_regime_rebalance("a_share_st_focus_v2") is True


def test_simulate_portfolio_uses_pit_industry_history_for_industry_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from quant_engine.config import initialize_workspace
    from quant_engine.data.store import ParquetStore
    from quant_engine.strategy.router import StrategyRouter
    from quant_engine.strategy.schema import parse_strategy

    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(tmp_path))
    config = initialize_workspace()
    store = ParquetStore(config.data_dir)
    days: list[date] = []
    cur = date(2024, 1, 2)
    while len(days) < 90:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)

    store.write("trade_calendar", pl.DataFrame({"trade_date": days}))
    store.write(
        "stock_basic",
        pl.DataFrame(
            {
                "ts_code": ["000001.SZ", "000002.SZ"],
                "name": ["A", "B"],
                "exchange": ["SZ", "SZ"],
                "board": ["MAIN", "MAIN"],
                # Static snapshot merges both into BANK; PIT history splits them.
                "industry_l1": ["BANK", "BANK"],
                "list_date": [date(2020, 1, 2), date(2020, 1, 2)],
                "delist_date": pl.Series([None, None], dtype=pl.Date),
                "is_delisted": [False, False],
            }
        ),
    )
    store.write(
        "industry_history",
        pl.DataFrame(
            {
                "ts_code": ["000001.SZ", "000002.SZ"],
                "classification": ["SW", "SW"],
                "industry_code": ["T1", "B1"],
                "industry_name": ["TECH", "BANK"],
                "source": ["test", "test"],
                "known_at": ["2023-01-01", "2023-01-01"],
                "evidence_date": [date(2023, 1, 1), date(2023, 1, 1)],
                "effective_start": [date(2023, 1, 1), date(2023, 1, 1)],
                "effective_end": pl.Series([None, None], dtype=pl.Date),
                "snapshot_version": ["v1", "v1"],
            }
        ),
    )
    idx_rows = [
        (
            ic,
            d,
            4000.0 + i * 2.0,
            4010.0 + i * 2.0,
            3990.0 + i * 2.0,
            4000.0 + i * 2.0,
            0.001,
            2e11,
        )
        for ic in ("000300.SH", "000852.SH", "000985.CSI")
        for i, d in enumerate(days)
    ]
    store.write(
        "index_daily",
        pl.DataFrame(idx_rows, schema=store.schema("index_daily"), orient="row"),
    )
    bar_rows = []
    for code, base_p in (("000001.SZ", 10.0), ("000002.SZ", 12.0)):
        for i, d in enumerate(days):
            price = base_p + i * 0.05
            bar_rows.append(
                (
                    code,
                    d,
                    price,
                    price * 1.01,
                    price * 0.99,
                    price,
                    price,
                    1.0,
                    5e6,
                    price * 5e6,
                    2.0,
                    price * 1e8,
                    price * 1e8,
                    round(price * 1.1, 2),
                    round(price * 0.9, 2),
                    False,
                    False,
                )
            )
    store.write(
        "daily_bars",
        pl.DataFrame(bar_rows, schema=store.schema("daily_bars"), orient="row"),
        year=2024,
    )

    registry = FactorRegistry()
    strategy = parse_strategy(
        """
id: test_pit_ind
version: "1"
universe_filters: []
routes:
  BULL_LARGE: b
  BULL_SMALL: b
  OSC_LARGE: b
  OSC_SMALL: b
  BEAR_RISK_OFF: b
sub_strategies:
  b:
    top_k: 2
    max_industry_positions: 1
    factors:
      - {id: log_price, direction: asc, weight: 1.0}
""",
        registry,
    )
    screen = StrategyRouter(strategy, registry).screen_day(store, days[-5])
    bt = run_backtest(config, strategy, registry, days[-10], days[-1])
    assert sorted(screen.candidates["ts_code"].to_list()) == ["000001.SZ", "000002.SZ"]
    assert sorted(
        bt.validation.portfolio.trades.filter(pl.col("side") == "BUY")["ts_code"]
        .unique()
        .to_list()
    ) == ["000001.SZ", "000002.SZ"]

    # Adding a future industry reclassification after end must not alter trades.
    future_hist = pl.concat(
        [
            store.read("industry_history"),
            pl.DataFrame(
                {
                    "ts_code": ["000001.SZ"],
                    "classification": ["SW"],
                    "industry_code": ["B1"],
                    "industry_name": ["BANK"],
                    "source": ["test"],
                    "known_at": [(days[-1] + timedelta(days=5)).isoformat()],
                    "evidence_date": [days[-1] + timedelta(days=5)],
                    "effective_start": [days[-1] + timedelta(days=5)],
                    "effective_end": pl.Series([None], dtype=pl.Date),
                    "snapshot_version": ["v2"],
                }
            ),
        ]
    )
    store.write("industry_history", future_hist)
    bt_after = run_backtest(config, strategy, registry, days[-10], days[-1])
    assert_frame_equal(
        bt.validation.portfolio.trades, bt_after.validation.portfolio.trades
    )


