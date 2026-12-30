"""End-to-end API tests for multi-account ledger, TWR flows, and screening."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient

from quant_engine.config import WorkspaceConfig, initialize_workspace
from quant_engine.data.store import ParquetStore
from quant_engine.db.sqlite import initialize_database, transaction
from quant_engine.local_api import create_app
from quant_engine.workspace import bundle

_TOKEN = "accounts-test-token"
_HEADERS = {"X-Session-Token": _TOKEN}


def _seed_market(store: ParquetStore) -> None:
    d1 = date(2025, 6, 2)
    d2 = date(2025, 6, 3)
    d3 = date(2025, 6, 4)
    cal = pl.DataFrame(
        {"trade_date": [d1, d2, d3]},
        schema=store.schema("trade_calendar"),
    )
    basic = pl.DataFrame(
        {
            "ts_code": ["000001.SZ", "600000.SH"],
            "name": ["平安银行", "浦发银行"],
            "exchange": ["SZSE", "SSE"],
            "board": ["MAIN", "MAIN"],
            "industry_l1": ["银行", "银行"],
            "list_date": [date(2000, 1, 1), date(2000, 1, 1)],
            "delist_date": [None, None],
            "is_delisted": [False, False],
        },
        schema=store.schema("stock_basic"),
    )
    bars = pl.DataFrame(
        {
            "ts_code": [
                "000001.SZ",
                "000001.SZ",
                "000001.SZ",
                "600000.SH",
                "600000.SH",
                "600000.SH",
            ],
            "trade_date": [d1, d2, d3, d1, d2, d3],
            "open": [10.0, 10.5, 11.0, 20.0, 20.0, 20.0],
            "high": [10.5, 11.2, 11.5, 20.5, 20.5, 20.5],
            "low": [9.8, 10.2, 10.8, 19.8, 19.8, 19.8],
            "close": [10.0, 11.0, 11.0, 20.0, 20.0, 20.0],
            "pre_close": [10.0, 10.0, 11.0, 20.0, 20.0, 20.0],
            "adj_factor": [1.0, 1.0, 1.0, 1.0, 1.0, 1.0],
            "volume": [100000.0, 100000.0, 100000.0, 100000.0, 100000.0, 100000.0],
            "amount": [1e6, 1.1e6, 1.1e6, 2e6, 2e6, 2e6],
            "turnover_rate": [1.0, 1.0, 1.0, 1.0, 1.0, 1.0],
            "total_mv": [1e10, 1e10, 1e10, 1e10, 1e10, 1e10],
            "circ_mv": [1e10, 1e10, 1e10, 1e10, 1e10, 1e10],
            "up_limit": [11.0, 11.0, 12.1, 22.0, 22.0, 22.0],
            "down_limit": [9.0, 9.0, 9.9, 18.0, 18.0, 18.0],
            "is_suspended": [False, False, False, False, False, False],
            "is_st": [False, False, False, False, False, False],
        },
        schema=store.schema("daily_bars"),
    )
    index_df = pl.DataFrame(
        {
            "index_code": ["000300.SH", "000300.SH", "000300.SH"],
            "trade_date": [d1, d2, d3],
            "open": [4000.0, 4000.0, 4000.0],
            "high": [4020.0, 4020.0, 4020.0],
            "low": [3990.0, 3990.0, 3990.0],
            "close": [4000.0, 4040.0, 4000.0],
            "pct_chg": [0.0, 1.0, -0.99],
            "amount": [1e8, 1e8, 1e8],
        },
        schema=store.schema("index_daily"),
    )
    regime_df = pl.DataFrame(
        {
            "trade_date": [d1, d2, d3],
            "raw_regime": ["BULL_LARGE", "BULL_LARGE", "BULL_LARGE"],
            "confirmed_regime": ["BULL_LARGE", "BULL_LARGE", "BULL_LARGE"],
            "is_circuit_breaker": [False, False, False],
            "days_in_regime": [5, 6, 7],
            "cooldown_remaining": [0, 0, 0],
            "confidence_score": [0.8, 0.85, 0.82],
            "breadth_ma20": [0.7, 0.72, 0.71],
            "comp_idx_dev": [0.03, 0.04, 0.03],
            "comp_ma20_slope": [0.01, 0.01, 0.01],
            "style_spread_20d": [0.02, 0.02, 0.02],
            "mkt_amt_ratio": [1.1, 1.2, 1.15],
            "panic_drop_ratio": [0.01, 0.01, 0.01],
        },
        schema=store.schema("market_regime_daily"),
    )
    store.write("trade_calendar", cal)
    store.write("stock_basic", basic)
    store.write("daily_bars", bars, year=2025)
    store.write("index_daily", index_df)
    store.write("market_regime_daily", regime_df)


def _client(config: WorkspaceConfig) -> TestClient:
    return TestClient(
        create_app(8765, _TOKEN, config),
        base_url="http://127.0.0.1:8765",
        headers=_HEADERS,
    )


def test_account_crud_cash_flows_calibration_and_backup_roundtrip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ws_dir = tmp_path / "ws"
    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(ws_dir))
    config = initialize_workspace()
    initialize_database(config.database_path)
    store = ParquetStore(config.data_dir)
    _seed_market(store)

    with _client(config) as client:
        # First account becomes default automatically.
        r1 = client.post(
            "/api/v1/accounts",
            json={
                "name": "主力多因子户",
                "initial_capital": 100000,
                "strategy_id": "a_share_mf_focus_v3",
                "include_fees": False,
            },
        )
        assert r1.status_code == 201, r1.text
        acc1 = r1.json()["account"]
        assert acc1["is_default"] is True
        assert acc1["current_equity"] == 100000.0
        assert acc1["current_cash"] == 100000.0

        # Performance endpoint returns ACCOUNT capital_source even with no trades.
        perf_empty = client.get(f"/api/v1/journal/performance?account_id={acc1['id']}")
        assert perf_empty.status_code == 200, perf_empty.text
        pe = perf_empty.json()
        assert pe["capital_source"] == "ACCOUNT"
        assert pe["account_id"] == acc1["id"]
        assert pe["account_name"] == "主力多因子户"
        assert pe["kpis"]["current_equity"] == pytest.approx(100000.0)
        assert pe["kpis"]["current_cash"] == pytest.approx(100000.0)

        # Duplicate name -> 409 CONFLICT.
        dup = client.post(
            "/api/v1/accounts",
            json={"name": "主力多因子户", "initial_capital": 50000},
        )
        assert dup.status_code == 409

        # Buy trade on d1 (1000 shares @ 10.0 = 10,000 cost).
        tr = client.post(
            "/api/v1/journal/trades",
            json={
                "ts_code": "000001.SZ",
                "entry_date": "2025-06-02",
                "entry_price": 10.0,
                "entry_shares": 1000,
                "account_id": acc1["id"],
            },
        )
        assert tr.status_code == 201, tr.text

        # On d2 close=11.0 -> mv=11,000, cash=90,000, equity=101,000 (+1%).
        # Deposit 100,000 on d3 -> cash=190,000, mv=11,000, equity=201,000.
        dep = client.post(
            f"/api/v1/accounts/{acc1['id']}/cash-flows",
            json={
                "flow_date": "2025-06-04",
                "flow_type": "DEPOSIT",
                "amount": 100000,
                "note": "银证转账",
            },
        )
        assert dep.status_code == 201, dep.text
        after_dep = dep.json()["account"]
        assert after_dep["net_deposits"] == 100000.0
        assert after_dep["net_capital"] == 200000.0
        assert after_dep["current_equity"] == pytest.approx(201000.0)
        assert after_dep["total_return"] == pytest.approx(0.01, abs=1e-4)
        assert after_dep["total_pnl"] == pytest.approx(1000.0)

        # Calibration below current market value (11,000) is rejected.
        bad_cal = client.post(
            f"/api/v1/accounts/{acc1['id']}/calibrate",
            json={
                "as_of_date": "2025-06-04",
                "mode": "equity",
                "target_value": 5000,
            },
        )
        assert bad_cal.status_code == 400

        # Valid equity calibration to 201,500 (+500 dividend/interest).
        cal = client.post(
            f"/api/v1/accounts/{acc1['id']}/calibrate",
            json={
                "as_of_date": "2025-06-04",
                "mode": "equity",
                "target_value": 201500,
            },
        )
        assert cal.status_code == 201, cal.text
        after_cal = cal.json()["account"]
        assert after_cal["calibration_total"] == pytest.approx(500.0)
        assert after_cal["current_equity"] == pytest.approx(201500.0)
        assert after_cal["current_cash"] == pytest.approx(190500.0)
        assert after_cal["last_calibration_date"] == "2025-06-04"

        # Deposit dated after latest synced market bar (2025-06-04) applies immediately.
        dep_late = client.post(
            f"/api/v1/accounts/{acc1['id']}/cash-flows",
            json={
                "flow_date": "2025-06-05",
                "flow_type": "DEPOSIT",
                "amount": 10000,
                "note": "盘后新增入金",
            },
        )
        assert dep_late.status_code == 201, dep_late.text
        after_late = dep_late.json()["account"]
        assert after_late["as_of_date"] == "2025-06-05"
        assert after_late["net_deposits"] == pytest.approx(110000.0)
        assert after_late["current_equity"] == pytest.approx(211500.0)
        assert after_late["current_cash"] == pytest.approx(200500.0)

        # Performance endpoint validates after trades, deposits, and calibration.
        perf_full = client.get(
            f"/api/v1/journal/performance?account_id={acc1['id']}&include_fees=false"
        )
        assert perf_full.status_code == 200, perf_full.text
        pf = perf_full.json()
        assert pf["capital_source"] == "ACCOUNT"
        assert pf["account_id"] == acc1["id"]
        assert pf["account_name"] == "主力多因子户"
        assert pf["kpis"]["current_equity"] == pytest.approx(211500.0)
        assert pf["kpis"]["current_cash"] == pytest.approx(200500.0)

        # Backup round-trip keeps accounts, cash flows, and trade linkage.
        backup_file = tmp_path / "accounts.tidebackup"
        bundle.export_backup(config, backup_file)
        restore_parent = tmp_path / "restored"
        restore_parent.mkdir()
        preview = bundle.preview_backup(backup_file)
        res = bundle.restore_backup(
            config, backup_file, restore_parent, preview.preview_token
        )
        restored_db = restore_parent / res.folder_name / "workspace.db"
        assert restored_db.is_file()
        with transaction(restored_db) as db:
            assert db.execute("SELECT COUNT(*) FROM trading_accounts").fetchone() == (
                1,
            )
            assert db.execute("SELECT COUNT(*) FROM account_cash_flows").fetchone() == (
                3,
            )
            assert db.execute(
                "SELECT account_id FROM trade_journal LIMIT 1"
            ).fetchone() == (acc1["id"],)


def test_screening_isolates_holdings_and_uses_derived_equity_per_account(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ws_dir = tmp_path / "ws_iso"
    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(ws_dir))
    config = initialize_workspace()
    initialize_database(config.database_path)
    store = ParquetStore(config.data_dir)
    _seed_market(store)

    with _client(config) as client:
        a1 = client.post(
            "/api/v1/accounts",
            json={
                "name": "账户A",
                "initial_capital": 100000,
                "strategy_id": "a_share_mf_focus_v3",
                "include_fees": False,
            },
        ).json()["account"]
        a2 = client.post(
            "/api/v1/accounts",
            json={
                "name": "账户B",
                "initial_capital": 50000,
                "strategy_id": "a_share_st_focus_v2",
                "include_fees": False,
            },
        ).json()["account"]

        # Account A holds 000001.SZ (1000 sh @ 10.0 on d1, mv=11,000 on d3).
        client.post(
            "/api/v1/journal/trades",
            json={
                "ts_code": "000001.SZ",
                "entry_date": "2025-06-02",
                "entry_price": 10.0,
                "entry_shares": 1000,
                "account_id": a1["id"],
            },
        )
        # Account B holds 600000.SH (500 sh @ 20.0 on d1, mv=10,000 on d3).
        client.post(
            "/api/v1/journal/trades",
            json={
                "ts_code": "600000.SH",
                "entry_date": "2025-06-02",
                "entry_price": 20.0,
                "entry_shares": 500,
                "account_id": a2["id"],
            },
        )

        # Screening under Account A sees only 000001.SZ, equity=101,000.
        run_a = client.post(
            "/api/v1/screening/run",
            json={
                "strategy_id": "a_share_mf_focus_v3",
                "trade_date": "2025-06-04",
                "account_id": a1["id"],
            },
        )
        assert run_a.status_code == 200, run_a.text
        body_a = run_a.json()
        assert [h["ts_code"] for h in body_a["holding_advisories"]] == ["000001.SZ"]
        sum_a = body_a["execution_summary"]
        assert sum_a["account_id"] == a1["id"]
        assert sum_a["account_capital"] == pytest.approx(101000.0)
        assert sum_a["current_market_value"] == pytest.approx(11000.0)
        assert sum_a["current_cash"] == pytest.approx(90000.0)

        # Snapshot detail under Account B sees only 600000.SH, equity=50,000.
        snap_id = body_a["snapshot_id"]
        detail_b = client.get(
            f"/api/v1/screening/snapshots/{snap_id}?account_id={a2['id']}"
        )
        assert detail_b.status_code == 200, detail_b.text
        body_b = detail_b.json()
        assert [h["ts_code"] for h in body_b["holding_advisories"]] == ["600000.SH"]
        sum_b = body_b["execution_summary"]
        assert sum_b["account_id"] == a2["id"]
        assert sum_b["account_capital"] == pytest.approx(50000.0)
        assert sum_b["current_market_value"] == pytest.approx(10000.0)
        assert sum_b["current_cash"] == pytest.approx(40000.0)
