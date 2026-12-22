import json
from datetime import date, timedelta
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace

import polars as pl
import pytest
from fastapi.testclient import TestClient

from quant_engine.api.jobs import ProgressCallback
from quant_engine.api.routes.backtest import _diagnostics
from quant_engine.backtest.run import BacktestCancelled, run_backtest
from quant_engine.config import WorkspaceConfig, initialize_workspace
from quant_engine.data.store import ParquetStore
from quant_engine.db.repositories import WorkspaceRepository
from quant_engine.db.sqlite import initialize_database
from quant_engine.factors.registry import FactorRegistry
from quant_engine.local_api import create_app
from quant_engine.strategy.schema import load_strategy


def test_distinguishes_warmup_missing_and_intermittent_coverage() -> None:
    sample = {"sample_days": 30, "minimum": 0, "empty_universe_days": 0}
    cold = {**sample, "average": 0.8, "warmup_low_days": 6, "lookback_days": 60}
    warnings = _diagnostics({
        "pit_mode": None,
        "factor_coverage_summary": {
            "dist_high_60d": {**cold, "low_days": 6},
            "trend_r2_slope_60d": {**cold, "low_days": 7},
            "roe_ttm": {**sample, "average": 0},
            "roe_ann": {**sample, "average": 0},
            "profit_yoy": {"sample_days": 0, "minimum": None},
            "ret_5d": {**sample, "empty_universe_days": 30, "average": 0},
        },
    })
    assert [(w["code"], w["severity"]) for w in warnings] == [
        ("EMPTY_FACTOR_UNIVERSE", "warning"),
        ("FACTOR_UNAVAILABLE", "warning"),
        ("FACTOR_UNAVAILABLE", "warning"),
        ("LOW_FACTOR_COVERAGE", "warning"),
        ("FACTOR_WARMUP", "info"),
    ]
    assert "sync-financials" in warnings[1]["message"]
    assert "sync-financials" in warnings[2]["message"]
    assert "7/30" in warnings[3]["message"]


def _artifact(directory: Path, *, start: date, count: int = 6) -> None:
    directory.mkdir(parents=True)
    dates = [start + timedelta(days=index) for index in range(count)]
    values = [1.0, 1.1, 0.8, 0.95, 1.2, 1.05][:count]
    pl.DataFrame(
        {
            "trade_date": dates,
            "signal_date": [None, *[day - timedelta(days=1) for day in dates[1:]]],
            "confirmed_regime": [None, *["OSC_LARGE"] * (count - 1)],
            "nav": values,
            "equity": [value * 100_000 for value in values],
            "cash": [0.0] * count,
            "market_value": [value * 100_000 for value in values],
            "positions": [1] * count,
            "pending_sells": [0] * count,
        }
    ).write_parquet(directory / "daily_nav.parquet")
    pl.DataFrame(
        {
            "universe": ["theoretical", "tradable"],
            "scope": ["ALL", "REGIME"],
            "segment": ["ALL", "OSC_LARGE"],
            "horizon": [5, 20],
            "quantile": [1, 5],
            "mean_return": [0.1, 0.2],
        }
    ).write_parquet(directory / "quantile_stats.parquet")
    pl.DataFrame(
        {
            "trade_date": [dates[1]],
            "signal_date": [dates[0]],
            "ts_code": ["000001.SZ"],
            "side": ["BUY"],
            "reason": ["REBALANCE"],
            "rank_no": [1],
            "adj_shares": [10.0],
            "raw_open": [10.0],
            "fill_price": [10.01],
            "gross_value": [100.1],
            "commission": [0.1],
            "stamp_duty": [0.0],
            "cash_change": [-100.2],
        }
    ).write_parquet(directory / "trades.parquet")
    (directory / "audit_summary.json").write_text(
        json.dumps(
            {
                "strategy": "a_share_mf_focus_v3",
                "strategy_version": "1",
                "strategy_hash": "test-hash",
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "empty_signal_days": 1,
                "factor_coverage_summary": {
                    "roe_ttm": {"average": 0.05, "minimum": 0.0}
                },
            }
        ),
        encoding="utf-8",
    )


def _seed_store(
    config: WorkspaceConfig,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
    start: date,
) -> None:
    store = ParquetStore(config.data_dir)
    store.write("daily_bars", daily_bars, year=start.year)
    stocks = stock_basic.with_columns(pl.lit(None, dtype=pl.Date).alias("delist_date"))
    store.write("stock_basic", stocks)
    days = [start + timedelta(days=index) for index in range(6)]
    store.write(
        "index_daily",
        pl.DataFrame(
            {
                "index_code": ["000300.SH"] * len(days),
                "trade_date": days,
                "open": [100.0] * len(days),
                "high": [102.0] * len(days),
                "low": [99.0] * len(days),
                "close": [100.0, 101.0, 98.0, 99.0, 103.0, 102.0],
                "pct_chg": [0.0] * len(days),
                "amount": [1_000.0] * len(days),
            }
        ),
    )


