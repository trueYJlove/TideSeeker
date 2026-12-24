"""Tests for isolated cross-asset ETF storage, split repair, and RP strategy."""

from __future__ import annotations

import json
import math
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient

from quant_engine.backtest.etf import (
    _cap_weights,
    compute_etf_weights,
    simulate_etf_portfolio,
)
from quant_engine.backtest.portfolio import default_portfolio_settings
from quant_engine.backtest.run import run_backtest
from quant_engine.config import initialize_workspace
from quant_engine.data.base import Row
from quant_engine.data.etl import merge_etf_bars
from quant_engine.data.providers.baostock import reconcile_etf_splits
from quant_engine.data.store import ParquetStore
from quant_engine.db.sqlite import initialize_database
from quant_engine.factors.registry import FactorRegistry
from quant_engine.local_api import create_app
from quant_engine.strategy.schema import (
    BUILTIN_STRATEGIES,
    EtfAllocationConfig,
    load_strategy,
    parse_strategy,
)


def _weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    cur = start
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _synthetic_etf_bars(days: list[date]) -> pl.DataFrame:
    # Deterministic oscillating paths with distinct volatilities so RP caps bond at 50%.
    specs = {
        "518880.SH": (5.0, 0.012, 0.0005),
        "513500.SH": (2.0, 0.018, 0.0006),
        "511010.SH": (100.0, 0.0015, 0.00015),
        "510880.SH": (3.0, 0.015, 0.0004),
    }
    rows: list[dict[str, object]] = []
    for code, (base, amp, drift) in specs.items():
        price = base
        prev = base
        for i, day in enumerate(days):
            step = drift + amp * math.sin(i * 0.7)
            close_p = round(price * (1.0 + step), 3)
            open_p = round(prev * (1.0 + step * 0.3), 3)
            rows.append(
                {
                    "ts_code": code,
                    "trade_date": day,
                    "open": open_p,
                    "high": max(open_p, close_p) * 1.005,
                    "low": min(open_p, close_p) * 0.995,
                    "close": close_p,
                    "pre_close": prev,
                    "adj_factor": 1.0,
                    "volume": 1_000_000.0,
                    "amount": 1_000_000.0 * close_p,
                }
            )
            prev = close_p
            price = close_p
    schema = ParquetStore(Path(".")).schema("etf_bars")
    return pl.DataFrame(rows, schema=schema)


def test_reconcile_etf_splits_handles_halt_split_and_dividends() -> None:
    # 513100.SH-like 1-for-5 split immediately following a zero-volume halt day.
    rows: list[Row] = [
        {
            "trade_date": "2022-01-12",
            "close": 5.192,
            "pre_close": 5.101,
            "adj_factor": 1.0,
            "volume": 1000.0,
        },
        {
            "trade_date": "2022-01-13",
            "close": 5.192,
            "pre_close": 5.192,
            "adj_factor": 1.0,
            "volume": 0.0,
        },
        {
            "trade_date": "2022-01-14",
            "close": 1.015,
            "pre_close": 1.038,
            "adj_factor": 1.0,
            "volume": 10000.0,
        },
        {
            "trade_date": "2022-01-17",
            "close": 1.020,
            "pre_close": 1.015,
            "adj_factor": 1.0,
            "volume": 9000.0,
        },
    ]
    reconcile_etf_splits(rows)
    assert rows[0]["adj_factor"] == pytest.approx(1.0)
    assert rows[1]["adj_factor"] == pytest.approx(1.0)
    assert rows[2]["adj_factor"] == pytest.approx(5.0)
    assert rows[3]["adj_factor"] == pytest.approx(5.0)

    # Cash dividend already covered by BaoStock adjust_factor must NOT double-scale.
    div_rows: list[Row] = [
        {
            "trade_date": "2026-01-20",
            "close": 3.217,
            "pre_close": 3.200,
            "adj_factor": 1.733,
            "volume": 1000.0,
        },
        {
            "trade_date": "2026-01-21",
            "close": 3.100,
            "pre_close": 3.074,
            "adj_factor": 1.733 * (3.217 / 3.074),
            "volume": 1000.0,
        },
    ]
    reconcile_etf_splits(div_rows)
    assert div_rows[1]["adj_factor"] == pytest.approx(1.733 * (3.217 / 3.074))


