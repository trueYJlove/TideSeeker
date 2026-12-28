import json
from datetime import date
from pathlib import Path
from threading import Event
from time import monotonic, sleep

import polars as pl
import pytest
from fastapi.testclient import TestClient

from quant_engine.api.jobs import ProgressCallback
from quant_engine.config import initialize_workspace
from quant_engine.data.base import DateRange
from quant_engine.data.etl import IncrementalETL, SyncResult
from quant_engine.data.store import ParquetStore, SnapshotReader
from quant_engine.db.sqlite import initialize_database, transaction
from quant_engine.local_api import create_app


class _Provider:
    def __init__(self) -> None:
        self.aborted = Event()

    def abort(self) -> None:
        self.aborted.set()


def test_dashboard_s1_endpoints_and_strict_errors(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
) -> None:
    config = initialize_workspace()
    initialize_database(config.database_path)
    store = ParquetStore(config.data_dir)
    store.write("daily_bars", daily_bars, year=2025)
    store.write("stock_basic", stock_basic)
    store.write(
        "trade_calendar",
        pl.DataFrame(
            {"trade_date": [date(2025, 6, day) for day in (3, 4, 5)]},
            schema=store.schema("trade_calendar"),
        ),
    )
    with transaction(config.database_path, immediate=True) as db:
        db.execute(
            """INSERT INTO strategies
            (id, version, yaml_content, content_hash, is_builtin, is_active)
            VALUES ('seed', '1.0', '{}', 'hash', 0, 1)"""
        )
        snapshot = db.execute(
            """INSERT INTO daily_screening_snapshots
            (trade_date, strategy_id, auto_regime, effective_regime,
             is_manual_override, active_sub_strategy, universe_size)
            VALUES ('2025-06-05', 'seed', 'OSC_LARGE', 'OSC_LARGE', 0, 'seed', 1)
            RETURNING id"""
        ).fetchone()[0]
        db.execute(
            """INSERT INTO screening_candidates
            (snapshot_id, ts_code, rank_no, total_score, factor_breakdown_json,
             risk_tags_json)
            VALUES (?, '000001.SZ', 1, 0.75, ?, '[]')""",
            (snapshot, json.dumps({"value": {"raw": 1.0}})),
        )

        db.execute(
            "INSERT INTO screening_annotations "
            "VALUES (?, '000001.SZ', 'WATCH', 'keep note')",
            (snapshot,),
        )

    provider = _Provider()
    started = Event()
    monkeypatch.setattr("quant_engine.api.routes.data._provider", lambda *_: provider)

    def fake_sync(
        _etl: IncrementalETL,
        _window: DateRange,
        used_provider: object,
        *,
        run_id: str | None = None,
        cancel_event: Event | None = None,
        progress_callback: ProgressCallback | None = None,
    ) -> SyncResult:
        assert used_provider is provider
        started.set()
        assert cancel_event is not None
        cancel_event.wait(2)
        return SyncResult(run_id or "sync-run", "DONE")

    monkeypatch.setattr("quant_engine.data.etl.IncrementalETL.sync", fake_sync)
    token = "local-session-test-token"
    app = create_app(8765, token, config)
    generated_schema = app.openapi()
    operation_ids = {
        operation["operationId"]
        for path in generated_schema["paths"].values()
        for operation in path.values()
    }
    assert operation_ids == {
        "getSystemHealth",
        "listMarketVersions", "cleanupMarketVersions", "exportWorkspaceBackup",
        "previewWorkspaceBackup", "restoreWorkspaceBackup",
        "getSystemStatus",
        "getJob",
        "cancelJob",
        "getDataCoverage",
        "startDataSync",
        "getLatestRegime",
        "runScreening",
        "listScreeningSnapshots",
        "getScreeningSnapshot",
        "listStrategies",
        "setStrategyArchive",
        "setBacktestArchive",
        "deleteBacktest",
        "deleteStrategy",
        "deleteDataSyncRun",
        "startBacktest",
        "listBacktests",
        "getBacktestDetail",
        "getBacktestNav",
        "getBacktestQuantiles",
        "listBacktestTrades",
        "listDataSyncRuns",
        "getDataSyncRun",
        "listJournalTrades",
        "getJournalPerformance",
        "createJournalTrade",
        "batchCreateJournalTrades",
        "updateJournalTrade",
        "partialCloseJournalTrade",
        "deleteJournalTrade",
        "listTradingAccounts",
        "createTradingAccount",
        "updateTradingAccount",
        "deleteTradingAccount",
        "listAccountCashFlows",
        "createAccountCashFlow",
        "calibrateTradingAccount",
        "deleteAccountCashFlow",
        "claimUnassignedTrades",
        "updateScreeningCandidate",
        "listStockDirectory",
        "getStockBars",
        "getStockDailyRecords",
        "getStockAttribution",
        "getStrategyDetail",
        "validateStrategy",
        "createStrategy",
        "updateStrategy",
    }
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        headers = {"X-Session-Token": token}
        assert client.get("/api/v1/system/health", headers=headers).json() == {
            "status": "ok"
        }
        status_response = client.get("/api/v1/system/status", headers=headers)
        assert status_response.json()["schema_version"] == 10
        assert status_response.json()["workspace_dir"] == "<workspace>"
        assert str(workspace) not in status_response.text
        assert token not in status_response.text

        unauthorized = client.get("/api/v1/system/health")
        assert unauthorized.status_code == 401
        assert unauthorized.json()["error"]["code"] == "UNAUTHORIZED"
        forbidden = client.get(
            "/api/v1/system/health", headers={**headers, "Host": "outside.example"}
        )
        assert forbidden.status_code == 403
        assert forbidden.json()["error"]["code"] == "FORBIDDEN_HOST"
        validation = client.post(
            "/api/v1/data/sync",
            headers=headers,
            json={
                "provider": "baostock",
                "start": "2025-01-01",
                "end": "2025-02-01",
                "source_dir": "C:/secret",
            },
        )
        assert validation.status_code == 422
        assert validation.json()["error"]["code"] == "VALIDATION_ERROR"
        inverted = client.post(
            "/api/v1/data/sync",
            headers=headers,
            json={
                "provider": "baostock",
                "start": "2025-02-01",
                "end": "2025-01-01",
            },
        )
        assert inverted.status_code == 400
        assert inverted.json()["error"]["code"] == "INVALID_ARGUMENT"

        coverage = client.get("/api/v1/data/coverage", headers=headers).json()
        assert coverage["calendar"]["trading_sessions"] == 3
        assert coverage["daily_bars"]["valid_stock_count"] == 1
        assert "warnings" in coverage
        assert client.get("/api/v1/regime/latest", headers=headers).json() == {
            "regime": None,
            "short_term_sentiment": None,
            "macro_regime": None,
        }

        sync = client.post(
            "/api/v1/data/sync",
            headers=headers,
            json={"provider": "baostock", "start": "2025-06-03", "end": "2025-06-05"},
        )
        assert sync.status_code == 202
        job_id = sync.json()["job"]["id"]
        assert started.wait(2)
        job = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
        assert job.status_code == 200 and job.json()["id"] == job_id
        cancelled = client.post(f"/api/v1/jobs/{job_id}/cancel", headers=headers)
        assert cancelled.status_code == 200
        assert provider.aborted.wait(1)
        deadline = monotonic() + 2
        while client.get(f"/api/v1/jobs/{job_id}", headers=headers).json()[
            "status"
        ] not in {
            "CANCELLED",
            "FAILED",
        }:
            assert monotonic() < deadline
            sleep(0.01)
        terminal_cancel = client.post(f"/api/v1/jobs/{job_id}/cancel", headers=headers)
        assert terminal_cancel.status_code == 409
        assert terminal_cancel.json()["error"]["code"] == "CONFLICT"

        no_regime = client.post(
            "/api/v1/screening/run",
            headers=headers,
            json={"strategy_id": "a_share_mf_focus_v3", "trade_date": "2025-06-05"},
        )
        assert no_regime.status_code == 200
        assert no_regime.json()["status"] == "no_regime"
        assert no_regime.json()["snapshot_id"] is None
        cash_strategy = {
            "id": "cash_only_probe",
            "version": "1",
            "universe_filters": [],
            "routes": dict.fromkeys(
                ("BULL_LARGE", "BULL_SMALL", "OSC_LARGE", "OSC_SMALL", "BEAR_RISK_OFF"),
                "cash_only",
            ),
            "sub_strategies": {"cash_only": {"top_k": 0, "factors": []}},
        }
        import yaml

        created_cash = client.post(
            "/api/v1/strategies",
            headers=headers,
            json={
                "id": "cash_only_probe",
                "yaml_content": yaml.safe_dump(cash_strategy),
            },
        )
        assert created_cash.status_code == 201
        cash_only = client.post(
            "/api/v1/screening/run",
            headers=headers,
            json={
                "strategy_id": "cash_only_probe",
                "trade_date": "2025-06-05",
                "manual_override": "BEAR_RISK_OFF",
            },
        )
        assert cash_only.status_code == 200
        assert cash_only.json()["status"] == "cash_only"
        assert cash_only.json()["snapshot_id"] is not None

        listed = client.get("/api/v1/screening/snapshots?limit=10", headers=headers)
        assert listed.status_code == 200
        assert listed.json()["total"] == 2
        detail = client.get(f"/api/v1/screening/snapshots/{snapshot}", headers=headers)
        assert detail.status_code == 200
        candidate = detail.json()["candidates"][0]
        assert candidate["name"] == "合成样本甲"
        assert candidate["industry_l1"] == "金融"
        assert candidate["close"] == 50.0
        assert candidate["pct_chg"] == 0.0
        assert candidate["user_action"] == "WATCH"
        assert candidate["user_note"] == "keep note"

        monkeypatch.setattr(
            "quant_engine.api.routes.regime._latest",
            lambda _store: {
                "regime": {
                    "trade_date": date(2025, 6, 5),
                    "raw_regime": "OSC_LARGE",
                    "confirmed_regime": "OSC_LARGE",
                    "is_circuit_breaker": False,
                    "days_in_regime": 1,
                    "cooldown_remaining": 0,
                    "confidence_score": float("nan"),
                    "breadth_ma20": None,
                    "comp_idx_dev": None,
                    "comp_ma20_slope": None,
                    "style_spread_20d": None,
                    "mkt_amt_ratio": None,
                    "panic_drop_ratio": None,
                }
            },
        )
        cleaned = client.get("/api/v1/regime/latest", headers=headers)
        assert cleaned.status_code == 200
        assert cleaned.json()["regime"]["confidence_score"] is None


