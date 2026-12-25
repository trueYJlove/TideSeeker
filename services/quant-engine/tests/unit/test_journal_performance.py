"""Unit tests for the daily mark-to-market journal performance engine."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest

from quant_engine.api.journal_performance import compute_journal_performance
from quant_engine.data.store import ParquetStore
from quant_engine.db.sqlite import initialize_database, transaction


def _seed_market(root: Path) -> ParquetStore:
    store = ParquetStore(root / "data")
    dates = [
        date(2025, 6, 2),
        date(2025, 6, 3),
        date(2025, 6, 4),
        date(2025, 6, 5),
        date(2025, 6, 6),
        date(2025, 7, 1),
    ]
    cal_df = pl.DataFrame({"trade_date": dates}, schema={"trade_date": pl.Date})
    stock_df = pl.DataFrame(
        [
            {
                "ts_code": "600001.SH",
                "name": "测试甲",
                "exchange": "SH",
                "board": "MAIN",
                "industry_l1": "银行",
                "list_date": date(2020, 1, 1),
                "delist_date": None,
                "is_delisted": False,
            },
            {
                "ts_code": "600002.SH",
                "name": "测试乙",
                "exchange": "SH",
                "board": "MAIN",
                "industry_l1": "科技",
                "list_date": date(2020, 1, 1),
                "delist_date": None,
                "is_delisted": False,
            },
        ],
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
    bars_rows = []
    # 600001.SH: 10.0 -> 11.0 -> 10.5 -> 12.0 (adj 1.0 -> 1.0 -> 1.0 -> 1.0)
    closes_1 = [10.0, 10.0, 11.0, 10.5, 12.0, 12.5]
    # 600002.SH: 20.0 -> split on 6/5 (close 10.0, adj 2.0 => same adjusted value!)
    closes_2 = [20.0, 20.0, 22.0, 10.0, 9.0, 8.0]
    adjs_2 = [1.0, 1.0, 1.0, 2.0, 2.0, 2.0]
    for idx, d in enumerate(dates):
        for code, close, adj in (
            ("600001.SH", closes_1[idx], 1.0),
            ("600002.SH", closes_2[idx], adjs_2[idx]),
        ):
            bars_rows.append(
                {
                    "ts_code": code,
                    "trade_date": d,
                    "open": close,
                    "high": close,
                    "low": close,
                    "close": close,
                    "pre_close": close,
                    "adj_factor": adj,
                    "volume": 100000.0,
                    "amount": close * 100000.0,
                    "turnover_rate": 1.0,
                    "total_mv": 1e9,
                    "circ_mv": 1e9,
                    "up_limit": close * 1.1,
                    "down_limit": close * 0.9,
                    "is_suspended": False,
                    "is_st": False,
                }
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
    idx_df = pl.DataFrame(
        [
            {
                "index_code": "000300.SH",
                "trade_date": d,
                "open": 3000.0 + i * 30.0,
                "high": 3010.0 + i * 30.0,
                "low": 2990.0 + i * 30.0,
                "close": 3000.0 + i * 30.0,
                "pct_chg": 1.0,
                "amount": 1e11,
            }
            for i, d in enumerate(dates)
        ],
        schema={
            "index_code": pl.String,
            "trade_date": pl.Date,
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
            "pct_chg": pl.Float64,
            "amount": pl.Float64,
        },
    )
    store.apply_updates(
        lambda _r: [
            ("trade_calendar", cal_df, None),
            ("stock_basic", stock_df, None),
            ("daily_bars", bars_df, 2025),
            ("index_daily", idx_df, None),
        ]
    )
    return store


def test_journal_performance_empty(tmp_path: Path) -> None:
    db_path = tmp_path / "workspace.db"
    initialize_database(db_path)
    store = _seed_market(tmp_path)
    result = compute_journal_performance(db_path, store, initial_capital=100_000.0)
    assert result["has_trades"] is False
    assert result["capital_source"] == "NONE"
    assert result["nav_series"] == []
    kpis = result["kpis"]
    assert isinstance(kpis, dict)
    assert kpis["initial_capital"] == 100_000.0
    assert kpis["current_equity"] == 100_000.0


def test_journal_performance_rolling_equity_fees_and_attributions(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "workspace.db"
    initialize_database(db_path)
    store = _seed_market(tmp_path)

    with transaction(db_path, immediate=True) as db:
        db.execute(
            """INSERT INTO strategies
            (id, version, yaml_content, content_hash, is_builtin, is_active)
            VALUES ('strat_a', '1', '{}', 'h1', 0, 1),
                   ('strat_b', '1', '{}', 'h2', 0, 1)"""
        )
        s1 = db.execute(
            """INSERT INTO daily_screening_snapshots
            (trade_date, strategy_id, auto_regime, effective_regime,
             is_manual_override, active_sub_strategy, universe_size)
            VALUES ('2025-06-03', 'strat_a', 'BULL_LARGE', 'BULL_LARGE', 0, 'a', 2)
            RETURNING id"""
        ).fetchone()[0]
        s2 = db.execute(
            """INSERT INTO daily_screening_snapshots
            (trade_date, strategy_id, auto_regime, effective_regime,
             is_manual_override, active_sub_strategy, universe_size)
            VALUES ('2025-06-03', 'strat_b', 'OSC_SMALL', 'OSC_SMALL', 0, 'b', 2)
            RETURNING id"""
        ).fetchone()[0]
        # Closed trade on strat_a: buy 1000 @ 10.0 on 6/3, sell 1000 @ 12.0 on 6/6
        db.execute(
            """INSERT INTO trade_journal (
                ts_code, entry_date, entry_price, entry_shares,
                exit_date, exit_price, exit_shares,
                regime_at_entry, snapshot_id
            ) VALUES ('600001.SH', '2025-06-03', 10.0, 1000,
                      '2025-06-06', 12.0, 1000, 'BULL_LARGE', ?)""",
            (s1,),
        )
        # Open split-adjusted trade on strat_b: buy 500 @ 20.0 on 6/3 (adj 1 -> 2)
        db.execute(
            """INSERT INTO trade_journal (
                ts_code, entry_date, entry_price, entry_shares,
                regime_at_entry, snapshot_id
            ) VALUES ('600002.SH', '2025-06-03', 20.0, 500, 'OSC_SMALL', ?)""",
            (s2,),
        )

    gross = compute_journal_performance(
        db_path, store, initial_capital=50_000.0, include_fees=False
    )
    net = compute_journal_performance(
        db_path, store, initial_capital=50_000.0, include_fees=True
    )
    assert gross["has_trades"] is True
    assert gross["capital_source"] == "USER"
    # Gross: trade 1 realized +2000;
    # trade 2 open mv = 500 * 8.0 * (2/1) = 8000 (cost 10000 => -2000)
    # Total gross PnL = 0.0
    assert gross["kpis"]["realized_pnl"] == pytest.approx(2000.0)  # type: ignore[index]
    assert gross["kpis"]["unrealized_pnl"] == pytest.approx(-2000.0)  # type: ignore[index]
    assert gross["kpis"]["total_pnl"] == pytest.approx(0.0)  # type: ignore[index]
    assert gross["kpis"]["total_estimated_fees"] == 0.0  # type: ignore[index]

    # Net fees reduce total PnL below gross.
    assert net["kpis"]["total_estimated_fees"] > 0.0  # type: ignore[index]
    assert net["kpis"]["total_pnl"] < gross["kpis"]["total_pnl"]  # type: ignore[index]
    assert len(net["monthly_returns"]) == 2  # type: ignore[arg-type]
    assert len(net["open_positions"]) == 1  # type: ignore[arg-type]
    assert net["open_positions"][0]["name"] == "测试乙"  # type: ignore[index]
    assert len(net["symbol_attribution"]) == 2  # type: ignore[arg-type]
    assert len(net["regime_attribution"]) == 2  # type: ignore[arg-type]

    # Strategy filter isolates strat_a only.
    only_a = compute_journal_performance(
        db_path, store, strategy_id="strat_a", include_fees=False
    )
    assert only_a["capital_source"] == "INFERRED_PEAK_COST"
    assert only_a["kpis"]["initial_capital"] == pytest.approx(10_000.0)  # type: ignore[index]
    assert only_a["kpis"]["total_pnl"] == pytest.approx(2000.0)  # type: ignore[index]
    assert only_a["kpis"]["open_trades"] == 0  # type: ignore[index]
    assert only_a["kpis"]["win_rate"] == pytest.approx(1.0)  # type: ignore[index]
    assert any(w["code"] == "CAPITAL_INFERRED" for w in only_a["warnings"])  # type: ignore[attr-defined]

    # CAPITAL_EXCEEDED warning when initial_capital < peak deployed cost.
    too_small = compute_journal_performance(
        db_path, store, initial_capital=5_000.0, strategy_id="strat_a"
    )
    assert any(w["code"] == "CAPITAL_EXCEEDED" for w in too_small["warnings"])  # type: ignore[attr-defined]


def test_journal_performance_clamps_to_latest_synced_bar_not_future_calendar(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "workspace.db"
    initialize_database(db_path)
    store = ParquetStore(tmp_path / "data")
    cal_df = pl.DataFrame(
        {
            "trade_date": [
                date(2026, 12, 24),
                date(2026, 12, 25),
                date(2026, 12, 28),
                date(2026, 12, 29),
                date(2026, 12, 30),
                date(2026, 12, 31),
            ]
        },
        schema={"trade_date": pl.Date},
    )
    bars_df = pl.DataFrame(
        [
            {
                "ts_code": "600001.SH",
                "trade_date": date(2026, 12, 24),
                "open": 10.0,
                "high": 10.2,
                "low": 9.9,
                "close": 10.0,
                "pre_close": 10.0,
                "adj_factor": 1.0,
                "volume": 100000.0,
                "amount": 1000000.0,
                "turnover_rate": 1.0,
                "total_mv": 1e9,
                "circ_mv": 1e9,
                "up_limit": 11.0,
                "down_limit": 9.0,
                "is_suspended": False,
                "is_st": False,
            }
        ],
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
        lambda _r: [("trade_calendar", cal_df, None), ("daily_bars", bars_df, 2026)]
    )
    with transaction(db_path, immediate=True) as db:
        db.execute(
            """INSERT INTO trade_journal (
                ts_code, entry_date, entry_price, entry_shares
            ) VALUES ('600001.SH', '2026-12-24', 10.0, 1000)"""
        )

    result = compute_journal_performance(db_path, store, initial_capital=100_000.0)
    assert result["end_date"] == date(2026, 12, 24)
    assert len(result["nav_series"]) == 1  # type: ignore[arg-type]
    assert result["kpis"]["annualized_return"] is None  # type: ignore[index]
    assert result["kpis"]["sharpe_ratio"] is None  # type: ignore[index]


def test_same_day_rebalance_reuses_cash_and_extreme_nav_never_overflows(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "workspace.db"
    initialize_database(db_path)
    store = ParquetStore(tmp_path / "data")
    sessions = [
        date(2025, 6, 3),
        date(2025, 6, 4),
        date(2025, 6, 5),
        date(2025, 6, 6),
        date(2025, 6, 9),
    ]
    cal_df = pl.DataFrame({"trade_date": sessions}, schema={"trade_date": pl.Date})
    rows = []
    for d in sessions:
        rows.append(
            (
                "600001.SH", d, 10.0, 10.5, 9.5, 10.0, 10.0, 1.0,
                1e6, 1e7, 1.0, 1e9, 1e9, 11.0, 9.0, False, False,
            )
        )
        rows.append(
            (
                "600002.SH", d, 10.0, 10.5, 9.5, 100.0 if d == sessions[-1] else 10.0,
                10.0, 1.0, 1e6, 1e7, 1.0, 1e9, 1e9, 110.0, 9.0, False, False,
            )
        )
    bars_df = pl.DataFrame(
        rows,
        orient="row",
        schema={
            "ts_code": pl.String, "trade_date": pl.Date,
            "open": pl.Float64, "high": pl.Float64, "low": pl.Float64,
            "close": pl.Float64, "pre_close": pl.Float64, "adj_factor": pl.Float64,
            "volume": pl.Float64, "amount": pl.Float64, "turnover_rate": pl.Float64,
            "total_mv": pl.Float64, "circ_mv": pl.Float64,
            "up_limit": pl.Float64, "down_limit": pl.Float64,
            "is_suspended": pl.Boolean, "is_st": pl.Boolean,
        },
    )
    store.apply_updates(
        lambda _r: [("trade_calendar", cal_df, None), ("daily_bars", bars_df, 2025)]
    )
    with transaction(db_path, immediate=True) as db:
        # Sell 600001.SH on 6/5 and buy 600002.SH on the exact same day (6/5)
        db.execute(
            """INSERT INTO trade_journal (
                ts_code, entry_date, entry_price, entry_shares,
                exit_date, exit_price, exit_shares
            ) VALUES (
                '600001.SH', '2025-06-03', 10.0, 1000, '2025-06-05', 10.0, 1000
            )"""
        )
        db.execute(
            """INSERT INTO trade_journal (
                ts_code, entry_date, entry_price, entry_shares
            ) VALUES ('600002.SH', '2025-06-05', 10.0, 1000)"""
        )

    inferred = compute_journal_performance(db_path, store, include_fees=False)
    # Peak cash must be 10,000 (not 20,000) because prior sell settles before buy.
    assert inferred["kpis"]["initial_capital"] == pytest.approx(10_000.0)  # type: ignore[index]
    assert not any(w["code"] == "CAPITAL_EXCEEDED" for w in inferred["warnings"])  # type: ignore[attr-defined]

    # Tiny user capital with huge gain over 5 sessions must not raise OverflowError.
    extreme = compute_journal_performance(
        db_path, store, initial_capital=1.0, include_fees=False
    )
    assert extreme["kpis"]["annualized_return"] is None  # type: ignore[index]
