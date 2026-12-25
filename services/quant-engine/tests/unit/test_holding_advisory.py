"""Unit tests for strictly-causal open-holding sell/trim/watch/hold advisories."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest

from quant_engine.data.store import ParquetStore
from quant_engine.strategy.holdings import evaluate_open_holdings
from quant_engine.strategy.router import DailyScreen, RouteDecision
from quant_engine.strategy.schema import (
    ExposureOverlay,
    FactorWeight,
    StrategyConfig,
    SubStrategy,
    UniverseFilter,
)


def _write_synthetic_workspace(
    root: Path,
    dates: list[date],
    bars_rows: list[dict[str, object]],
    stock_rows: list[dict[str, object]],
) -> ParquetStore:
    store = ParquetStore(root / "data")
    cal_df = pl.DataFrame({"trade_date": dates}, schema={"trade_date": pl.Date})
    stock_df = pl.DataFrame(
        stock_rows,
        schema={
            "ts_code": pl.String,
            "name": pl.String,
            "exchange": pl.String,
            "board": pl.String,
            "industry_l1": pl.String,
            "list_date": pl.Date,
            "delist_date": pl.Date,
            "is_delisted": pl.Boolean,
        },
    )
    bars_df = pl.DataFrame(
        bars_rows,
        schema={
            "ts_code": pl.String,
            "trade_date": pl.Date,
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
            "pre_close": pl.Float64,
            "adj_factor": pl.Float64,
            "volume": pl.Float64,
            "amount": pl.Float64,
            "turnover_rate": pl.Float64,
            "total_mv": pl.Float64,
            "circ_mv": pl.Float64,
            "up_limit": pl.Float64,
            "down_limit": pl.Float64,
            "is_suspended": pl.Boolean,
            "is_st": pl.Boolean,
        },
    )
    store.apply_updates(
        lambda _reader: [
            ("trade_calendar", cal_df, None),
            ("stock_basic", stock_df, None),
            ("daily_bars", bars_df, dates[0].year),
        ]
    )
    return store


def _make_bar(
    ts_code: str,
    trade_date: date,
    close: float,
    *,
    adj_factor: float = 1.0,
    down_limit: float = 1.0,
    is_suspended: bool = False,
    is_st: bool = False,
) -> dict[str, object]:
    return {
        "ts_code": ts_code,
        "trade_date": trade_date,
        "open": close,
        "high": close,
        "low": close,
        "close": close,
        "pre_close": close,
        "adj_factor": adj_factor,
        "volume": 0.0 if is_suspended else 1_000_000.0,
        "amount": 0.0 if is_suspended else close * 1_000_000.0,
        "turnover_rate": 1.0,
        "total_mv": 100_000.0,
        "circ_mv": 100_000.0,
        "up_limit": close * 1.1,
        "down_limit": down_limit,
        "is_suspended": is_suspended,
        "is_st": is_st,
    }


def _make_stock(ts_code: str, name: str) -> dict[str, object]:
    return {
        "ts_code": ts_code,
        "name": name,
        "exchange": "SH",
        "board": "MAIN",
        "industry_l1": "银行",
        "list_date": date(2020, 1, 1),
        "delist_date": None,
        "is_delisted": False,
    }


def _make_strategy(
    strategy_id: str,
    *,
    top_k: int = 2,
    sell_rank_buffer: int | None = 10,
    exposure_overlay: ExposureOverlay | None = None,
) -> StrategyConfig:
    sub = SubStrategy(
        top_k=top_k,
        sell_rank_buffer=sell_rank_buffer if top_k > 0 else None,
        max_position_weight=0.5 if top_k > 0 else None,
        factors=(
            [FactorWeight(id="vol_20d", direction="asc", weight=1.0)]
            if top_k > 0
            else []
        ),
    )
    return StrategyConfig(
        id=strategy_id,
        version="1",
        universe_filters=[UniverseFilter(field="is_st", op="eq", value=False)],
        routes={
            "BULL_LARGE": "main",
            "BULL_SMALL": "main",
            "OSC_LARGE": "main",
            "OSC_SMALL": "main",
            "BEAR_RISK_OFF": "main",
        },
        sub_strategies={"main": sub},
        exposure_overlay=exposure_overlay,
    )


def _make_screen(
    strategy: StrategyConfig,
    day: date,
    ranking_rows: list[tuple[str, int, float]],
    *,
    top_k_override: int | None = None,
    target_exposure: float | None = None,
    market_vol_20d: float | None = 0.18,
) -> DailyScreen:
    base = strategy.sub_strategies["main"]
    sub = (
        base.model_copy(update={"top_k": top_k_override})
        if top_k_override is not None
        else base
    )
    decision = RouteDecision(
        auto_regime="BULL_LARGE",  # type: ignore[arg-type]
        effective_regime="BULL_LARGE",  # type: ignore[arg-type]
        is_manual_override=False,
        active_sub_strategy="main",
        sub_strategy=sub,
        target_exposure=target_exposure,
        market_vol_20d=market_vol_20d,
    )
    ranking = pl.DataFrame(
        [
            {"ts_code": code, "trade_date": day, "rank_no": rank, "total_score": score}
            for code, rank, score in ranking_rows
        ],
        schema={
            "ts_code": pl.String,
            "trade_date": pl.Date,
            "rank_no": pl.Int32,
            "total_score": pl.Float64,
        },
    )
    return DailyScreen(decision, ranking)


def test_holding_advisory_exits_and_warnings(tmp_path: Path) -> None:
    dates = [date(2025, 1, 2) + timedelta(days=i) for i in range(10)]
    day = dates[6]  # 6 trading days after dates[0]
    bars = []
    for d in dates:
        bars.append(
            _make_bar(
                "600001.SH",
                d,
                10.0 if d == dates[0] else 11.0,
                adj_factor=1.0 if d == dates[0] else 1.1,
            )
        )
        bars.append(_make_bar("600002.SH", d, 10.0, is_st=(d == day)))
        bars.append(_make_bar("600003.SH", d, 9.0, down_limit=9.0 if d == day else 8.0))
        bars.append(_make_bar("600004.SH", d, 10.0, is_suspended=(d == day)))
    stocks = [
        _make_stock("600001.SH", "甲银行"),
        _make_stock("600002.SH", "乙风险"),
        _make_stock("600003.SH", "丙跌停"),
        _make_stock("600004.SH", "丁停牌"),
    ]
    store = _write_synthetic_workspace(tmp_path, dates, bars, stocks)
    strategy = _make_strategy("a_share_st_focus_v2", top_k=5, sell_rank_buffer=10)
    screen = _make_screen(
        strategy,
        day,
        [
            ("600001.SH", 3, 95.0),
            ("600003.SH", 25, 70.0),
            # 600004.SH omitted from ranking -> OUT_OF_UNIVERSE
        ],
    )
    open_trades = [
        {
            "id": 1,
            "ts_code": "600001.SH",
            "entry_date": dates[0].isoformat(),
            "entry_price": 10.0,
            "entry_shares": 100,
            "linked_strategy_id": "a_share_st_focus_v2",
        },
        {
            "id": 2,
            "ts_code": "600002.SH",
            "entry_date": dates[4].isoformat(),
            "entry_price": 10.0,
            "entry_shares": 100,
            "linked_strategy_id": "a_share_st_focus_v2",
        },
        {
            "id": 3,
            "ts_code": "600003.SH",
            "entry_date": dates[0].isoformat(),
            "entry_price": 10.0,
            "entry_shares": 100,
            "linked_strategy_id": None,
        },
        {
            "id": 4,
            "ts_code": "600004.SH",
            "entry_date": dates[0].isoformat(),
            "entry_price": 10.0,
            "entry_shares": 100,
            "linked_strategy_id": "a_share_st_focus_v2",
        },
    ]

    with store.read_snapshot() as read:
        advisories = evaluate_open_holdings(read, strategy, screen, day, open_trades)

    by_id = {row["trade_id"]: row for row in advisories}
    assert by_id[1]["action"] == "HOLD"
    assert by_id[1]["reason_code"] == "HOLD_IN_BUFFER"
    assert by_id[1]["unrealized_return_pct"] == pytest.approx((11.0 * 1.1) / 10.0 - 1.0)
    assert by_id[1]["strategy_linked"] is True

    assert by_id[2]["action"] == "SELL"
    assert by_id[2]["reason_code"] == "RISK_ST"
    assert "ST" in by_id[2]["risk_warnings"]  # type: ignore[operator]

    assert by_id[3]["action"] == "SELL"
    assert by_id[3]["reason_code"] == "RANK_BUFFER_EXIT"
    assert "LIMIT_DOWN" in by_id[3]["risk_warnings"]  # type: ignore[operator]
    assert by_id[3]["strategy_linked"] is False

    assert by_id[4]["action"] == "SELL"
    assert by_id[4]["reason_code"] == "OUT_OF_UNIVERSE"
    assert "SUSPENDED" in by_id[4]["risk_warnings"]  # type: ignore[operator]

    # SELL rows are sorted ahead of HOLD rows.
    assert [row["action"] for row in advisories] == ["SELL", "SELL", "SELL", "HOLD"]


def test_holding_advisory_vol_slot_trim_and_watch(tmp_path: Path) -> None:
    dates = [date(2025, 2, 3) + timedelta(days=i) for i in range(6)]
    day = dates[2]  # 2 trading days held (< 5d rebalance)
    bars = [
        _make_bar(code, d, 10.0)
        for d in dates
        for code in ("600001.SH", "600002.SH", "600003.SH")
    ]
    stocks = [
        _make_stock("600001.SH", "强"),
        _make_stock("600002.SH", "弱"),
        _make_stock("600003.SH", "最弱"),
    ]
    store = _write_synthetic_workspace(tmp_path, dates, bars, stocks)
    strategy = _make_strategy(
        "a_share_st_focus_v2",
        top_k=3,
        sell_rank_buffer=10,
        exposure_overlay=ExposureOverlay(mode="vol_slot", target_vol=0.22, min_slots=1),
    )
    screen = _make_screen(
        strategy,
        day,
        [("600001.SH", 2, 95.0), ("600002.SH", 15, 70.0), ("600003.SH", 40, 50.0)],
        top_k_override=2,
        target_exposure=0.67,
        market_vol_20d=0.30,
    )
    open_trades = [
        {
            "id": 10 + i,
            "ts_code": code,
            "entry_date": dates[0].isoformat(),
            "entry_price": 10.0,
            "entry_shares": 100,
            "linked_strategy_id": "a_share_st_focus_v2",
        }
        for i, code in enumerate(("600001.SH", "600002.SH", "600003.SH"))
    ]
    with store.read_snapshot() as read:
        advisories = evaluate_open_holdings(read, strategy, screen, day, open_trades)

    by_code = {row["ts_code"]: row for row in advisories}
    assert by_code["600003.SH"]["action"] == "SELL"
    assert by_code["600003.SH"]["reason_code"] == "VOL_SLOT_TRIM"
    assert by_code["600002.SH"]["action"] == "WATCH"
    assert by_code["600002.SH"]["reason_code"] == "RANK_WEAKENING"
    assert by_code["600001.SH"]["action"] == "HOLD"


def test_holding_advisory_vol_prop_trim_and_cash_only(tmp_path: Path) -> None:
    dates = [date(2025, 3, 3) + timedelta(days=i) for i in range(5)]
    day = dates[2]
    bars = [_make_bar("600001.SH", d, 10.0) for d in dates]
    store = _write_synthetic_workspace(
        tmp_path, dates, bars, [_make_stock("600001.SH", "甲")]
    )
    open_trades = [
        {
            "id": 21,
            "ts_code": "600001.SH",
            "entry_date": dates[0].isoformat(),
            "entry_price": 10.0,
            "entry_shares": 100,
            "linked_strategy_id": "a_share_mf_focus_v3",
        }
    ]
    strategy_vol = _make_strategy(
        "a_share_mf_focus_v3",
        top_k=5,
        sell_rank_buffer=25,
        exposure_overlay=ExposureOverlay(
            mode="vol_prop", target_vol=0.22, deadband=0.15
        ),
    )
    screen_trim = _make_screen(
        strategy_vol,
        day,
        [("600001.SH", 2, 95.0)],
        target_exposure=0.60,
        market_vol_20d=0.35,
    )
    with store.read_snapshot() as read:
        advisories = evaluate_open_holdings(
            read, strategy_vol, screen_trim, day, open_trades
        )
    assert advisories[0]["action"] == "TRIM"
    assert advisories[0]["reason_code"] == "VOL_PROP_TRIM"

    strategy_cash = _make_strategy("custom_cash", top_k=0)
    screen_cash = _make_screen(strategy_cash, day, [])
    with store.read_snapshot() as read:
        cash_adv = evaluate_open_holdings(
            read, strategy_cash, screen_cash, day, open_trades
        )
    assert cash_adv[0]["action"] == "SELL"
    assert cash_adv[0]["reason_code"] == "CASH_ONLY"


def test_holding_advisory_vol_prop_with_capital_and_deep_loss(tmp_path: Path) -> None:
    dates = [date(2025, 4, 1) + timedelta(days=i) for i in range(5)]
    day = dates[2]
    # 600001.SH: entry 10.0, close 10.0, 1000 shares => mv = 10,000
    # 600002.SH: entry 20.0, close 16.0 (-20% deep loss), 500 shares => mv = 8,000
    bars = []
    for d in dates:
        bars.append(_make_bar("600001.SH", d, 10.0))
        bars.append(_make_bar("600002.SH", d, 20.0 if d == dates[0] else 16.0))
    store = _write_synthetic_workspace(
        tmp_path,
        dates,
        bars,
        [_make_stock("600001.SH", "甲"), _make_stock("600002.SH", "乙")],
    )
    open_trades = [
        {
            "id": 31,
            "ts_code": "600001.SH",
            "entry_date": dates[0].isoformat(),
            "entry_price": 10.0,
            "entry_shares": 1000,
            "linked_strategy_id": "a_share_mf_focus_v3",
        },
        {
            "id": 32,
            "ts_code": "600002.SH",
            "entry_date": dates[0].isoformat(),
            "entry_price": 20.0,
            "entry_shares": 500,
            "linked_strategy_id": "a_share_mf_focus_v3",
        },
    ]
    strategy_vol = _make_strategy(
        "a_share_mf_focus_v3",
        top_k=5,
        sell_rank_buffer=25,
        exposure_overlay=ExposureOverlay(
            mode="vol_prop", target_vol=0.22, deadband=0.15
        ),
    )
    screen = _make_screen(
        strategy_vol,
        day,
        [("600001.SH", 2, 95.0), ("600002.SH", 3, 90.0)],
        target_exposure=0.50,
        market_vol_20d=0.40,
    )

    # Capital 20,000 => cur_exp = 18,000/20,000 = 0.90 > 0.50 + 0.15 => TRIM
    # trim_ratio = (0.90 - 0.50) / 0.90 = 0.4444...
    # 600001: 1000 * 0.4444 => 400 sell, 600 remain
    # 600002: 500 * 0.4444 => 200 sell, 300 remain
    with store.read_snapshot() as read:
        adv_trim = evaluate_open_holdings(
            read, strategy_vol, screen, day, open_trades, account_capital=20_000.0
        )
    by_code_trim = {row["ts_code"]: row for row in adv_trim}
    assert by_code_trim["600001.SH"]["action"] == "TRIM"
    assert by_code_trim["600001.SH"]["suggested_sell_shares"] == 400
    assert by_code_trim["600001.SH"]["remaining_shares"] == 600
    assert by_code_trim["600002.SH"]["action"] == "TRIM"
    assert by_code_trim["600002.SH"]["suggested_sell_shares"] == 200
    assert by_code_trim["600002.SH"]["remaining_shares"] == 300

    # Capital 30,000 => cur_exp = 18,000/30,000 = 0.60 <= 0.50 + 0.15 => HOLD (no TRIM)
    # 600002.SH has -20% unrealized return and no stop_loss_pct => DEEP_LOSS warning
    with store.read_snapshot() as read:
        adv_hold = evaluate_open_holdings(
            read, strategy_vol, screen, day, open_trades, account_capital=30_000.0
        )
    by_code_hold = {row["ts_code"]: row for row in adv_hold}
    assert by_code_hold["600001.SH"]["action"] == "HOLD"
    assert by_code_hold["600001.SH"]["suggested_sell_shares"] == 0
    assert by_code_hold["600002.SH"]["action"] == "HOLD"
    assert "DEEP_LOSS" in by_code_hold["600002.SH"]["risk_warnings"]  # type: ignore[operator]
    assert "未设单票止损" in str(by_code_hold["600002.SH"]["reason_text"])


def test_annotate_candidate_plan_slots_industry_and_etf() -> None:
    from quant_engine.strategy.holdings import annotate_candidate_plan

    strategy = _make_strategy("a_share_mf_focus_v3", top_k=3, sell_rank_buffer=20)
    candidates = [
        {
            "ts_code": "600001.SH",
            "rank_no": 1,
            "industry_l1": "银行",
            "close": 10.0,
            "risk_tags": [],
        },
        {
            "ts_code": "600002.SH",
            "rank_no": 2,
            "industry_l1": "科技",
            "close": 20.0,
            "risk_tags": [],
        },
        {
            "ts_code": "600003.SH",
            "rank_no": 3,
            "industry_l1": "科技",
            "close": 15.0,
            "risk_tags": [],
        },
        {
            "ts_code": "600004.SH",
            "rank_no": 4,
            "industry_l1": "医药",
            "close": 50.0,
            "risk_tags": [],
        },
        {
            "ts_code": "600005.SH",
            "rank_no": 5,
            "industry_l1": "消费",
            "close": 500.0,
            "risk_tags": [],
        },
    ]
    advisories = [
        {
            "trade_id": 1,
            "ts_code": "600001.SH",
            "industry_l1": "银行",
            "action": "HOLD",
            "current_close": 10.0,
            "entry_shares": 3000,
            "remaining_shares": 3000,
            "current_market_value": 30_000.0,
        },
        {
            "trade_id": 2,
            "ts_code": "600099.SH",
            "industry_l1": "能源",
            "action": "SELL",
            "current_close": 10.0,
            "entry_shares": 1000,
            "remaining_shares": 0,
            "current_market_value": 10_000.0,
        },
    ]

    annotated, summary = annotate_candidate_plan(
        strategy,
        candidates,
        advisories,
        target_positions=3,
        target_exposure=0.90,
        max_position_weight=0.30,
        max_industry_positions=1,
        account_capital=100_000.0,
        limit_up_codes={"600002.SH"},
    )
    by_code = {row["ts_code"]: row for row in annotated}
    assert summary["open_holdings_count"] == 2
    assert summary["sell_holdings_count"] == 1
    assert summary["retained_holdings_count"] == 1
    assert summary["available_buy_slots"] == 2
    assert summary["planned_buy_count"] == 2
    assert by_code["600001.SH"]["suggested_action"] == "HELD"
    assert by_code["600002.SH"]["suggested_action"] == "BUY"
    assert by_code["600002.SH"]["suggested_shares"] == 1500
    assert "CLOSE_LIMIT_UP" in by_code["600002.SH"]["risk_tags"]  # type: ignore[operator]
    assert by_code["600003.SH"]["suggested_action"] == "SKIP_INDUSTRY"
    assert by_code["600004.SH"]["suggested_action"] == "BUY"
    assert by_code["600004.SH"]["suggested_shares"] == 600
    assert by_code["600005.SH"]["suggested_action"] == "BACKUP"
    assert by_code["600005.SH"]["suggested_shares"] == 0

    # When retained holdings fill all slots, others are SKIP_FULL.
    full_advisories = [
        {
            "trade_id": i,
            "ts_code": f"60010{i}.SH",
            "industry_l1": f"行业{i}",
            "action": "HOLD",
            "current_close": 10.0,
            "entry_shares": 1000,
            "remaining_shares": 1000,
            "current_market_value": 10_000.0,
        }
        for i in range(3)
    ]
    full_annotated, full_summary = annotate_candidate_plan(
        strategy,
        candidates[:2],
        full_advisories,
        target_positions=3,
        target_exposure=0.90,
        max_position_weight=0.30,
        max_industry_positions=1,
        account_capital=100_000.0,
    )
    assert full_summary["available_buy_slots"] == 0
    assert all(r["suggested_action"] == "SKIP_FULL" for r in full_annotated)


def test_100_share_trim_promotes_to_sell_and_frees_slot(tmp_path: Path) -> None:
    from quant_engine.strategy.holdings import annotate_candidate_plan

    strategy = _make_strategy(
        "a_share_mf_focus_v3",
        top_k=1,
        sell_rank_buffer=20,
        exposure_overlay=ExposureOverlay(
            mode="vol_prop", target_vol=0.20, deadband=0.10
        ),
    )
    dates = [date(2025, 6, 27), date(2025, 6, 30)]
    day = dates[-1]
    store = _write_synthetic_workspace(
        tmp_path,
        dates,
        [
            _make_bar("600001.SH", dates[0], 10.0, adj_factor=1.0),
            _make_bar("600001.SH", day, 10.0, adj_factor=2.0),
        ],
        [
            {
                "ts_code": "600001.SH",
                "name": "样本股",
                "exchange": "SH",
                "board": "MAIN",
                "industry_l1": "银行",
                "list_date": date(2020, 1, 1),
                "delist_date": None,
                "is_delisted": False,
            }
        ],
    )
    screen = _make_screen(
        strategy,
        day,
        [("600001.SH", 1, 90.0)],
        target_exposure=0.30,
        market_vol_20d=0.40,
    )
    open_trades = [
        {
            "id": 1,
            "ts_code": "600001.SH",
            "entry_date": dates[0].isoformat(),
            "entry_price": 10.0,
            "entry_shares": 100,
            "linked_strategy_id": "a_share_mf_focus_v3",
        }
    ]
    # Split-adjusted mv = 100 * 10 * (2/1) = 2000; capital 2000 => cur_exp = 100%
    # vs target 30% => trim_ratio = 70% on 100 shares => sells all 100 => SELL
    with store.read_snapshot() as read:
        advisories = evaluate_open_holdings(
            read, strategy, screen, day, open_trades, account_capital=2_000.0
        )
    assert advisories[0]["current_market_value"] == pytest.approx(2000.0)
    assert advisories[0]["action"] == "SELL"
    assert advisories[0]["remaining_shares"] == 0
    assert advisories[0]["suggested_sell_shares"] == 100

    # Defensive slot check: even a TRIM with remaining_shares=0 frees the slot
    _, summary = annotate_candidate_plan(
        strategy,
        [{"ts_code": "600002.SH", "rank_no": 1, "industry_l1": "银行", "close": 10.0}],
        [
            {
                "trade_id": 1,
                "ts_code": "600001.SH",
                "industry_l1": "银行",
                "action": "TRIM",
                "current_close": 10.0,
                "entry_shares": 100,
                "remaining_shares": 0,
                "current_market_value": 2000.0,
            }
        ],
        target_positions=1,
        target_exposure=0.50,
        max_position_weight=0.50,
        max_industry_positions=1,
        account_capital=4_000.0,
    )
    assert summary["sell_holdings_count"] == 1
    assert summary["retained_holdings_count"] == 0
    assert summary["available_buy_slots"] == 1
