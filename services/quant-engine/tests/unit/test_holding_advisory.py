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
