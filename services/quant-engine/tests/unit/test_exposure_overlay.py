from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from quant_engine.backtest.labels import prepare_quotes
from quant_engine.backtest.portfolio import (
    PortfolioSettings,
    entry_regime_attribution,
    simulate_portfolio,
)
from quant_engine.data.store import ParquetStore
from quant_engine.factors.registry import FactorRegistry
from quant_engine.regime.exposure import (
    compute_exposure_schedule,
    compute_market_volatility,
)
from quant_engine.strategy.router import StrategyRouter
from quant_engine.strategy.schema import (
    BUILTIN_STRATEGIES,
    ExposureOverlay,
    load_strategy,
    parse_strategy,
)


def _sessions(count: int, start: date = date(2024, 1, 2)) -> list[date]:
    days: list[date] = []
    cur = start
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _make_bars_and_cal(
    count: int = 80, *, spike_from: int | None = None
) -> tuple[pl.DataFrame, pl.DataFrame]:
    days = _sessions(count)
    rows: list[tuple[object, ...]] = []
    for code, drift in (("000001.SZ", 0.002), ("000002.SZ", -0.001)):
        price = 10.0
        for idx, d in enumerate(days):
            pre = price
            if spike_from is not None and idx >= spike_from:
                ret = 0.06 if idx % 2 == 0 else -0.06
            else:
                ret = drift + (0.004 if idx % 2 == 0 else -0.004)
            price = pre * (1.0 + ret)
            rows.append((code, d, price, pre, 1.0, False))
    bars = pl.DataFrame(
        rows,
        schema={
            "ts_code": pl.String,
            "trade_date": pl.Date,
            "close": pl.Float64,
            "pre_close": pl.Float64,
            "adj_factor": pl.Float64,
            "is_suspended": pl.Boolean,
        },
        orient="row",
    )
    cal = pl.DataFrame({"trade_date": days})
    return bars, cal


def test_market_volatility_and_exposure_schedule_strict_causality() -> None:
    bars, cal = _make_bars_and_cal(80, spike_from=40)
    days = cal["trade_date"].to_list()
    full_vol = compute_market_volatility(bars, cal)
    cut = 50
    trunc_vol = compute_market_volatility(
        bars.filter(pl.col("trade_date") <= days[cut - 1]),
        cal.filter(pl.col("trade_date") <= days[cut - 1]),
    )
    assert_frame_equal(full_vol.head(cut), trunc_vol)

    # Fallback path without pre_close must also produce finite causal values.
    no_pre_vol = compute_market_volatility(bars.drop("pre_close"), cal)
    assert no_pre_vol.height == cal.height
    assert no_pre_vol["ew_vol_20d"][-1] is not None

    plans = pl.DataFrame(
        {
            "trade_date": days,
            "confirmed_regime": ["BULL_LARGE"] * len(days),
            "branch": ["bull_all_a"] * len(days),
            "top_k": [3] * len(days),
            "sell_rank_buffer": [30] * len(days),
            "max_position_weight": [0.3334] * len(days),
        }
    )
    macro = pl.DataFrame(
        {
            "trade_date": days,
            "macro_regime": ["MACRO_BULL"] * len(days),
        }
    )
    overlay = ExposureOverlay(
        mode="vol_slot", target_vol=0.22, min_slots=1, reentry_cooldown_days=10
    )
    full_sched = compute_exposure_schedule(overlay, plans, full_vol, macro, 3)
    trunc_sched = compute_exposure_schedule(
        overlay,
        plans.head(cut),
        trunc_vol,
        macro.head(cut),
        3,
    )
    assert_frame_equal(full_sched.head(cut), trunc_sched)