def test_coverage_poll_reuses_only_the_current_generation(
    workspace: Path, daily_bars: pl.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    from quant_engine.api.routes import data

    config = initialize_workspace()
    initialize_database(config.database_path)
    store = ParquetStore(config.data_dir)
    store.write("trade_calendar", daily_bars.select("trade_date").unique())
    compute = data._coverage_tables
    calls = 0

    def count(read: SnapshotReader, mode: str | None) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return compute(read, mode)

    monkeypatch.setattr(data, "_coverage_tables", count)
    before = data._coverage(store, config.database_path)
    assert data._coverage(store, config.database_path) == before and calls == 1
    store.write("daily_bars", daily_bars, year=2025)
    assert data._coverage(store, config.database_path) != before and calls == 2


def test_coverage_without_calendar_skips_dated_tables(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
) -> None:
    config = initialize_workspace()
    initialize_database(config.database_path)
    store = ParquetStore(config.data_dir)
    store.write("daily_bars", daily_bars, year=2025)
    store.write("stock_basic", stock_basic)

    scanned: set[str] = set()
    original_scan = SnapshotReader.scan

    def track_scan(
        self: SnapshotReader,
        name: str,
        *,
        start: date | None = None,
        end: date | None = None,
    ) -> pl.LazyFrame:
        scanned.add(name)
        return original_scan(self, name, start=start, end=end)

    monkeypatch.setattr(SnapshotReader, "scan", track_scan)
    token = "synthetic-test-token"
    app = create_app(8765, token, config)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        response = client.get(
            "/api/v1/data/coverage", headers={"X-Session-Token": token}
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["calendar"]["trading_sessions"] == 0
    assert payload["daily_bars"]["covered_sessions"] == 0
    assert payload["has_delisted"] is True
    assert payload["warnings"] == []
    assert scanned == {"trade_calendar", "stock_basic"}


def test_short_term_strategy_api_and_sentiment_envelope(workspace: Path) -> None:
    from datetime import timedelta

    from quant_engine.regime.classifier import refresh_market_regime

    config = initialize_workspace()
    initialize_database(config.database_path)
    store = ParquetStore(config.data_dir)
    days = [date(2025, 1, 2) + timedelta(days=i) for i in range(45)]
    codes = ["600001.SH", "600002.SH", "600003.SH"]
    stocks = pl.DataFrame(
        {
            "ts_code": codes,
            "name": ["样本甲", "样本乙", "样本丙"],
            "exchange": ["SH", "SH", "SH"],
            "board": ["MAIN", "MAIN", "MAIN"],
            "industry_l1": ["制造", "消费", "金融"],
            "list_date": [date(2015, 1, 1)] * 3,
            "delist_date": pl.Series([None] * 3, dtype=pl.Date),
            "is_delisted": [False] * 3,
        }
    )
    bar_rows: list[dict[str, object]] = []
    for idx, code in enumerate(codes):
        prev = 10.0 + idx
        for t, day in enumerate(days):
            close = round(prev * 1.01, 2)
            bar_rows.append(
                {
                    "ts_code": code,
                    "trade_date": day,
                    "open": prev,
                    "high": round(close * 1.01, 2),
                    "low": round(prev * 0.99, 2),
                    "close": close,
                    "pre_close": prev,
                    "adj_factor": 1.0,
                    "volume": 10_000_000.0,
                    "amount": 120_000_000.0 + t * 500_000.0,
                    "turnover_rate": 2.5,
                    "total_mv": 10_000_000_000.0,
                    "circ_mv": 8_000_000_000.0,
                    "up_limit": round(prev * 1.1, 2),
                    "down_limit": round(prev * 0.9, 2),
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
            val = 3000.0 * (1.005**t)
            index_rows.append(
                {
                    "index_code": index_code,
                    "trade_date": day,
                    "open": val,
                    "high": val * 1.005,
                    "low": val * 0.995,
                    "close": val,
                    "pct_chg": 0.5,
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
            {"trade_date": days}, schema=store.schema("trade_calendar")
        ),
    )
    refresh_market_regime(store)

    token = "st-api-test"
    headers = {"X-Session-Token": token}
    with TestClient(
        create_app(8765, token, config), base_url="http://127.0.0.1:8765"
    ) as client:
        regime_res = client.get("/api/v1/regime/latest", headers=headers)
        assert regime_res.status_code == 200
        body = regime_res.json()
        assert body["regime"] is not None
        assert "macro_regime" in body
        sentiment = body["short_term_sentiment"]
        assert sentiment is not None
        assert "short_term_state" in sentiment
        assert "limit_up_count" in sentiment
        assert "limit_down_count" in sentiment
        assert "suggested_max_positions" in sentiment
        assert "suggested_single_weight" in sentiment
        assert "suggested_total_exposure" in sentiment

        detail_res = client.get(
            "/api/v1/strategies/a_share_st_focus_v2", headers=headers
        )
        assert detail_res.status_code == 200
        detail = detail_res.json()
        parsed = detail["parsed_config"]
        assert parsed["macro_routes"]["MACRO_BULL"] == "bull_all_a"
        assert parsed["sub_strategies"]["bull_all_a"]["top_k"] == 3
        assert parsed["sub_strategies"]["bull_all_a"]["sell_rank_buffer"] == 40
        assert parsed["sub_strategies"]["defensive_main"]["top_k"] == 2
        assert parsed["sub_strategies"]["defensive_main"]["max_position_weight"] == 0.28
        factor_map = {
            item["id"]: item["display_name"] for item in detail["available_factors"]
        }
        assert factor_map["ret_3d"] == "3 日收益"
        assert factor_map["vol_ratio_3_20"] == "3/20 日量比"
        assert factor_map["limit_up_count_10d"] == "10 日涨停次数"
        assert factor_map["intraday_strength_5d"] == "5 日收盘承接强度"
        assert factor_map["turnover_std_10d"] == "10 日换手波动率"
        assert factor_map["amp_5d"] == "5 日平均振幅"
        assert factor_map["ov_minus_id_10d"] == "10 日隔夜减日内"
        assert factor_map["corr_pv_10d"] == "10 日价量相关性"
        assert factor_map["turnover_5d"] == "5 日换手率"
        assert factor_map["log_price"] == "对数股价"
        schema = detail["universe_filter_schema"]
        assert "is_one_word_limit_up" in schema["boolean_fields"]
        assert "med_amount_20d" in schema["numeric_fields"]
        assert "industry_amt_share_pct" in schema["numeric_fields"]
        assert "list_days" in schema["numeric_fields"]
        assert "pe_ttm" in schema["numeric_fields"]

        mf_res = client.get(
            "/api/v1/strategies/a_share_mf_focus_v3", headers=headers
        )
        assert mf_res.status_code == 200
        mf_parsed = mf_res.json()["parsed_config"]
        assert mf_parsed["macro_routes"]["MACRO_BULL"] == "bull_all_a"
        assert mf_parsed["sub_strategies"]["bull_all_a"]["top_k"] == 5

        auto_res = client.post(
            "/api/v1/screening/run",
            headers=headers,
            json={
                "strategy_id": "a_share_st_focus_v2",
                "trade_date": days[-1].isoformat(),
            },
        )
        assert auto_res.status_code == 200
        auto_body = auto_res.json()
        assert auto_body["status"] in ("ok", "cash_only")
        assert auto_body["routing_mode"] == "macro"
        assert auto_body["macro_regime"] in ("MACRO_BULL", "MACRO_DEFENSIVE")

        override_res = client.post(
            "/api/v1/screening/run",
            headers=headers,
            json={
                "strategy_id": "a_share_st_focus_v2",
                "trade_date": days[-1].isoformat(),
                "manual_override": "BULL_SMALL",
                "account_capital": 100_000.0,
            },
        )
        assert override_res.status_code == 200
        override_body = override_res.json()
        assert override_body["status"] == "ok"
        assert len(override_body["candidates"]) <= 3
        assert override_body["execution_summary"]["account_capital"] == 100_000.0

        snap_id = override_body["snapshot_id"]
        snap_detail = client.get(
            f"/api/v1/screening/snapshots/{snap_id}?account_capital=100000",
            headers=headers,
        )
        assert snap_detail.status_code == 200
        detail_body = snap_detail.json()
        assert detail_body["execution_summary"]["account_capital"] == 100_000.0
        assert detail_body["routing_mode"] == "macro"
        assert detail_body["macro_regime"] in ("MACRO_BULL", "MACRO_DEFENSIVE")
        for row in detail_body["candidates"]:
            assert row["suggested_action"] in {
                "BUY",
                "BACKUP",
                "HELD",
                "SKIP_INDUSTRY",
                "SKIP_FULL",
            }