def test_merge_etf_bars_preserves_continuity_across_seam() -> None:
    schema = ParquetStore(Path(".")).schema("etf_bars")
    existing = pl.DataFrame(
        [
            {
                "ts_code": "513500.SH",
                "trade_date": date(2022, 3, 28),
                "open": 2.73,
                "high": 2.74,
                "low": 2.72,
                "close": 2.735,
                "pre_close": 2.729,
                "adj_factor": 1.0,
                "volume": 1000.0,
                "amount": 2735.0,
            }
        ],
        schema=schema,
    )
    incoming = pl.DataFrame(
        [
            {
                "ts_code": "513500.SH",
                "trade_date": date(2022, 3, 30),
                "open": 1.395,
                "high": 1.40,
                "low": 1.38,
                "close": 1.39,
                "pre_close": 1.368,
                "adj_factor": 1.0,
                "volume": 2000.0,
                "amount": 2780.0,
            }
        ],
        schema=schema,
    )
    merged = merge_etf_bars(existing, incoming)
    assert merged.height == 2
    assert merged.filter(pl.col("trade_date") == date(2022, 3, 30))[
        "adj_factor"
    ].item() == pytest.approx(2.0)


def test_invalid_etf_allocation_rejected() -> None:
    registry = FactorRegistry()
    raw = (BUILTIN_STRATEGIES / "cross_asset_etf_rp_v1.yaml").read_text(
        encoding="utf-8"
    )
    with pytest.raises(ValueError, match="Unsupported ETF code"):
        parse_strategy(raw.replace("518880.SH", "600000.SH"), registry)
    with pytest.raises(ValueError, match="max_weight"):
        parse_strategy(raw.replace("max_weight: 0.50", "max_weight: 0.20"), registry)
    with pytest.raises(ValueError, match="cannot be combined"):
        parse_strategy(
            raw + "\nmacro_routes:\n  MACRO_BULL: all_weather_rp\n"
            "  MACRO_DEFENSIVE: all_weather_rp\n",
            registry,
        )


def test_etf_weights_strictly_causal_and_capped() -> None:
    days = _weekdays(date(2024, 1, 2), 90)
    bars = _synthetic_etf_bars(days)
    alloc = EtfAllocationConfig(
        mode="inverse_vol_rp",
        symbols=["518880.SH", "513500.SH", "511010.SH", "510880.SH"],
        vol_window_days=60,
        max_weight=0.50,
        rebalance_deadband=0.05,
    )
    cutoff = days[70]
    w_before = compute_etf_weights(bars, alloc, cutoff)
    assert sum(float(str(r["target_weight"])) for r in w_before) == pytest.approx(1.0)
    assert max(float(str(r["target_weight"])) for r in w_before) <= 0.50 + 1e-9
    # Low-volatility bond ETF should receive the capped 50% share.
    by_code = {str(r["ts_code"]): float(str(r["target_weight"])) for r in w_before}
    assert by_code["511010.SH"] == pytest.approx(0.50)

    # Mutate all prices strictly after cutoff; cutoff weights must be bit-identical.
    tampered = bars.with_columns(
        close=pl.when(pl.col("trade_date") > cutoff)
        .then(pl.col("close") * 3.0)
        .otherwise(pl.col("close")),
        adj_factor=pl.when(pl.col("trade_date") > cutoff)
        .then(pl.col("adj_factor") * 5.0)
        .otherwise(pl.col("adj_factor")),
    )
    assert compute_etf_weights(tampered, alloc, cutoff) == w_before
    assert _cap_weights({"a": 10.0, "b": 1.0, "c": 1.0}, 0.50)["a"] == pytest.approx(
        0.50
    )