def test_vol_prop_partial_risk_trim_and_entry_regime_attribution() -> None:
    days = _sessions(10)
    bars_rows = []
    for code in ("000001.SZ", "000002.SZ"):
        for d in days:
            bars_rows.append(
                {
                    "ts_code": code,
                    "trade_date": d,
                    "open": 10.0,
                    "high": 10.5,
                    "low": 9.8,
                    "close": 10.0,
                    "pre_close": 10.0,
                    "adj_factor": 1.0,
                    "volume": 100000.0,
                    "amount": 1000000.0,
                    "is_suspended": False,
                    "up_limit": 11.0,
                    "down_limit": 9.0,
                }
            )
    market = prepare_quotes(pl.DataFrame(bars_rows), days)
    ranked_rows = [
        {"trade_date": d, "ts_code": c, "rank_no": r, "total_score": 1.0 / r}
        for d in days
        for r, c in ((1, "000001.SZ"), (2, "000002.SZ"))
    ]
    ranked = pl.DataFrame(ranked_rows).with_columns(
        pl.col("rank_no").cast(pl.Int32)
    )
    # Day 0..2: 100% exposure; Day 3..9: target_exposure=0.40 triggers RISK_TRIM
    plans = pl.DataFrame(
        {
            "trade_date": days,
            "confirmed_regime": ["BULL_LARGE"] * len(days),
            "branch": ["bull_all_a"] * len(days),
            "top_k": [2] * len(days),
            "sell_rank_buffer": [10] * len(days),
            "max_position_weight": [0.50 if i < 3 else 0.20 for i in range(len(days))],
            "target_exposure": [1.0 if i < 3 else 0.40 for i in range(len(days))],
            "exposure_mode": ["vol_prop"] * len(days),
            "exposure_deadband": [0.15] * len(days),
        }
    )
    settings = PortfolioSettings(
        initial_cash=100_000.0,
        rebalance_period_days=20,
        rebalance_on_regime_change=True,
        slippage_bps=0.0,
        commission_rate=0.00025,
        stamp_duty_rate=0.0005,
        lot_size_100=True,
        minimum_commission=5.0,
    )
    res = simulate_portfolio(
        market, ranked, plans, days, start=days[0], end=days[-1], settings=settings
    )
    trims = res.trades.filter(pl.col("reason") == "RISK_TRIM")
    assert trims.height == 2
    assert (res.daily_nav["positions"][-1]) == 2
    # Attribution must handle partial sells without crashing and keep positions open
    attr = entry_regime_attribution(res.daily_nav, res.trades)
    assert attr["BULL_LARGE"]["open"] == 2
    assert attr["BULL_LARGE"]["closed"] == 0
    # Now close both positions and verify exact accounting
    extra_sell = pl.DataFrame(
        [
            {
                "trade_date": days[-1],
                "signal_date": days[-2],
                "ts_code": code,
                "side": "SELL",
                "reason": "REBALANCE",
                "rank_no": None,
                "adj_shares": (
                    float(
                        res.trades.filter(
                            (pl.col("ts_code") == code) & (pl.col("side") == "BUY")
                        )["adj_shares"].sum()
                    )
                    - float(
                        res.trades.filter(
                            (pl.col("ts_code") == code) & (pl.col("side") == "SELL")
                        )["adj_shares"].sum()
                    )
                ),
                "raw_open": 10.0,
                "fill_price": 10.0,
                "gross_value": 20000.0,
                "commission": 5.0,
                "stamp_duty": 10.0,
                "cash_change": 19985.0,
            }
            for code in ("000001.SZ", "000002.SZ")
        ]
    ).cast(res.trades.schema)
    closed_attr = entry_regime_attribution(
        res.daily_nav, pl.concat([res.trades, extra_sell])
    )
    assert closed_attr["BULL_LARGE"]["open"] == 0
    assert closed_attr["BULL_LARGE"]["closed"] == 2


