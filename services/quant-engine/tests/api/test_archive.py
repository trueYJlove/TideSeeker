"""Archive operations must not destroy history, even across migration and races."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from fastapi.testclient import TestClient

from quant_engine.api.errors import ApiError
from quant_engine.api.strategy_service import load_strategy
from quant_engine.config import WorkspaceConfig, initialize_workspace
from quant_engine.data.store import ParquetStore
from quant_engine.db.repositories import ArchivedStrategyError, WorkspaceRepository
from quant_engine.db.sqlite import _MIGRATIONS, initialize_database, transaction
from quant_engine.local_api import create_app

_RUNS = "/api/v1/backtests"
_STRATEGIES = "/api/v1/strategies"
_BUILTIN = "a_share_mf_focus_v3"
_MOVE = {"archived": True, "expected_revision": 0}
_RESTORE = {"archived": False, "expected_revision": 1}


def _client(config: WorkspaceConfig) -> TestClient:
    return TestClient(
        create_app(8766, "archive-test", config),
        base_url="http://127.0.0.1:8766",
        headers={"X-Session-Token": "archive-test"},
    )


def test_v5_restore_keeps_data_and_cas_blocks_replay(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = initialize_workspace()
    path = config.database_path
    with transaction(path, immediate=True) as db:
        for migration in _MIGRATIONS[:5]:
            for statement in migration:
                db.execute(statement)
        db.execute("PRAGMA user_version=5")
        db.execute(
            """INSERT INTO backtest_runs
               (id, strategy_hash, artifact_dir, strategy_id, summary_metrics_json)
               VALUES ('old-run', 'old', 'missing', 'sample', ?)""",
            ('{"strategy_version":"original"}',),
        )
    initialize_database(path)
    with monkeypatch.context() as old_client:
        old_client.setattr("quant_engine.db.sqlite._MIGRATIONS", _MIGRATIONS[:5])
        with pytest.raises(ValueError, match="Unsupported database schema version 10"):
            initialize_database(path)
    initialize_database(path)
    repository = WorkspaceRepository(path)
    for i in range(3):
        repository.save_backtest(
            f"new-{i}",
            workspace / "missing",
            {"strategy_hash": "x", "strategy": "sample" if i < 2 else "other"},
        )
    with _client(config) as client:
        url = f"{_RUNS}/old-run/archive"
        assert client.put(f"{_RUNS}/none/archive", json=_MOVE).status_code == 404
        assert client.put(url, json={"archived": True}).status_code == 422
        assert client.put(url, json={**_MOVE, "purge": True}).status_code == 422
        # Both windows saw the same state before either clicked the button.
        with ThreadPoolExecutor(2) as executor:
            writes = [executor.submit(client.put, url, json=_MOVE) for _ in range(2)]
            assert sorted(f.result().status_code for f in writes) == [200, 409]
        for offset in (0, 1):
            page = client.get(
                f"{_RUNS}?strategy_id=sample&limit=1&offset={offset}"
            ).json()
            assert page["total"] == 2
            assert page["items"][0]["run_id"] == f"new-{1 - offset}"
        archived = client.get(f"{_RUNS}?archived=true").json()
        assert archived["total"] == 1
        run = archived["items"][0]
        assert run["strategy_version"] == "original"
        assert run["record_revision"] == 1 and run["archived_at"]
        # Missing artifacts do not prevent undo; restoring a row does not fake data.
        detail = client.get(f"{_RUNS}/old-run")
        assert detail.json()["error"]["code"] == "ARTIFACT_MISSING"
        assert client.put(url, json=_RESTORE).json() == {
            "record_revision": 2,
            "archived_at": None,
        }
        assert client.put(url, json=_MOVE).status_code == 409
        assert client.get(_RUNS).json()["total"] == 4
        assert client.get(f"{_RUNS}?archived=true").json()["total"] == 0


@pytest.mark.parametrize("enabled", [True, False])
def test_strategy_archiving_is_distinct_from_activation(
    workspace: Path, enabled: bool
) -> None:
    config = initialize_workspace()
    initialize_database(config.database_path)
    repository = WorkspaceRepository(config.database_path)
    sid = "archive_sample"
    endpoint = f"{_STRATEGIES}/{sid}"
    with _client(config) as client:
        builtin = client.get(f"{_STRATEGIES}/{_BUILTIN}").json()
        forbidden = client.put(
            f"{_STRATEGIES}/{_BUILTIN}/archive",
            json={
                **_MOVE,
                "expected_content_hash": builtin["metadata"]["content_hash"],
            },
        )
        assert forbidden.status_code == 403
        yaml = builtin["yaml_content"].replace(_BUILTIN, sid)
        if enabled:
            # Legacy file-only strategies must not reappear via YAML fallback.
            directory = config.root / "strategies"
            directory.mkdir(exist_ok=True)
            source = directory / f"{sid}.yaml"
            source.write_text(yaml, encoding="utf-8")
        else:
            created = client.post(
                _STRATEGIES,
                json={
                    "id": sid,
                    "yaml_content": yaml,
                    "is_active": False,
                },
            )
            assert created.status_code == 201
        metadata = client.get(endpoint).json()["metadata"]
        digest = metadata["content_hash"]
        command = {**_MOVE, "expected_content_hash": digest}
        archive = f"{endpoint}/archive"
        stale = client.put(archive, json={**command, "expected_content_hash": "0" * 64})
        assert stale.status_code == 409
        repository.save_backtest(
            "completed",
            workspace / "missing",
            {"strategy_hash": "old", "strategy": sid, "strategy_version": "legacy"},
        )
        repository.create_job("queued", "BACKTEST", {"strategy_id": sid})
        for status in ("QUEUED", "RUNNING"):
            repository.update_job("queued", status=status)
            conflict = client.put(archive, json=command)
            assert conflict.status_code == 409
            assert (
                conflict.json()["error"]["details"]["reason"] == "BACKTEST_IN_PROGRESS"
            )
            assert (
                client.put(f"{_RUNS}/completed/archive", json=_MOVE).status_code == 409
            )
        repository.update_job("queued", status="CANCELLED")
        assert client.put(archive, json=command).status_code == 200
        assert client.put(archive, json=command).status_code == 409
        assert sid not in [x["id"] for x in client.get(_STRATEGIES).json()["items"]]
        items = client.get(f"{_STRATEGIES}?archived=true").json()["items"]
        assert len(items) == 1 and items[0]["id"] == sid
        assert items[0]["is_active"] is False
        assert client.get(endpoint).json()["metadata"] == items[0]
        assert client.put(endpoint, json={"is_active": True}).status_code == 409
        assert (
            client.post(_STRATEGIES, json={"id": sid, "yaml_content": yaml}).status_code
            == 409
        )
        assert client.get(_RUNS).json()["items"][0]["strategy_version"] == "legacy"
        with pytest.raises(ApiError, match="archived"):
            load_strategy(sid, config.root, repository)
        with pytest.raises(ArchivedStrategyError):
            repository.create_job("late", "BACKTEST", {"strategy_id": sid})
        assert repository.get_job("late") is None
        response = client.put(
            archive, json={**_RESTORE, "expected_content_hash": digest}
        )
        assert response.status_code == 200
        restored = client.get(endpoint).json()["metadata"]
        assert restored["is_active"] is enabled
        assert restored["content_hash"] == digest
        assert restored["record_revision"] == 2
        assert client.put(archive, json=command).status_code == 409
        assert client.put(endpoint, json={"is_active": not enabled}).status_code == 200
        stale = client.put(archive, json={**command, "expected_revision": 2})
        assert stale.status_code == 409
        assert client.get(f"{_STRATEGIES}?archived=true").json()["total"] == 0


def test_archive_during_screening_cannot_replace_a_snapshot(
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
    sid = "race_probe"
    with _client(config) as client:
        source = client.get(f"{_STRATEGIES}/{_BUILTIN}").json()["yaml_content"]
        metadata = client.post(
            _STRATEGIES, json={"id": sid, "yaml_content": source.replace(_BUILTIN, sid)}
        ).json()["metadata"]
        run = {
            "strategy_id": sid,
            "trade_date": "2025-06-05",
            "manual_override": "BEAR_RISK_OFF",
        }
        url = "/api/v1/screening/run"
        snapshot_id = client.post(url, json=run).json()["snapshot_id"]
        assert snapshot_id is not None
        original = WorkspaceRepository.save_screen

        def archive_before_publish(*args: Any, **kwargs: Any) -> object:
            # The other window commits after computation but before publication.
            result = client.put(
                f"{_STRATEGIES}/{sid}/archive",
                json={**_MOVE, "expected_content_hash": metadata["content_hash"]},
            )
            assert result.status_code == 200
            return original(*args, **kwargs)

        monkeypatch.setattr(WorkspaceRepository, "save_screen", archive_before_publish)
        rejected = client.post(url, json=run)
        assert rejected.status_code == 409
        assert rejected.json()["error"]["details"]["reason"] == "STRATEGY_ARCHIVED"
        old = client.get(f"/api/v1/screening/snapshots/{snapshot_id}")
        assert old.status_code == 200