def test_etf_backtest_and_api_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(tmp_path / "ws"))
    config = initialize_workspace()
    initialize_database(config.database_path)
    days = _weekdays(date(2024, 1, 2), 110)
    etf_bars = _synthetic_etf_bars(days)
    store = ParquetStore(config.data_dir)
    store.write("etf_bars", etf_bars)
    store.write(
        "trade_calendar",
        pl.DataFrame({"trade_date": days}, schema=store.schema("trade_calendar")),
    )

    registry = FactorRegistry()
    strategy = load_strategy(
        BUILTIN_STRATEGIES / "cross_asset_etf_rp_v1.yaml", registry
    )
    settings = default_portfolio_settings(strategy, {"initial_cash": 150_000.0})
    assert settings.stamp_duty_rate == 0.0
    assert settings.rebalance_period_days == 20
    assert settings.rebalance_on_regime_change is False
    assert settings.lot_size_100 is True

    # Confirm zero pollution of A-share tables.
    assert store.market_date_bounds() is None
    assert store.etf_date_bounds() == (days[0], days[-1])

    run = run_backtest(
        config,
        strategy,
        registry,
        days[65],
        days[-1],
        settings=settings,
    )
    assert not run.validation.portfolio.daily_nav.is_empty()
    assert not run.validation.portfolio.trades.is_empty()
    assert (run.validation.portfolio.trades["stamp_duty"] == 0.0).all()
    audit = json.loads((run.artifact_dir / "audit_summary.json").read_text("utf-8"))
    assert audit["strategy"] == "cross_asset_etf_rp_v1"
    assert audit["trade_count"] > 0
    assert audit["initial_cash"] == pytest.approx(150_000.0)
    assert audit["final_equity"] == pytest.approx(
        float(run.validation.portfolio.daily_nav["equity"][-1])
    )
    assert audit["total_return"] == pytest.approx(
        audit["final_equity"] / 150_000.0 - 1.0
    )
    assert audit["total_commission"] > 0
    assert audit["total_stamp_duty"] == pytest.approx(0.0)
    assert audit["estimated_slippage_cost"] > 0
    assert audit["total_turnover"] > 0
    assert audit["active_signal_days"] > 0
    assert isinstance(audit["empty_signal_days"], int)

    # Verify API endpoints: strategies, screening, snapshot detail with ETF names.
    _, _ = simulate_etf_portfolio(
        etf_bars,
        days,
        strategy,
        start=days[65],
        end=days[-1],
        settings=settings,
    )
    token = "test-session-token"
    headers = {"X-Session-Token": token}
    app = create_app(8765, token, config)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        listed = client.get("/api/v1/strategies", headers=headers)
        assert listed.status_code == 200
        assert any(
            item["id"] == "cross_asset_etf_rp_v1" for item in listed.json()["items"]
        )
        detail = client.get("/api/v1/strategies/cross_asset_etf_rp_v1", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["parsed_config"]["etf_allocation"]["max_weight"] == 0.5

        scr = client.post(
            "/api/v1/screening/run",
            json={"strategy_id": "cross_asset_etf_rp_v1"},
            headers=headers,
        )
        assert scr.status_code == 200
        scr_body = scr.json()
        assert scr_body["status"] == "ok"
        assert scr_body["universe_size"] == 4
        assert scr_body["rebalance_period_days"] == 20
        snap_id = scr_body["snapshot_id"]
        assert snap_id is not None

        snap = client.get(f"/api/v1/screening/snapshots/{snap_id}", headers=headers)
        assert snap.status_code == 200
        cands = snap.json()["candidates"]
        assert len(cands) == 4
        assert any(c.get("name") == "国泰5年国债ETF" for c in cands)