def test_vol_slot_fast_drop_slow_climb_and_no_off_cycle_rank_churn() -> None:
    days = _sessions(25)
    # Vol series: normal (0.15) -> spike (0.60) for 2 days -> normal (0.15)
    vols = [0.15] * 3 + [0.60, 0.60] + [0.15] * 20
    vol_df = pl.DataFrame({"trade_date": days, "ew_vol_20d": vols})
    macro_df = pl.DataFrame(
        {"trade_date": days, "macro_regime": ["MACRO_BULL"] * len(days)}
    )
    plans = pl.DataFrame(
        {
            "trade_date": days,
            "confirmed_regime": ["BULL_LARGE"] * len(days),
            "branch": ["bull_all_a"] * len(days),
            "top_k": [3] * len(days),
            "sell_rank_buffer": [30] * len(days),
            "max_position_weight": [0.3334] * len(days),
        }
    )
    overlay = ExposureOverlay(
        mode="vol_slot", target_vol=0.22, min_slots=1, reentry_cooldown_days=10
    )
    sched = compute_exposure_schedule(overlay, plans, vol_df, macro_df, 3)
    slots = sched["top_k"].to_list()
    assert slots[:3] == [3, 3, 3]
    # Fast drop immediately on spike day 3
    assert slots[3] == 1
    assert slots[4] == 1
    # Stays at 1 slot for 9 calm days (5..13), recovers to 3 on day 14
    assert slots[5:14] == [1] * 9
    assert slots[14] == 3

    # Off-cycle vol_slot trim sells only weakest tickers, never churns kept ones
    bars_rows = [
        {
            "ts_code": c,
            "trade_date": d,
            "open": 10.0,
            "high": 10.2,
            "low": 9.8,
            "close": 10.0,
            "pre_close": 10.0,
            "adj_factor": 1.0,
            "volume": 100000.0,
            "amount": 1000000.0,
            "is_suspended": False,
            "up_limit": 11.0,
            "down_limit": 9.0,
        }
        for c in ("000001.SZ", "000002.SZ", "000003.SZ", "000004.SZ")
        for d in days
    ]
    market = prepare_quotes(pl.DataFrame(bars_rows), days)
    # Initial buy: 000001, 000002, 000003; on day 3 ranking flips to favor 000004,
    # keeping 000001 at #2 and dropping 000002/000003 to #3/#4. Off-cycle RISK_TRIM
    # must trim 2 weakest WITHOUT buying 000004!
    ranked_rows = []
    for i, d in enumerate(days):
        order = (
            ("000001.SZ", "000002.SZ", "000003.SZ", "000004.SZ")
            if i < 2
            else ("000004.SZ", "000001.SZ", "000002.SZ", "000003.SZ")
        )
        for rk, code in enumerate(order, 1):
            ranked_rows.append(
                {
                    "trade_date": d,
                    "ts_code": code,
                    "rank_no": rk,
                    "total_score": 1.0 / rk,
                }
            )
    ranked = pl.DataFrame(ranked_rows).with_columns(pl.col("rank_no").cast(pl.Int32))
    settings = PortfolioSettings(
        initial_cash=100_000.0,
        rebalance_period_days=5,
        rebalance_on_regime_change=True,
        slippage_bps=0.0,
        commission_rate=0.00025,
        stamp_duty_rate=0.0005,
        lot_size_100=True,
        minimum_commission=5.0,
    )
    res = simulate_portfolio(
        market, ranked, sched, days, start=days[0], end=days[-1], settings=settings
    )
    risk_trims = res.trades.filter(pl.col("reason") == "RISK_TRIM")
    assert set(risk_trims["ts_code"].to_list()) == {"000002.SZ", "000003.SZ"}
    buys_day4 = res.trades.filter(
        (pl.col("trade_date") == days[4]) & (pl.col("side") == "BUY")
    )
    assert buys_day4.is_empty()


def test_schema_rejects_invalid_exposure_overlay() -> None:
    raw = (BUILTIN_STRATEGIES / "a_share_mf_focus_v3.yaml").read_text(encoding="utf-8")
    registry = FactorRegistry()
    with pytest.raises(ValueError, match="min_exposure"):
        parse_strategy(
            raw.replace("min_exposure: 0.20", "min_exposure: 0.85"), registry
        )
    with pytest.raises(ValueError, match="target_vol"):
        parse_strategy(raw.replace("target_vol: 0.22", "target_vol: 0.01"), registry)
    raw_st = (BUILTIN_STRATEGIES / "a_share_st_focus_v2.yaml").read_text(
        encoding="utf-8"
    )
    with pytest.raises(ValueError, match="min_slots"):
        parse_strategy(raw_st.replace("min_slots: 1", "min_slots: 5"), registry)