def test_backtest_endpoints_and_async_completion(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = initialize_workspace()
    initialize_database(config.database_path)
    start = date(2025, 6, 3)
    _seed_store(config, daily_bars, stock_basic, start)
    repository = WorkspaceRepository(config.database_path)
    registry = FactorRegistry()
    strategy = load_strategy(
        Path(__file__).resolve().parents[4]
        / "strategies"
        / "builtin"
        / "a_share_mf_focus_v3.yaml",
        registry,
    )
    cancellation = Event()

    def cancel_after_snapshot(percent: float, stage: str, message: str) -> None:
        del percent, message
        if stage == "WARMUP":
            cancellation.set()

    with pytest.raises(BacktestCancelled):
        run_backtest(
            config,
            strategy,
            registry,
            start,
            start + timedelta(days=2),
            cancel_event=cancellation,
            progress_callback=cancel_after_snapshot,
        )
    assert [item.name for item in (config.root / "backtest_artifacts").iterdir()] == []

    run_id = "fixture-run"
    directory = config.root / "backtest_artifacts" / run_id
    _artifact(directory, start=start)
    audit = json.loads((directory / "audit_summary.json").read_text(encoding="utf-8"))
    repository.save_backtest(run_id, directory, audit)

    token = "backtest-api-token"
    app = create_app(8766, token, config)
    with TestClient(app, base_url="http://127.0.0.1:8766") as client:
        headers = {"X-Session-Token": token}
        strategies = client.get("/api/v1/strategies", headers=headers)
        assert strategies.status_code == 200
        assert any(
            item["id"] == "a_share_mf_focus_v3" for item in strategies.json()["items"]
        )
        unknown_strategy = client.post(
            "/api/v1/backtests",
            headers=headers,
            json={"strategy_id": "strategy_that_does_not_exist"},
        )
        assert unknown_strategy.status_code == 404
        assert unknown_strategy.json()["error"]["code"] == "RESOURCE_NOT_FOUND"
        listed = client.get("/api/v1/backtests?limit=10", headers=headers)
        assert listed.json()["total"] == 1

        detail = client.get(f"/api/v1/backtests/{run_id}", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["audit"]["entry_regime_attribution"] == {
            "OSC_LARGE": {"open": 1, "closed": 0, "realized_pnl": 0.0}
        }
        assert "entry_regime_attribution" not in json.loads(
            (directory / "audit_summary.json").read_text(encoding="utf-8")
        )
        assert detail.json()["kpis"]["max_drawdown"] == pytest.approx(0.8 / 1.1 - 1.0)
        assert {item["code"] for item in detail.json()["diagnostic_warnings"]} == {
            "LOW_FACTOR_COVERAGE",
            "EMPTY_SIGNAL_DAYS",
        }
        missing_id = "missing-artifact"
        repository.save_backtest(
            missing_id,
            config.root / "backtest_artifacts" / missing_id,
            {"strategy_hash": "hash", "strategy": "a_share_mf_focus_v3"},
        )
        missing = client.get(f"/api/v1/backtests/{missing_id}", headers=headers)
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "ARTIFACT_MISSING"

        nav_response = client.get(
            f"/api/v1/backtests/{run_id}/nav?downsample=3", headers=headers
        )
        assert nav_response.status_code == 200, nav_response.text
        nav = nav_response.json()
        assert nav["total"] == 6
        points = nav["items"]
        assert len(points) == 3
        assert [item["trade_date"] for item in points] == [
            start.isoformat(),
            (start + timedelta(days=2)).isoformat(),
            (start + timedelta(days=5)).isoformat(),
        ]
        assert points[0]["signal_regime"] is None
        assert points[0]["signal_date"] is None
        assert points[0]["benchmark_nav"] == 1.0
        assert points[1]["drawdown"] == pytest.approx(0.8 / 1.1 - 1.0)

        quantiles = client.get(
            f"/api/v1/backtests/{run_id}/quantiles?universe=tradable&horizon=20",
            headers=headers,
        ).json()
        assert quantiles.get("total") == 1, quantiles
        assert quantiles["items"][0]["segment"] == "OSC_LARGE"
        trades = client.get(
            f"/api/v1/backtests/{run_id}/trades?side=BUY", headers=headers
        ).json()
        assert trades["items"][0]["name"] == "合成样本甲"
        assert trades["items"][0]["signal_date"] == start.isoformat()

        produced: list[Path] = []
        block_cancel = Event()
        started = Event()

        def fake_run(
            _config: object,
            _strategy: object,
            _registry: object,
            begin: date,
            _end: date,
            *,
            cancel_event: Event | None = None,
            progress_callback: ProgressCallback | None = None,
            **_kwargs: object,
        ) -> SimpleNamespace:
            assert cancel_event is not None
            if progress_callback is not None:
                progress_callback(50, "TEST", "test backtest")
            run = "async-run" if not produced else "cancelled-run"
            path = config.root / "backtest_artifacts" / run
            _artifact(path, start=begin)
            produced.append(path)
            if len(produced) == 2:
                started.set()
                block_cancel.wait(3)
                # Return after the cancellation request to exercise cleanup race.
            return SimpleNamespace(run_id=run, artifact_dir=path)

        monkeypatch.setattr("quant_engine.api.routes.backtest.run_backtest", fake_run)
        submitted = client.post(
            "/api/v1/backtests",
            headers=headers,
            json={
                "strategy_id": "a_share_mf_focus_v3",
                "start": start.isoformat(),
                "end": (start + timedelta(days=5)).isoformat(),
                "groups": 5,
            },
        )
        assert submitted.status_code == 202
        job_id = submitted.json()["job"]["id"]
        deadline = monotonic() + 3
        while (
            client.get(f"/api/v1/jobs/{job_id}", headers=headers).json()["status"]
            != "SUCCEEDED"
        ):
            assert monotonic() < deadline
            sleep(0.01)
        job = client.get(f"/api/v1/jobs/{job_id}", headers=headers).json()
        assert job["result"]["run_id"] == "async-run"
        assert repository.backtest_run("async-run") is not None

        cancelled = client.post(
            "/api/v1/backtests",
            headers=headers,
            json={
                "strategy_id": "a_share_mf_focus_v3",
                "start": start.isoformat(),
                "end": (start + timedelta(days=5)).isoformat(),
            },
        )
        assert cancelled.status_code == 202
        cancel_id = cancelled.json()["job"]["id"]
        assert started.wait(2)
        cancel_response = client.post(
            f"/api/v1/jobs/{cancel_id}/cancel", headers=headers
        )
        assert cancel_response.status_code == 200
        block_cancel.set()
        deadline = monotonic() + 2
        while (
            client.get(f"/api/v1/jobs/{cancel_id}", headers=headers).json()["status"]
            != "CANCELLED"
        ):
            assert monotonic() < deadline
            sleep(0.01)
        assert repository.backtest_run("cancelled-run") is None
        assert not (config.root / "backtest_artifacts" / "cancelled-run").exists()


def test_backtest_list_preserves_run_version_after_strategy_edits(
    workspace: Path,
) -> None:
    config = initialize_workspace()
    initialize_database(config.database_path)
    repository = WorkspaceRepository(config.database_path)
    directory = config.root / "backtest_artifacts" / "v1"
    _artifact(directory, start=date(2025, 6, 3))
    audit = json.loads((directory / "audit_summary.json").read_text(encoding="utf-8"))
    audit["strategy"] = "custom"
    repository.save_backtest("v1", directory, audit)
    repository.save_backtest(
        "legacy", directory, {"strategy_hash": "unknown", "strategy": "custom"}
    )
    with TestClient(
        create_app(8766, "version-test", config),
        base_url="http://127.0.0.1:8766",
        headers={"X-Session-Token": "version-test"},
    ) as client:
        current = client.get("/api/v1/strategies/a_share_mf_focus_v3").json()
        content = current["yaml_content"].replace("a_share_mf_focus_v3", "custom")
        content = content.replace('version: "3"', 'version: "2"')
        create = client.post(
            "/api/v1/strategies", json={"id": "custom", "yaml_content": content}
        )
        assert create.status_code == 201, create.text
        saved = client.get("/api/v1/strategies/custom").json()
        assert saved["metadata"]["version"] == "2"
        items = client.get("/api/v1/backtests?strategy_id=custom").json()["items"]
        versions = {item["run_id"]: item["strategy_version"] for item in items}
        assert (
            versions["v1"]
            == client.get("/api/v1/backtests/v1").json()["strategy_version"]
            == "1"
        )
        assert versions["legacy"] is None
        # Visibility changes must not invalidate historical detail or files.
        before = {file.name: file.read_bytes() for file in directory.iterdir()}
        action = "/api/v1/backtests/v1/archive"
        for revision, archived in enumerate((True, False)):
            result = client.put(
                action, json={"archived": archived, "expected_revision": revision}
            )
            assert result.status_code == 200, result.text
            assert client.get("/api/v1/backtests/v1").json()["strategy_version"] == "1"
            assert before == {
                file.name: file.read_bytes() for file in directory.iterdir()
            }


def test_invalid_financial_dates_block_only_visible_reports_and_explain_failure(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
    financial_pit: pl.DataFrame,
) -> None:
    config = initialize_workspace()
    start = date(2025, 6, 3)
    active = pl.concat(
        [
            daily_bars.head(2),
            daily_bars.slice(1, 1).with_columns(trade_date=pl.lit(date(2025, 6, 5))),
        ]
    )
    _seed_store(config, active, stock_basic, start)
    store = ParquetStore(config.data_dir)
    plans = pl.from_dicts(
        [
            {"trade_date": day, "confirmed_regime": "OSC_LARGE"}
            for day in daily_bars["trade_date"]
        ],
        schema=store.schema("market_regime_daily"),
    )
    store.write("market_regime_daily", plans)
    valid = financial_pit.head(1)
    bad = valid.with_columns(
        report_period=pl.lit(date(2025, 12, 31)),
        ann_date=pl.lit(date(2025, 6, 4)),
        effective_date=pl.lit(date(2025, 6, 5)),
    )
    store.write("financial_pit", pl.concat([valid, bad]))
    with TestClient(
        create_app(8766, "pit-test", config),
        base_url="http://127.0.0.1:8766",
        headers={"X-Session-Token": "pit-test"},
    ) as client:
        strategy = {"strategy_id": "a_share_mf_focus_v3"}
        for end, expected in (("2025-06-04", "SUCCEEDED"), ("2025-06-05", "FAILED")):
            submitted = client.post(
                "/api/v1/backtests",
                json={**strategy, "start": start.isoformat(), "end": end},
            )
            assert submitted.status_code == 202, submitted.text
            path = "/api/v1/jobs/" + submitted.json()["job"]["id"]
            deadline = monotonic() + 5
            while (job := client.get(path).json())["status"] in ("QUEUED", "RUNNING"):
                assert monotonic() < deadline
                sleep(0.01)
            assert job["status"] == expected, job
        assert "disclosure" in job["error_message"]
        response = client.post(
            "/api/v1/screening/run",
            json={
                **strategy,
                "trade_date": "2025-06-05",
                "manual_override": "OSC_LARGE",
            },
        )
        assert response.status_code == 409, response.text
        error = response.json()["error"]
        assert error["details"]["reason"] == "SYNC_DISCLOSURE_CONFLICT"
        assert "disclosure" in error["message"]
        assert "000001.SZ" not in response.text


def test_requested_period_distinguishes_absent_bars_from_no_trades(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
) -> None:
    config = initialize_workspace()
    first = date(2025, 6, 3)
    # The 4th is a known open session but has no quotes at all. The 5th
    # has a suspension row. The 6th is a second gap at the end.
    _seed_store(config, daily_bars[[0, 2]], stock_basic, first)
    store = ParquetStore(config.data_dir)
    store.write(
        "trade_calendar",
        pl.DataFrame({"trade_date": [date(2025, 6, i) for i in range(3, 7)]}),
    )
    with TestClient(
        create_app(8766, "window-test", config),
        base_url="http://127.0.0.1:8766",
        headers={"X-Session-Token": "window-test"},
    ) as client:

        def run(start: int, end: int) -> dict[str, object]:
            response = client.post(
                "/api/v1/backtests",
                json={
                    "strategy_id": "a_share_mf_focus_v3",
                    "start": date(2025, 6, start).isoformat(),
                    "end": date(2025, 6, end).isoformat(),
                },
            )
            assert response.status_code == 202
            path = "/api/v1/jobs/" + response.json()["job"]["id"]
            deadline = monotonic() + 8
            while (job := client.get(path).json())["status"] in ("QUEUED", "RUNNING"):
                assert monotonic() < deadline
                sleep(0.01)
            return dict(job)

        for day in (4, 6):
            job = run(day, day)
            assert job["status"] == "FAILED"
            assert job["error_message"] == (
                "No daily bars in the requested backtest period. "
                "Sync data or adjust the dates."
            )
        assert client.get("/api/v1/backtests").json()["total"] == 0
        assert not list((config.root / "backtest_artifacts").iterdir())

        for start, end, missing in ((3, 6, 2), (5, 5, 0), (1, 3, 0)):
            job = run(start, end)
            assert job["status"] == "SUCCEEDED"
            assert isinstance(job["result"], dict)
            run_id = job["result"]["run_id"]
            detail = client.get(f"/api/v1/backtests/{run_id}").json()
            assert detail["audit"]["trade_count"] == 0
            coverage = detail["audit"]["daily_quote_coverage"]
            assert coverage["missing_sessions"] == missing
            gaps = [
                item for item in detail["diagnostic_warnings"]
                if item["code"] == "MARKET_SESSION_GAPS"
            ]
            if missing:
                assert gaps[0]["message"] == (
                    "No daily bars for 2 trading session(s). "
                    "First and last quoted dates: 2025-06-03 / 2025-06-05."
                )
            else:
                assert not gaps
