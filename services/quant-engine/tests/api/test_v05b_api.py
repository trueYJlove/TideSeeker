import json
from datetime import date
from pathlib import Path

import polars as pl
import pytest
import yaml
from fastapi.testclient import TestClient

from quant_engine.config import initialize_workspace
from quant_engine.data.store import ParquetStore
from quant_engine.db.sqlite import initialize_database, transaction
from quant_engine.local_api import create_app


def _strategy_yaml(strategy_id: str) -> str:
    root = Path(__file__).resolve().parents[4]
    source = root / "strategies" / "builtin" / "a_share_regime_v1.yaml"
    document = yaml.safe_load(source.read_text(encoding="utf-8"))
    document["id"] = strategy_id
    return yaml.safe_dump(document, allow_unicode=True, sort_keys=False)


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
             risk_tags_json, user_action, user_note)
            VALUES (?, '000001.SZ', 1, 80.0, ?, '[]', NULL, NULL)""",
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

        builtin_id = "a_share_regime_v1"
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

        def fail_replace(_staged: Path, _destination: Path) -> None:
            raise PermissionError("injected strategy publish failure")

        with monkeypatch.context() as patcher:
            patcher.setattr(
                "quant_engine.api.routes.strategies.replace_staged_file", fail_replace
            )
            failed_update = client.put(
                f"/api/v1/strategies/{custom_id}",
                headers=headers,
                json={"yaml_content": changed_yaml},
            )
        assert failed_update.status_code == 500
        strategy_file = workspace / "strategies" / f"{custom_id}.yaml"
        assert strategy_file.read_text(encoding="utf-8") == old_yaml
        with transaction(config.database_path) as db:
            stored_yaml = db.execute(
                "SELECT yaml_content FROM strategies WHERE id=?", (custom_id,)
            ).fetchone()[0]
        assert stored_yaml == old_yaml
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