def test_router_screen_snapshot_applies_exposure_overlay(tmp_path: Path) -> None:
    store = ParquetStore(tmp_path / "data")
    days = _sessions(45)
    # High volatility in last 20 sessions so vol_slot drops to 1 slot
    rows = []
    for c_idx, code in enumerate(("000001.SZ", "000002.SZ", "000003.SZ", "000004.SZ")):
        price = 10.0 + c_idx
        for i, d in enumerate(days):
            pre = price
            ret = (0.07 if i % 2 == 0 else -0.07) if i >= 20 else 0.002
            price = pre * (1.0 + ret)
            rows.append(
                {
                    "ts_code": code,
                    "trade_date": d,
                    "open": pre,
                    "high": max(pre, price),
                    "low": min(pre, price),
                    "close": price,
                    "pre_close": pre,
                    "adj_factor": 1.0,
                    "volume": 5_000_000.0,
                    "amount": 50_000_000.0,
                    "turnover_rate": 1.0 + c_idx * 0.2,
                    "total_mv": 1e10 + c_idx * 1e9,
                    "circ_mv": 1e10 + c_idx * 1e9,
                    "up_limit": pre * 1.1,
                    "down_limit": pre * 0.9,
                    "is_suspended": False,
                    "is_st": False,
                }
            )
    bars = pl.DataFrame(rows)
    store.write("daily_bars", bars, year=2024)
    store.write("trade_calendar", pl.DataFrame({"trade_date": days}))
    store.write(
        "index_daily",
        pl.DataFrame(
            {
                "index_code": ["000985.CSI"] * len(days),
                "trade_date": days,
                "open": [3000.0] * len(days),
                "high": [3010.0] * len(days),
                "low": [2990.0] * len(days),
                "close": [3000.0] * len(days),
                "pct_chg": [0.0] * len(days),
                "amount": [1e11] * len(days),
            }
        ),
    )
    store.write(
        "valuation_daily",
        pl.DataFrame(
            [
                {
                    "ts_code": c,
                    "trade_date": d,
                    "pe_ttm": 10.0 + idx,
                }
                for idx, c in enumerate(
                    ("000001.SZ", "000002.SZ", "000003.SZ", "000004.SZ")
                )
                for d in days
            ]
        ),
    )
    store.write(
        "stock_basic",
        pl.DataFrame(
            {
                "ts_code": ["000001.SZ", "000002.SZ", "000003.SZ", "000004.SZ"],
                "name": ["A", "B", "C", "D"],
                "exchange": ["SZ", "SZ", "SZ", "SZ"],
                "board": ["MAIN", "MAIN", "MAIN", "MAIN"],
                "industry_l1": ["I1", "I2", "I3", "I4"],
                "list_date": [date(2020, 1, 2)] * 4,
                "delist_date": pl.Series([None] * 4, dtype=pl.Date),
                "is_delisted": [False] * 4,
            }
        ),
    )
    store.write(
        "market_regime_daily",
        pl.DataFrame(
            {
                "trade_date": days,
                "raw_regime": ["BULL_LARGE"] * len(days),
                "confirmed_regime": ["BULL_LARGE"] * len(days),
                "is_circuit_breaker": [False] * len(days),
                "days_in_regime": pl.Series(
                    list(range(1, len(days) + 1)), dtype=pl.Int32
                ),
                "cooldown_remaining": pl.Series([0] * len(days), dtype=pl.Int32),
                "confidence_score": [1.0] * len(days),
                "breadth_ma20": [0.6] * len(days),
                "comp_idx_dev": [0.02] * len(days),
                "comp_ma20_slope": [0.01] * len(days),
                "style_spread_20d": [0.0] * len(days),
                "mkt_amt_ratio": [1.0] * len(days),
                "panic_drop_ratio": [0.0] * len(days),
            }
        ),
    )

    registry = FactorRegistry()
    st = load_strategy(BUILTIN_STRATEGIES / "a_share_st_focus_v2.yaml", registry)
    mf = load_strategy(BUILTIN_STRATEGIES / "a_share_mf_focus_v3.yaml", registry)
    st_screen = StrategyRouter(st, registry).screen_day(store, days[-1])
    assert st_screen.route is not None
    assert st_screen.route.sub_strategy.top_k == 1
    assert st_screen.route.market_vol_20d is not None
    assert st_screen.route.market_vol_20d > 0.50

    mf_screen = StrategyRouter(mf, registry).screen_day(store, days[-1])
    assert mf_screen.route is not None
    assert mf_screen.route.target_exposure == pytest.approx(0.20)
    assert mf_screen.route.sub_strategy.max_position_weight == pytest.approx(0.04)


