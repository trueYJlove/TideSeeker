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
        "createJournalTrade",
        "updateJournalTrade",
        "deleteJournalTrade",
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
        assert status_response.json()["schema_version"] == 8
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
            "regime": None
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
            json={"strategy_id": "a_share_mf_core_v1", "trade_date": "2025-06-05"},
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
