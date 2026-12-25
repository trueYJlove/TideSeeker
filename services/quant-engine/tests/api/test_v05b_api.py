import asyncio
import json
import subprocess
import sys
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from threading import Event, get_ident

import httpx
import polars as pl
import pytest
import yaml
from fastapi.testclient import TestClient

from quant_engine.api.strategy_service import LoadedStrategy, load_strategy
from quant_engine.config import initialize_workspace
from quant_engine.data.store import ParquetStore
from quant_engine.db.repositories import WorkspaceRepository
from quant_engine.db.sqlite import initialize_database, transaction
from quant_engine.local_api import create_app


def _strategy_yaml(strategy_id: str) -> str:
    root = Path(__file__).resolve().parents[4]
    source = root / "strategies" / "builtin" / "a_share_mf_focus_v3.yaml"
    document = yaml.safe_load(source.read_text(encoding="utf-8"))
    document["id"] = strategy_id
    return yaml.safe_dump(document, allow_unicode=True, sort_keys=False)


def test_same_snapshot_rerun_separates_notes_from_members_and_benchmark(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from quant_engine.api.routes import screening

    config = initialize_workspace()
    store = ParquetStore(config.data_dir)
    store.write("stock_basic", stock_basic)
    first, second = "000001.SZ", "000002.SZ"
    signal = date(2025, 6, 3)
    last = signal + timedelta(days=1)
    seed = daily_bars.row(0, named=True)
    rows = [
        dict(
            seed,
            ts_code=code,
            trade_date=signal + timedelta(days=i),
            close=(90 if code == second else 110) if i == 1 else 100,
        )
        for code in (first, second)
        for i in range(-6, 2)
    ]
    store.write(
        "daily_bars", pl.DataFrame(rows, schema=store.schema("daily_bars")), year=2025
    )
    strategy = yaml.safe_load(_strategy_yaml("top_one"))
    strategy.pop("macro_routes", None)
    strategy["routes"] = dict.fromkeys(strategy["routes"], "one")
    strategy["sub_strategies"] = {
        "one": {"top_k": 1, "factors": [{"id": "ret_5d", "weight": 1.0}]}
    }

    def content(code: str) -> str:
        return yaml.safe_dump(
            dict(
                strategy,
                universe_filters=[{"field": "ts_code", "op": "eq", "value": code}],
            )
        )

    token = "synthetic-session"
    with TestClient(
        create_app(8766, token, config),
        base_url="http://127.0.0.1:8766",
        headers={"X-Session-Token": token},
    ) as client:
        strategies = "/api/v1/strategies"
        assert (
            client.post(
                strategies, json={"id": "top_one", "yaml_content": content(first)}
            ).status_code
            == 201
        )
        run = {
            "strategy_id": "top_one",
            "trade_date": signal.isoformat(),
            "manual_override": "OSC_LARGE",
        }

        def screen() -> int:
            response = client.post("/api/v1/screening/run", json=run)
            assert response.status_code == 200, response.text
            return int(response.json()["snapshot_id"])

        snapshot = screen()
        detail = f"/api/v1/screening/snapshots/{snapshot}"
        assert (
            client.patch(
                f"{detail}/candidates/{first}", json={"user_note": "original note"}
            ).status_code
            == 200
        )
        assert (
            client.put(
                f"{strategies}/top_one", json={"yaml_content": content(second)}
            ).status_code
            == 200
        )
        assert screen() == snapshot
        assert [r["ts_code"] for r in client.get(detail).json()["candidates"]] == [
            second
        ]
        trade = client.post(
            "/api/v1/journal/trades",
            json={
                "ts_code": second,
                "snapshot_id": snapshot,
                "entry_date": signal.isoformat(),
                "exit_date": last.isoformat(),
                "entry_price": 100,
                "exit_price": 90,
                "entry_shares": 100,
                "exit_shares": 100,
            },
        )
        assert trade.status_code == 201, trade.text
        assert trade.json()["trade"]["benchmark_topk_return_pct"] == pytest.approx(
            -0.10
        )
        assert (
            client.put(
                f"{strategies}/top_one", json={"yaml_content": content(first)}
            ).status_code
            == 200
        )
        assert screen() == snapshot
        assert (
            client.get(detail).json()["candidates"][0]["user_note"] == "original note"
        )

        path = f"/api/v1/stocks/{first}/attribution?snapshot_id={snapshot}"
        original = client.get(path).json()["snapshot_attribution"]
        assert original["weight_source"] == "SNAPSHOT"
        assert original["strategy_hash"]
        in_flight = load_strategy(
            "top_one", config.root, WorkspaceRepository(config.database_path)
        )
        changed = yaml.safe_load(content(first))
        changed["version"] = "2"
        changed["sub_strategies"]["one"]["factors"] = [
            {"id": "ret_5d", "weight": 0.5},
            {"id": "bias_20d", "weight": 0.5},
        ]
        assert (
            client.put(
                f"{strategies}/top_one", json={"yaml_content": yaml.safe_dump(changed)}
            ).status_code
            == 200
        )
        assert client.get(path).json()["snapshot_attribution"] == original
        with monkeypatch.context() as patcher:
            patcher.setattr(screening, "load_strategy", lambda *args: in_flight)
            assert screen() == snapshot
        current = client.get(f"{strategies}/top_one").json()
        assert current["metadata"]["version"] == "2"
        assert client.get(path).json()["snapshot_attribution"] == original

        trade_id = trade.json()["trade"]["id"]
        manual = client.patch(
            f"/api/v1/journal/trades/{trade_id}",
            json={
                "benchmark_topk_return_pct": trade.json()["trade"][
                    "benchmark_topk_return_pct"
                ],
            },
        ).json()["trade"]
        assert manual["benchmark_source"] == "MANUAL"
        changed_exit = client.patch(
            f"/api/v1/journal/trades/{trade_id}",
            json={
                "exit_date": signal.isoformat(),
                "exit_price": 100,
            },
        ).json()["trade"]
        assert (
            changed_exit["benchmark_topk_return_pct"]
            == manual["benchmark_topk_return_pct"]
        )
        assert changed_exit["benchmark_source"] == "MANUAL"


def test_journal_retains_original_return_basis_after_market_sync(
    workspace: Path, daily_bars: pl.DataFrame
) -> None:
    config = initialize_workspace()
    store = ParquetStore(config.data_dir)
    store.write("daily_bars", daily_bars.head(1), year=2025)
    token = "synthetic-return-basis"
    with TestClient(
        create_app(8766, token, config),
        base_url="http://127.0.0.1:8766",
        headers={"X-Session-Token": token},
    ) as client:
        path = "/api/v1/journal/trades"
        new_trade = client.post(path, json={
            "ts_code": "000001.SZ",
            "entry_date": "2025-06-03",
            "exit_date": "2025-06-04",
            "entry_price": 100,
            "exit_price": 50,
            "entry_shares": 100,
            "exit_shares": 100,
        })
        assert new_trade.status_code == 201
        original = new_trade.json()["trade"]
        assert original["realized_return_pct"] == -0.5
        assert original["realized_return_source"] == "RAW"
        store.write("daily_bars", daily_bars.head(2), year=2025)
        trade_path = f"{path}/{original['id']}"
        note = client.patch(trade_path, json={"note": "after sync"}).json()["trade"]
        listed = client.get(path).json()["items"][0]
        for row in (note, listed):
            assert row["realized_return_pct"] == -0.5
            assert row["is_adj_corrected"] is False
            assert row["realized_return_source"] == "RAW"
        edited = client.patch(trade_path, json={"exit_price": 55}).json()["trade"]
        assert edited["realized_return_pct"] == pytest.approx(0.1)
        assert edited["is_adj_corrected"] is True
        assert edited["realized_return_source"] == "ADJUSTED"


def test_historical_attribution_without_bar_has_no_future_status(
    workspace: Path, daily_bars: pl.DataFrame
) -> None:
    config = initialize_workspace()
    today = date(2025, 6, 5)
    store = ParquetStore(config.data_dir)
    store.write(
        "daily_bars",
        daily_bars.tail(1).with_columns(is_st=pl.lit(True)),
        year=2025,
    )
    token = "synthetic-history"
    with TestClient(
        create_app(8766, token, config),
        base_url="http://127.0.0.1:8766",
        headers={"X-Session-Token": token},
    ) as client:
        path = "/api/v1/stocks/000001.SZ/attribution"
        missing = client.get(
            path, params={"strategy_id": "seed", "trade_date": "2025-06-04"}
        )
        assert missing.status_code == 200
        data = missing.json()
        assert data["risk_tags"] == []
        assert data["latest_bar"]["trade_date"] == today.isoformat()
        assert data["latest_bar"]["is_st"] is True
        assert data["latest_bar"]["is_suspended"] is True

        exact = client.get(path, params={"trade_date": today.isoformat()}).json()
        assert {tag["code"] for tag in exact["risk_tags"]} == {"ST", "SUSPENDED"}
        assert {tag["event_date"] for tag in exact["risk_tags"]} == {today.isoformat()}


def test_strategy_validation_distinguishes_shape_and_business_rules(
    workspace: Path,
) -> None:
    config = initialize_workspace()
    token = "synthetic-strategy"
    with TestClient(
        create_app(8766, token, config),
        base_url="http://127.0.0.1:8766",
        headers={"X-Session-Token": token},
    ) as client:
        path = "/api/v1/strategies/validate"
        strategy = yaml.safe_load(_strategy_yaml("shape_test"))
        assert client.post(path, json={"parsed_config": strategy}).json()["valid"]
        branch, branch_config = next(
            (key, value)
            for key, value in strategy["sub_strategies"].items()
            if value["factors"]
        )
        branch_config["factors"][0]["weight"] += 0.01
        structured = client.post(path, json={"parsed_config": strategy})
        yaml_result = client.post(path, json={"yaml_content": yaml.safe_dump(strategy)})
        assert structured.status_code == yaml_result.status_code == 200
        assert structured.json() == yaml_result.json()
        assert structured.json()["valid"] is False
        assert structured.json()["errors"][0]["loc"][:2] == ["sub_strategies", branch]
        branch_config["top_k"] = "10"
        assert client.post(path, json={"parsed_config": strategy}).status_code == 422
        del branch_config["top_k"]
        assert client.post(path, json={"parsed_config": strategy}).status_code == 422


def test_strategy_create_check_allows_concurrent_health(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = initialize_workspace()
    initialize_database(config.database_path)
    token = "synthetic-create"
    app = create_app(8766, token, config)
    entered, release = Event(), Event()
    original = WorkspaceRepository.strategy
    strategy_id = "slow_check"
    content = _strategy_yaml(strategy_id)

    async def probe() -> None:
        loop_thread = get_ident()

        def slow_check(
            repository: WorkspaceRepository, key: str
        ) -> dict[str, object] | None:
            if key == strategy_id:
                assert get_ident() != loop_thread
                entered.set()
                assert release.wait(5)
            return original(repository, key)

        monkeypatch.setattr(WorkspaceRepository, "strategy", slow_check)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8766",
            headers={"X-Session-Token": token},
        ) as client:
            path = "/api/v1/strategies"
            payload = {"id": strategy_id, "yaml_content": content}
            first = asyncio.create_task(client.post(path, json=payload))
            second = asyncio.create_task(client.post(path, json=payload))
            try:
                assert await asyncio.to_thread(entered.wait, 3)
                health = await client.get("/api/v1/system/health")
                assert health.status_code == 200
                assert not first.done() and not second.done()
            finally:
                release.set()
                responses = await asyncio.gather(first, second)
            assert sorted(response.status_code for response in responses) == [201, 409]
            builtin_id = "a_share_mf_focus_v3"
            builtin = await client.post(
                path,
                json={"id": builtin_id, "yaml_content": _strategy_yaml(builtin_id)},
            )
            assert builtin.status_code == 409

    asyncio.run(probe())


def test_v05b_local_api_contract_and_research_endpoints(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = initialize_workspace()
    initialize_database(config.database_path)
    store = ParquetStore(config.data_dir)
    store.write("daily_bars", daily_bars, year=2025)
    store.write("stock_basic", stock_basic)
    store.write(
        "risk_events",
        pl.DataFrame(
            {
                "ts_code": ["000001.SZ", "000001.SZ"],
                "event_type": ["NOTICE", "FUTURE_NOTICE"],
                "severity": ["warning", "high"],
                "summary": ["Known before snapshot", "Announced after snapshot"],
                "ann_date": [date(2025, 6, 3), date(2025, 6, 4)],
                "event_date": [date(2025, 6, 3), date(2025, 6, 4)],
                "impact_ratio": [0.1, 0.2],
            },
            schema=store.schema("risk_events"),
        ),
    )
    seed_yaml = _strategy_yaml("seed")
    with transaction(config.database_path, immediate=True) as db:
        db.execute(
            """INSERT INTO strategies
            (id, version, yaml_content, content_hash, is_builtin, is_active)
            VALUES ('seed', '1.0', ?, 'seed-hash', 0, 1)""",
            (seed_yaml,),
        )
        db.execute(
            """INSERT INTO data_sync_runs
            (id, provider, sync_scope, status, has_delisted, pit_mode, st_mode,
             mv_mode, created_at)
            VALUES ('run-1', 'baostock', 'daily_bars', 'SUCCEEDED', 0,
                    'EXACT_ANN_DATE', 'EXACT', 'NATIVE', '2025-06-05T10:00:00Z')"""
        )
        db.executemany(
            """INSERT INTO sync_checkpoints
            (run_id, sync_scope, partition_key, status, rows_fetched, retry_count)
            VALUES ('run-1', 'daily_bars', ?, ?, 3, 0)""",
            [("2025", "DONE"), ("reference", "PENDING")],
        )
        snapshot = db.execute(
            """INSERT INTO daily_screening_snapshots
            (trade_date, strategy_id, auto_regime, effective_regime,
             is_manual_override, active_sub_strategy, universe_size)
            VALUES ('2025-06-03', 'seed', 'OSC_LARGE', 'OSC_LARGE', 0, 'value', 1)
            RETURNING id"""
        ).fetchone()[0]
        db.execute(
            """INSERT INTO screening_candidates
            (snapshot_id, ts_code, rank_no, total_score, factor_breakdown_json,
             risk_tags_json)
            VALUES (?, '000001.SZ', 1, 80.0, ?, '[]')""",
            (
                snapshot,
                json.dumps(
                    {
                        "rps_20d": {
                            "raw": 0.2,
                            "percentile": 80.0,
                            "contribution": 20.0,
                        }
                    }
                ),
            ),
        )

    token = "local-v05b-test-token"
    app = create_app(8766, token, config)
    assert app.version == "0.3.0"
    with TestClient(
        app, base_url="http://127.0.0.1:8766", raise_server_exceptions=False
    ) as client:
        headers = {"X-Session-Token": token}

        sync_runs = client.get("/api/v1/data/sync-runs", headers=headers)
        assert sync_runs.status_code == 200
        assert sync_runs.json()["items"][0]["checkpoints"] == {
            "total": 2,
            "done": 1,
            "failed": 0,
            "pending": 1,
        }
        sync_detail = client.get("/api/v1/data/sync-runs/run-1", headers=headers)
        assert [item["status"] for item in sync_detail.json()["checkpoints"]] == [
            "DONE",
            "PENDING",
        ]

        page = client.get(
            "/api/v1/data/sync-runs/run-1?limit=1&offset=1", headers=headers
        ).json()
        assert (page["total"], page["offset"], page["limit"]) == (2, 1, 1)
        assert page["checkpoints"] == sync_detail.json()["checkpoints"][1:]
        with transaction(config.database_path) as db:
            db.execute(
                "UPDATE sync_checkpoints SET error_message=? WHERE run_id='run-1'",
                ("synthetic token at /example/private/input",),
            )
        legacy = client.get("/api/v1/data/sync-runs/run-1", headers=headers).json()
        assert all(
            item["error_message"] == "SYNC_FAILED" for item in legacy["checkpoints"]
        )

        partial_close = client.post(
            "/api/v1/journal/trades",
            headers=headers,
            json={
                "ts_code": "000001.SZ",
                "entry_date": "2025-06-03",
                "entry_price": 100,
                "entry_shares": 100,
                "exit_date": "2025-06-04",
                "exit_price": 55,
                "exit_shares": 50,
                "snapshot_id": snapshot,
            },
        )
        assert partial_close.status_code == 422

        created = client.post(
            "/api/v1/journal/trades",
            headers=headers,
            json={
                "ts_code": "000001.SZ",
                "entry_date": "2025-06-03",
                "entry_price": 100,
                "entry_shares": 100,
                "exit_date": "2025-06-04",
                "exit_price": 55,
                "exit_shares": 100,
                "snapshot_id": snapshot,
                "note": "split adjusted",
            },
        )
        assert created.status_code == 201
        trade = created.json()["trade"]
        trade_id = trade["id"]
        assert trade["realized_return_pct"] == pytest.approx(0.1)
        assert trade["is_adj_corrected"] is True
        assert trade["benchmark_topk_return_pct"] == 0.0
        assert trade["model_rank_at_entry"] == 1
        assert trade["regime_at_entry"] == "OSC_LARGE"

        patched = client.patch(
            f"/api/v1/journal/trades/{trade_id}",
            headers=headers,
            json={"note": None},
        )
        assert patched.status_code == 200
        assert patched.json()["trade"]["note"] is None
        listed = client.get(
            "/api/v1/journal/trades?status=CLOSED&limit=20", headers=headers
        )
        assert listed.status_code == 200
        assert listed.json()["summary"]["closed_trades"] == 1
        assert listed.json()["summary"]["avg_excess_return_pct"] == pytest.approx(0.1)

        deleted = client.delete(f"/api/v1/journal/trades/{trade_id}", headers=headers)
        assert deleted.status_code == 200
        assert deleted.json() == {"deleted": True, "id": trade_id}
        assert (
            client.delete(
                f"/api/v1/journal/trades/{trade_id}", headers=headers
            ).status_code
            == 404
        )

        candidate = client.patch(
            f"/api/v1/screening/snapshots/{snapshot}/candidates/000001.SZ",
            headers=headers,
            json={"user_action": "WATCH", "user_note": "review later"},
        )
        assert candidate.status_code == 200
        assert candidate.json()["user_action"] == "WATCH"

        qfq = client.get("/api/v1/stocks/000001.SZ/bars?adjust=qfq", headers=headers)
        hfq = client.get("/api/v1/stocks/000001.SZ/bars?adjust=hfq", headers=headers)
        raw = client.get("/api/v1/stocks/000001.SZ/bars?adjust=none", headers=headers)
        assert qfq.status_code == hfq.status_code == raw.status_code == 200
        assert qfq.json()["items"][0]["open"] == 50.0
        assert hfq.json()["items"][0]["open"] == 100.0
        assert raw.json()["items"][0]["open"] == 100.0
        assert qfq.json()["items"][-1]["pct_chg"] == 0.0

        attribution = client.get(
            f"/api/v1/stocks/000001.SZ/attribution?snapshot_id={snapshot}",
            headers=headers,
        )
        assert attribution.status_code == 200
        body = attribution.json()
        assert body["snapshot_attribution"]["strategy_id"] == "seed"
        assert body["snapshot_attribution"]["factors"][0]["excess_contribution"] == 7.5
        assert [tag["code"] for tag in body["risk_tags"]] == ["NOTICE"]
        cross_strategy = client.get(
            "/api/v1/stocks/000001.SZ/attribution?strategy_id=other_strategy&trade_date=2025-06-03",
            headers=headers,
        )
        assert cross_strategy.json()["snapshot_attribution"] is None

        builtin_id = "a_share_mf_focus_v3"
        builtin_yaml = _strategy_yaml(builtin_id)
        valid = client.post(
            "/api/v1/strategies/validate",
            headers=headers,
            json={"yaml_content": builtin_yaml},
        )
        assert valid.status_code == 200
        assert valid.json()["valid"] is True
        parsed_valid = client.post(
            "/api/v1/strategies/validate",
            headers=headers,
            json={"parsed_config": valid.json()["parsed_config"]},
        )
        assert parsed_valid.json()["valid"] is True
        invalid = client.post(
            "/api/v1/strategies/validate",
            headers=headers,
            json={"yaml_content": "broken: ["},
        )
        assert invalid.status_code == 200
        assert invalid.json()["valid"] is False
        assert str(workspace) not in invalid.text

        builtin = client.get(f"/api/v1/strategies/{builtin_id}", headers=headers)
        assert builtin.status_code == 200
        assert "BEAR_RISK_OFF" in builtin.json()["parsed_config"]["routes"]
        immutable = client.put(
            f"/api/v1/strategies/{builtin_id}",
            headers=headers,
            json={"is_active": False},
        )
        assert immutable.status_code == 403
        assert immutable.json()["error"]["code"] == "FORBIDDEN"
        assert (
            immutable.json()["error"]["details"]["reason"]
            == "BUILTIN_STRATEGY_IMMUTABLE"
        )

        custom_id = "my_custom_v1"
        created_strategy = client.post(
            "/api/v1/strategies",
            headers=headers,
            json={"id": custom_id, "yaml_content": _strategy_yaml(custom_id)},
        )
        assert created_strategy.status_code == 201
        invalid_update = client.put(
            f"/api/v1/strategies/{custom_id}",
            headers=headers,
            json={"yaml_content": "broken: ["},
        )
        assert invalid_update.status_code == 400
        assert invalid_update.json()["error"]["code"] == "INVALID_ARGUMENT"
        duplicate = client.post(
            "/api/v1/strategies",
            headers=headers,
            json={"id": custom_id, "yaml_content": _strategy_yaml(custom_id)},
        )
        assert duplicate.status_code == 409
        assert (
            duplicate.json()["error"]["details"]["reason"] == "STRATEGY_ALREADY_EXISTS"
        )
        detail = client.get(f"/api/v1/strategies/{custom_id}", headers=headers)
        assert detail.status_code == 200
        old_yaml = detail.json()["yaml_content"]
        changed_config = yaml.safe_load(old_yaml)
        changed_config["version"] = "1.1"
        changed_yaml = yaml.safe_dump(
            changed_config, allow_unicode=True, sort_keys=False
        )

        updated = client.put(
            f"/api/v1/strategies/{custom_id}",
            headers=headers,
            json={"yaml_content": changed_yaml},
        )
        assert updated.status_code == 200
        assert updated.json()["metadata"]["version"] == "1.1"
        assert not (workspace / "strategies" / f"{custom_id}.yaml").exists()
        with transaction(config.database_path) as db:
            stored_yaml, digest = db.execute(
                "SELECT yaml_content, content_hash FROM strategies WHERE id=?",
                (custom_id,),
            ).fetchone()
        assert stored_yaml != old_yaml
        assert yaml.safe_load(stored_yaml)["version"] == "1.1"
        assert digest == sha256(stored_yaml.encode("utf-8")).hexdigest()
        deactivated = client.put(
            f"/api/v1/strategies/{custom_id}",
            headers=headers,
            json={"is_active": False},
        )
        assert deactivated.status_code == 200
        screened = client.post(
            "/api/v1/screening/run",
            headers=headers,
            json={"strategy_id": custom_id, "trade_date": "2025-06-05"},
        )
        assert screened.status_code == 409
        assert screened.json()["error"]["details"]["reason"] == "STRATEGY_INACTIVE"
        backtest = client.post(
            "/api/v1/backtests",
            headers=headers,
            json={"strategy_id": custom_id, "start": "2025-06-03", "end": "2025-06-05"},
        )
        assert backtest.status_code == 409
        assert backtest.json()["error"]["details"]["reason"] == "STRATEGY_INACTIVE"


@pytest.mark.parametrize("method", ["POST", "PUT"])
@pytest.mark.parametrize("crash_at", ["before_commit", "after_commit"])
def test_strategy_save_recovers_as_one_version(
    workspace: Path, method: str, crash_at: str
) -> None:
    config = initialize_workspace()
    initialize_database(config.database_path)
    strategy_id = "crash_candidate"
    old_yaml = _strategy_yaml(strategy_id)
    new_record = yaml.safe_load(old_yaml)
    new_record["version"] = "2.0"
    new_yaml = yaml.safe_dump(new_record, sort_keys=False)
    headers = {"X-Session-Token": "synthetic-crash"}
    base_url = "http://127.0.0.1:8766"
    collection = "/api/v1/strategies"
    detail = f"{collection}/{strategy_id}"
    legacy = workspace / "strategies" / f"{strategy_id}.yaml"
    if method == "PUT":
        with TestClient(
            create_app(8766, headers["X-Session-Token"], config), base_url=base_url
        ) as client:
            created = client.post(
                collection,
                headers=headers,
                json={"id": strategy_id, "yaml_content": old_yaml},
            )
            assert created.status_code == 201
        # Simulate a pre-upgrade mirror carrying handwritten notes.
        legacy.parent.mkdir(exist_ok=True)
        legacy.write_bytes(("# keep this comment\n" + old_yaml).encode("utf-8"))
    previous_bytes = legacy.read_bytes() if legacy.exists() else None

    crash = """
import json
import os
import sys
from contextlib import contextmanager
from fastapi.testclient import TestClient
from quant_engine.api.routes import strategies
from quant_engine.config import initialize_workspace
from quant_engine.local_api import create_app

when, method, url, payload = sys.argv[1:]
original = strategies.transaction

@contextmanager
def crash_transaction(*args, **kwargs):
    with original(*args, **kwargs) as db:
        yield db
        if when == "before_commit":
            os._exit(97)
    os._exit(97)

strategies.transaction = crash_transaction
with TestClient(
    create_app(8766, "synthetic-crash", initialize_workspace()),
    base_url="http://127.0.0.1:8766",
    headers={"X-Session-Token": "synthetic-crash"},
) as client:
    result = client.request(method, url, json=json.loads(payload))
    raise RuntimeError(f"Expected to reach the commit boundary: {result.status_code}")
"""
    body = {"yaml_content": new_yaml, "is_active": False}
    if method == "POST":
        body["id"] = strategy_id
    run = subprocess.run(
        [
            sys.executable,
            "-c",
            crash,
            crash_at,
            method,
            collection if method == "POST" else detail,
            json.dumps(body),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert run.returncode == 97, run.stderr

    with TestClient(
        create_app(8766, headers["X-Session-Token"], config), base_url=base_url
    ) as restarted:
        response = restarted.get(detail, headers=headers)
        items = restarted.get(collection, headers=headers).json()["items"]
        listed = [entry for entry in items if entry["id"] == strategy_id]
        if method == "POST" and crash_at == "before_commit":
            assert response.status_code == 404
            assert not listed
        else:
            assert response.status_code == 200
            data = response.json()
            old = crash_at == "before_commit"
            version = yaml.safe_load(old_yaml)["version"] if old else "2.0"
            assert listed == [data["metadata"]]
            assert data["metadata"]["version"] == version
            assert data["metadata"]["is_active"] is old
            assert yaml.safe_load(data["yaml_content"])["version"] == version
            assert data["metadata"]["content_hash"] == sha256(
                data["yaml_content"].encode("utf-8")
            ).hexdigest()
    assert (legacy.read_bytes() if legacy.exists() else None) == previous_bytes


def test_file_only_strategy_keeps_original_yaml_when_adopted(workspace: Path) -> None:
    config = initialize_workspace()
    initialize_database(config.database_path)
    repository = WorkspaceRepository(config.database_path)
    strategy_id = "handwritten"
    content = "# handwritten comment\n" + _strategy_yaml(strategy_id)
    original = workspace / "strategies" / f"{strategy_id}.yml"
    original.parent.mkdir(exist_ok=True)
    original.write_bytes(content.encode("utf-8"))
    endpoint = f"/api/v1/strategies/{strategy_id}"
    with TestClient(
        create_app(8766, "synthetic-file", config),
        base_url="http://127.0.0.1:8766",
        headers={"X-Session-Token": "synthetic-file"},
    ) as client:
        assert repository.strategy(strategy_id) is None
        detail = client.get(endpoint)
        assert detail.status_code == 200
        assert detail.json()["yaml_content"] == content
        duplicate = client.post(
            "/api/v1/strategies", json={"id": strategy_id, "yaml_content": content}
        )
        assert duplicate.status_code == 409
        assert client.put(endpoint, json={"is_active": False}).status_code == 200
        detail = client.get(endpoint).json()
        assert detail["metadata"]["is_active"] is False
        assert detail["yaml_content"] == content
    stored = repository.strategy(strategy_id)
    assert stored is not None and stored["yaml_content"] == content
    assert original.read_bytes() == content.encode("utf-8")
    assert not original.with_suffix(".yaml").exists()


def test_activation_does_not_overwrite_a_newer_yaml(
    workspace: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from quant_engine.api.routes import strategies

    config = initialize_workspace()
    initialize_database(config.database_path)
    strategy_id = "activate_race"
    content = _strategy_yaml(strategy_id)
    new_doc = yaml.safe_load(content)
    new_doc["version"] = "2.0"
    newer = yaml.safe_dump(new_doc, sort_keys=False)
    endpoint = f"/api/v1/strategies/{strategy_id}"
    with TestClient(
        create_app(8766, "synthetic-toggle", config),
        base_url="http://127.0.0.1:8766",
        headers={"X-Session-Token": "synthetic-toggle"},
    ) as client:
        assert client.post(
            "/api/v1/strategies",
            json={"id": strategy_id, "yaml_content": content},
        ).status_code == 201

        # Force a complete canonical write between the API's read and its save.
        def interleave(
            key: str,
            root: Path,
            repository: WorkspaceRepository,
            *,
            reject_inactive: bool,
        ) -> LoadedStrategy:
            previous = load_strategy(
                key, root, repository, reject_inactive=reject_inactive
            )
            parsed, normal, digest = strategies._normalise(newer, None)
            with transaction(config.database_path, immediate=True) as db:
                db.execute(
                    """UPDATE strategies SET version=?, yaml_content=?, content_hash=?
                    WHERE id=?""",
                    (parsed.version, normal, digest, key),
                )
            return previous

        with monkeypatch.context() as patcher:
            patcher.setattr(strategies, "load_strategy", interleave)
            toggled = client.put(endpoint, json={"is_active": False})
        assert toggled.status_code == 200
        actual = client.get(endpoint).json()
        assert actual["metadata"] == toggled.json()["metadata"]
        assert actual["metadata"]["is_active"] is False
        assert yaml.safe_load(actual["yaml_content"])["version"] == "2.0"


def test_cash_only_is_decided_by_the_selected_branch_not_the_regime(
    workspace: Path, daily_bars: pl.DataFrame
) -> None:
    config = initialize_workspace()
    store = ParquetStore(config.data_dir)
    signal = date(2025, 6, 3)
    bars = pl.concat(
        [
            daily_bars.head(1).with_columns(
                trade_date=pl.lit(signal - timedelta(days=i))
            )
            for i in range(6)
        ]
    )
    store.write("daily_bars", bars, year=2025)
    strategy = yaml.safe_load(_strategy_yaml("custom_routes"))
    strategy.pop("macro_routes", None)
    strategy["universe_filters"] = [
        {"field": "is_suspended", "op": "eq", "value": False}
    ]
    strategy["routes"] = dict.fromkeys(strategy["routes"], "cash")
    strategy["routes"]["BEAR_RISK_OFF"] = "score"
    strategy["sub_strategies"] = {
        "cash": {"top_k": 0},
        "score": {"top_k": 1, "factors": [{"id": "ret_5d", "weight": 1.0}]},
    }
    with TestClient(
        create_app(8766, "routes-test", config),
        base_url="http://127.0.0.1:8766",
        headers={"X-Session-Token": "routes-test"},
    ) as client:
        create = client.post(
            "/api/v1/strategies",
            json={"id": "custom_routes", "yaml_content": yaml.safe_dump(strategy)},
        )
        assert create.status_code == 201, create.text
        for regime, expected, count in (
            ("BEAR_RISK_OFF", "ok", 1),
            ("OSC_SMALL", "cash_only", 0),
        ):
            response = client.post(
                "/api/v1/screening/run",
                json={"strategy_id": "custom_routes", "manual_override": regime},
            )
            assert response.status_code == 200, response.text
            assert len(response.json()["candidates"]) == count
            assert response.json()["status"] == expected


def test_journal_partial_close_splits_open_trade_atomically(
    workspace: Path, daily_bars: pl.DataFrame
) -> None:
    config = initialize_workspace()
    store = ParquetStore(config.data_dir)
    store.write("daily_bars", daily_bars, year=2025)
    token = "synthetic-partial-close"
    with TestClient(
        create_app(8766, token, config),
        base_url="http://127.0.0.1:8766",
        headers={"X-Session-Token": token},
    ) as client:
        created = client.post(
            "/api/v1/journal/trades",
            json={
                "ts_code": "000001.SZ",
                "entry_date": "2025-06-03",
                "entry_price": 10.0,
                "entry_shares": 1000,
                "note": "initial buy",
            },
        )
        assert created.status_code == 201, created.text
        trade_id = created.json()["trade"]["id"]

        bad_date = client.post(
            f"/api/v1/journal/trades/{trade_id}/partial-close",
            json={"exit_date": "2025-06-02", "exit_price": 11.0, "exit_shares": 400},
        )
        assert bad_date.status_code == 400

        too_many = client.post(
            f"/api/v1/journal/trades/{trade_id}/partial-close",
            json={"exit_date": "2025-06-04", "exit_price": 11.0, "exit_shares": 1200},
        )
        assert too_many.status_code == 400

        # Split 1000 -> 400 closed + 600 open.
        split = client.post(
            f"/api/v1/journal/trades/{trade_id}/partial-close",
            json={
                "exit_date": "2025-06-04",
                "exit_price": 11.0,
                "exit_shares": 400,
                "note": "trim 40%",
            },
        )
        assert split.status_code == 200, split.text
        body = split.json()
        closed = body["closed_trade"]
        remaining = body["remaining_trade"]
        assert remaining is not None
        assert remaining["id"] == trade_id
        assert remaining["entry_shares"] == 600
        assert remaining["exit_date"] is None
        assert closed["id"] != trade_id
        assert closed["entry_shares"] == 400
        assert closed["exit_shares"] == 400
        assert closed["exit_date"] == "2025-06-04"
        assert closed["note"] == "trim 40%"
        assert closed["realized_return_pct"] is not None

        # Close remaining 600 in full.
        full = client.post(
            f"/api/v1/journal/trades/{trade_id}/partial-close",
            json={"exit_date": "2025-06-05", "exit_price": 12.0, "exit_shares": 600},
        )
        assert full.status_code == 200, full.text
        assert full.json()["remaining_trade"] is None
        assert full.json()["closed_trade"]["id"] == trade_id
        assert full.json()["closed_trade"]["exit_shares"] == 600

        # Re-closing an already-closed trade yields 409 CONFLICT.
        already_closed = client.post(
            f"/api/v1/journal/trades/{trade_id}/partial-close",
            json={"exit_date": "2025-06-05", "exit_price": 12.0, "exit_shares": 100},
        )
        assert already_closed.status_code == 409


def test_journal_batch_create_and_performance_endpoint(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame
) -> None:
    config = initialize_workspace()
    initialize_database(config.database_path)
    store = ParquetStore(config.data_dir)
    store.write("daily_bars", daily_bars, year=2025)
    store.write("stock_basic", stock_basic)
    with transaction(config.database_path, immediate=True) as db:
        db.execute(
            """INSERT INTO strategies
            (id, version, yaml_content, content_hash, is_builtin, is_active)
            VALUES ('batch_strat', '1', '{}', 'hbatch', 0, 1)"""
        )
        snap = db.execute(
            """INSERT INTO daily_screening_snapshots
            (trade_date, strategy_id, auto_regime, effective_regime,
             is_manual_override, active_sub_strategy, universe_size)
            VALUES ('2025-06-03', 'batch_strat', 'BULL_LARGE', 'BULL_LARGE', 0, 'm', 1)
            RETURNING id"""
        ).fetchone()[0]
        db.execute(
            """INSERT INTO screening_candidates
            (snapshot_id, ts_code, rank_no, total_score,
             factor_breakdown_json, risk_tags_json)
            VALUES (?, '000001.SZ', 1, 90.0, '{}', '[]')""",
            (snap,),
        )
    token = "synthetic-batch-perf"
    with TestClient(
        create_app(8766, token, config),
        base_url="http://127.0.0.1:8766",
        headers={"X-Session-Token": token},
    ) as client:
        batch = client.post(
            "/api/v1/journal/trades/batch",
            json={
                "items": [
                    {
                        "ts_code": "000001.SZ",
                        "entry_date": "2025-06-03",
                        "entry_price": 10.0,
                        "entry_shares": 1000,
                        "snapshot_id": snap,
                    },
                    {
                        "ts_code": "000002.SZ",
                        "entry_date": "2025-06-03",
                        "entry_price": 20.0,
                        "entry_shares": 500,
                    },
                ],
                "mark_candidates_bought": True,
            },
        )
        assert batch.status_code == 201, batch.text
        assert batch.json()["created_count"] == 2

        # Linked candidate should automatically be marked BOUGHT.
        snap_detail = client.get(f"/api/v1/screening/snapshots/{snap}").json()
        assert snap_detail["candidates"][0]["user_action"] == "BOUGHT"

        # Filtering trades by strategy_id returns only the linked trade.
        filtered = client.get(
            "/api/v1/journal/trades?strategy_id=batch_strat"
        ).json()
        assert filtered["total"] == 1
        assert filtered["items"][0]["strategy_id"] == "batch_strat"

        # Performance endpoint returns rolling curve and KPIs.
        perf = client.get(
            "/api/v1/journal/performance?strategy_id=batch_strat&initial_capital=50000"
        )
        assert perf.status_code == 200, perf.text
        pbody = perf.json()
        assert pbody["has_trades"] is True
        assert pbody["capital_source"] == "USER"
        assert pbody["kpis"]["initial_capital"] == 50_000.0
        assert len(pbody["nav_series"]) >= 1