def test_vol_slot_start_invariance_and_screen_parity_for_other_routes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from quant_engine.backtest.run import run_backtest
    from quant_engine.config import initialize_workspace

    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(tmp_path))
    config = initialize_workspace()
    store = ParquetStore(config.data_dir)
    days = _sessions(80)
    store.write("trade_calendar", pl.DataFrame({"trade_date": days}))
    store.write(
        "stock_basic",
        pl.DataFrame(
            {
                "ts_code": ["000001.SZ", "000002.SZ", "000003.SZ"],
                "name": ["A", "B", "C"],
                "exchange": ["SZ", "SZ", "SZ"],
                "board": ["MAIN", "MAIN", "MAIN"],
                "industry_l1": ["I1", "I2", "I3"],
                "list_date": [date(2020, 1, 2)] * 3,
                "delist_date": pl.Series([None] * 3, dtype=pl.Date),
                "is_delisted": [False] * 3,
            }
        ),
    )
    idx_rows = [
        (ic, d, 4000.0 + i, 4010.0 + i, 3990.0 + i, 4000.0 + i, 0.001, 2e11)
        for ic in ("000300.SH", "000852.SH", "000985.CSI")
        for i, d in enumerate(days)
    ]
    store.write(
        "index_daily",
        pl.DataFrame(idx_rows, schema=store.schema("index_daily"), orient="row"),
    )
    bar_rows = []
    for k, code in enumerate(("000001.SZ", "000002.SZ", "000003.SZ")):
        price = 10.0 + k
        for i, d in enumerate(days):
            pre = price
            ret = (
                (0.06 if i % 2 == 0 else -0.06)
                if 30 <= i <= 45
                else (0.002 if i % 2 == 0 else -0.002)
            )
            price = pre * (1.0 + ret)
            bar_rows.append(
                (
                    code,
                    d,
                    price,
                    price * 1.01,
                    price * 0.99,
                    price,
                    pre,
                    1.0,
                    5e6,
                    price * 5e6,
                    2.0,
                    price * 1e8,
                    price * 1e8,
                    round(pre * 1.1, 2),
                    round(pre * 0.9, 2),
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
    five_state = parse_strategy(
        """
id: test_vol_slot_5state
version: "1"
exposure_overlay:
  mode: vol_slot
  target_vol: 0.22
  min_slots: 1
  reentry_cooldown_days: 10
universe_filters: []
routes:
  BULL_LARGE: b
  BULL_SMALL: b
  OSC_LARGE: b
  OSC_SMALL: b
  BEAR_RISK_OFF: b
sub_strategies:
  b:
    top_k: 3
    factors:
      - {id: log_price, direction: asc, weight: 1.0}
""",
        registry,
    )
    check_day = days[68]
    bt_early = run_backtest(config, five_state, registry, days[25], days[75])
    bt_late = run_backtest(config, five_state, registry, days[66], days[75])
    screen = StrategyRouter(five_state, registry).screen_day(store, check_day)
    early_pos = bt_early.validation.portfolio.daily_nav.filter(
        pl.col("trade_date") == days[69]
    )["positions"].item()
    late_pos = bt_late.validation.portfolio.daily_nav.filter(
        pl.col("trade_date") == days[69]
    )["positions"].item()
    assert screen.route is not None
    assert early_pos == late_pos == screen.route.sub_strategy.top_k == 1

    sentiment_strat = parse_strategy(
        """
id: test_vol_slot_sentiment
version: "1"
exposure_overlay:
  mode: vol_slot
  target_vol: 0.22
  min_slots: 1
  reentry_cooldown_days: 10
universe_filters: []
routes:
  BULL_LARGE: b
  BULL_SMALL: b
  OSC_LARGE: b
  OSC_SMALL: b
  BEAR_RISK_OFF: b
sentiment_routes:
  ST_BULL_ACTIVE: b
  ST_OSC_ACTIVE: b
  ST_BEAR_REBOUND: b
  ST_CASH_DEFENSE: b
sub_strategies:
  b:
    top_k: 3
    factors:
      - {id: log_price, direction: asc, weight: 1.0}
""",
        registry,
    )
    st_early = run_backtest(config, sentiment_strat, registry, days[25], days[75])
    st_late = run_backtest(config, sentiment_strat, registry, days[66], days[75])
    st_screen = StrategyRouter(sentiment_strat, registry).screen_day(store, check_day)
    st_early_pos = st_early.validation.portfolio.daily_nav.filter(
        pl.col("trade_date") == days[69]
    )["positions"].item()
    st_late_pos = st_late.validation.portfolio.daily_nav.filter(
        pl.col("trade_date") == days[69]
    )["positions"].item()
    assert st_screen.route is not None
    assert st_early_pos == st_late_pos == st_screen.route.sub_strategy.top_k == 1
