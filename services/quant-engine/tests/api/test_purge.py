"""Permanent deletion is opt-in, scoped to a specific archived revision."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from fastapi.testclient import TestClient

from quant_engine.config import WorkspaceConfig, initialize_workspace
from quant_engine.data.store import ParquetStore
from quant_engine.db.repositories import ArchivedStrategyError, WorkspaceRepository
from quant_engine.db.sqlite import transaction
from quant_engine.local_api import create_app

_RUNS = "/api/v1/backtests"
_RUN = f"{_RUNS}/old"
_STRATEGIES = "/api/v1/strategies"
_STRATEGY = f"{_STRATEGIES}/sample"
_BUILTIN = "a_share_mf_focus_v3"
_ARCHIVE = {"archived": True, "expected_revision": 0}
_RESTORE = {"archived": False, "expected_revision": 1}
_DELETE = {"expected_revision": 1}


def _client(config: WorkspaceConfig) -> TestClient:
    return TestClient(
        create_app(8766, "purge-test", config),
        base_url="http://127.0.0.1:8766",
        headers={"X-Session-Token": "purge-test"},
    )


def _run(config: WorkspaceConfig, run_id: str = "old") -> Path:
    directory = config.root / "backtest_artifacts" / run_id
    directory.mkdir()
    audit = {"strategy": "sample", "strategy_hash": "hash", "run_id": run_id}
    (directory / "audit_summary.json").write_text(json.dumps(audit), encoding="utf-8")
    for name in ("daily_nav", "quantile_stats", "trades"):
        pl.DataFrame({"value": [1]}).write_parquet(directory / f"{name}.parquet")
    WorkspaceRepository(config.database_path).save_backtest(run_id, directory, audit)
    return directory


def _strategy(client: TestClient) -> tuple[str, int]:
    source = client.get(f"{_STRATEGIES}/{_BUILTIN}").json()["yaml_content"]
    created = client.post(
        _STRATEGIES,
        json={"id": "sample", "yaml_content": source.replace(_BUILTIN, "sample")},
    )
    assert created.status_code == 201, created.text
    meta = created.json()["metadata"]
    return meta["content_hash"], meta["record_revision"]


def test_only_archived_revision_can_remove_its_own_files(workspace: Path) -> None:
    config = initialize_workspace()
    repo = WorkspaceRepository(config.database_path)
    with _client(config) as client:
        old, other = _run(config), _run(config, "other")
        assert client.delete(_RUN).status_code == 422
        assert client.delete(_RUN, params={"expected_revision": 0}).status_code == 409
        assert client.put(f"{_RUN}/archive", json=_ARCHIVE).status_code == 200
        assert client.put(f"{_RUN}/archive", json=_RESTORE).status_code == 200
        assert (
            client.put(
                f"{_RUN}/archive", json={**_ARCHIVE, "expected_revision": 2}
            ).status_code
            == 200
        )
        assert client.delete(_RUN, params=_DELETE).status_code == 409
        repo.create_job("busy", "BACKTEST", {"strategy_id": "sample"})
        params = {"expected_revision": 3}
        busy = client.delete(_RUN, params=params)
        assert busy.json()["error"]["details"]["reason"] == "BACKTEST_IN_PROGRESS"
        repo.update_job("busy", status="CANCELLED")
        assert len(list(old.iterdir())) == 4
        with ThreadPoolExecutor(2) as pool:
            deletes = [
                pool.submit(client.delete, _RUN, params=params) for _ in range(2)
            ]
        responses = [task.result() for task in deletes]
        assert sorted(r.status_code for r in responses) == [200, 404]
        assert next(r.json() for r in responses if r.is_success) == {
            "deleted": True,
            "id": "old",
        }
        assert client.get(_RUN).status_code == 404
        assert not old.exists() and list(old.parent.iterdir()) == [other]
        assert len(list(other.iterdir())) == 4
        assert client.get(f"{_RUNS}?archived=true").json()["total"] == 0
        assert client.get(_RUNS).json()["items"][0]["run_id"] == "other"


@pytest.mark.parametrize(
    "failure", ["foreign", "unexpected", "shared", "link", "audit", "no-audit", "hash"]
)
def test_conflicts_are_non_destructive(workspace: Path, failure: str) -> None:
    config = initialize_workspace()
    with _client(config) as client:
        directory = _run(config)
        external = workspace / "data" / "personal"
        external.write_text("user data", encoding="utf-8")
        if failure == "unexpected":
            (directory / "notes.txt").touch()
        elif failure == "link":
            item = directory / "daily_nav.parquet"
            item.unlink()
            item.hardlink_to(external)
        elif failure == "no-audit":
            (directory / "audit_summary.json").unlink()
        elif failure == "hash":
            (directory / "audit_summary.json").write_text(
                '{"run_id":"old","strategy_hash":"other"}', encoding="utf-8"
            )
        elif failure == "audit":
            (directory / "audit_summary.json").write_text(
                '{"run_id":"somebody-else"}', encoding="utf-8"
            )
        elif failure == "shared":
            WorkspaceRepository(config.database_path).save_backtest(
                "shared", directory, {"strategy_hash": "hash"}
            )
        else:
            with transaction(config.database_path, immediate=True) as db:
                db.execute(
                    "UPDATE backtest_runs SET artifact_dir=? WHERE id='old'",
                    (str(external.parent),),
                )
        before = {entry.name: entry.read_bytes() for entry in directory.iterdir()}
        assert client.put(f"{_RUN}/archive", json=_ARCHIVE).status_code == 200
        result = client.delete(_RUN, params=_DELETE)
        assert result.status_code == 409
        assert result.json()["error"]["details"]["reason"] == "ARTIFACT_CONFLICT"
        assert client.put(f"{_RUN}/archive", json=_RESTORE).status_code == 200
        assert {
            entry.name: entry.read_bytes() for entry in directory.iterdir()
        } == before
        assert external.read_text(encoding="utf-8") == "user data"


def test_symlink_parent_is_rejected(workspace: Path) -> None:
    config = initialize_workspace()
    with _client(config) as client:
        directory = _run(config)
        destination = workspace / "elsewhere"
        directory.parent.rename(destination)
        try:
            directory.parent.symlink_to(destination, target_is_directory=True)
        except OSError:
            pytest.skip("Directory symlinks unavailable")
        assert client.put(f"{_RUN}/archive", json=_ARCHIVE).status_code == 200
        assert client.delete(_RUN, params=_DELETE).status_code == 409
        assert len(list((destination / "old").iterdir())) == 4


def test_pending_files_keep_a_retry_target_across_restart(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = initialize_workspace()
    repo = WorkspaceRepository(config.database_path)
    with _client(config) as client:
        directory = _run(config)
        assert client.put(f"{_RUN}/archive", json=_ARCHIVE).status_code == 200
        real_unlink = Path.unlink

        def locked(file: Path, *args: Any, **kwargs: Any) -> None:
            if file.name == "trades.parquet":
                raise PermissionError("locked")
            real_unlink(file, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "unlink", locked)
            result = client.delete(_RUN, params=_DELETE)
        assert result.status_code == 409
        assert result.json()["error"]["details"]["reason"] == "ARTIFACT_BUSY"
        assert not directory.exists()
        assert client.get(f"{_RUNS}?archived=true").json()["total"] == 1
    with _client(config) as reopened:
        rejected = reopened.put(f"{_RUN}/archive", json=_RESTORE)
        assert rejected.status_code == 409
        assert (
            rejected.json()["error"]["details"]["reason"] == "ARTIFACT_CLEANUP_PENDING"
        )
        with pytest.raises(ValueError, match="deletion is pending"):
            repo.save_backtest("old", directory, {"strategy_hash": "x"})
        assert reopened.delete(_RUN, params=_DELETE).status_code == 200
        assert not list(directory.parent.iterdir())
        assert repo.backtest_run("old") is None


def test_deleted_strategy_cannot_be_replayed_or_resurrected(workspace: Path) -> None:
    config = initialize_workspace()
    repo = WorkspaceRepository(config.database_path)
    with _client(config) as client:
        digest, revision = _strategy(client)
        assert revision == 0
        params = {**_DELETE, "expected_content_hash": digest}
        assert (
            client.delete(f"{_STRATEGIES}/{_BUILTIN}", params=params).status_code == 403
        )
        assert client.delete(_STRATEGY, params=_DELETE).status_code == 422
        assert (
            client.delete(
                _STRATEGY, params={**params, "expected_revision": 0}
            ).status_code
            == 409
        )
        archive = {**_ARCHIVE, "expected_content_hash": digest}
        assert client.put(f"{_STRATEGY}/archive", json=archive).status_code == 200
        assert (
            client.delete(
                _STRATEGY, params={**params, "expected_content_hash": "f" * 64}
            ).status_code
            == 409
        )
        assert client.delete(_STRATEGY, params=params).json() == {
            "deleted": True,
            "id": "sample",
        }
        assert client.get(_STRATEGY).status_code == 404
        assert client.get(f"{_STRATEGIES}?archived=true").json()["total"] == 0
        assert repo.strategy("sample") is None
        with pytest.raises(ArchivedStrategyError):
            repo.create_job("old-job", "BACKTEST", {"strategy_id": "sample"})
        with pytest.raises(ArchivedStrategyError):
            repo.save_backtest(
                "late", workspace / "late", {"strategy": "sample", "strategy_hash": "x"}
            )
        same, new_revision = _strategy(client)
        assert same == digest and new_revision > 1
        assert client.put(f"{_STRATEGY}/archive", json=archive).status_code == 409
        assert (
            client.put(
                f"{_STRATEGY}/archive",
                json={**archive, "expected_revision": new_revision},
            ).status_code
            == 200
        )
        assert client.delete(_STRATEGY, params=params).status_code == 409
        assert client.get(f"{_STRATEGIES}?archived=true").json()["total"] == 1


def test_backtest_even_in_recycle_bin_and_yaml_override_protect_strategy(
    workspace: Path,
) -> None:
    config = initialize_workspace()
    with _client(config) as client:
        digest, _ = _strategy(client)
        _run(config)
        assert (
            client.put(
                f"{_STRATEGY}/archive",
                json={**_ARCHIVE, "expected_content_hash": digest},
            ).status_code
            == 200
        )
        params = {**_DELETE, "expected_content_hash": digest}
        assert client.delete(_STRATEGY, params=params).status_code == 409
        assert client.put(f"{_RUN}/archive", json=_ARCHIVE).status_code == 200
        conflict = client.delete(_STRATEGY, params=params)
        assert conflict.json()["error"]["details"]["reason"] == "STRATEGY_IN_USE"
        assert client.delete(_RUN, params=_DELETE).status_code == 200
        original = workspace / "strategies" / "sample.yml"
        original.write_text("# user's YAML", encoding="utf-8")
        blocked = client.delete(_STRATEGY, params=params)
        assert blocked.json()["error"]["details"]["reason"] == "STRATEGY_SOURCE_EXISTS"
        assert original.read_text(encoding="utf-8") == "# user's YAML"
        original.rename(workspace / "saved.yml")
        assert client.delete(_STRATEGY, params=params).status_code == 200


@pytest.mark.parametrize("before_publish", [False, True])
def test_screening_and_purge_cannot_race_to_revive_a_deleted_strategy(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
    before_publish: bool,
) -> None:
    config = initialize_workspace()
    store = ParquetStore(config.data_dir)
    store.write("daily_bars", daily_bars, year=2025)
    store.write("stock_basic", stock_basic)
    url = "/api/v1/screening/run"
    run = {
        "strategy_id": "sample",
        "trade_date": "2025-06-05",
        "manual_override": "BEAR_RISK_OFF",
    }
    with _client(config) as client:
        digest, _ = _strategy(client)
        original = WorkspaceRepository.save_screen

        def purge() -> int:
            assert (
                client.put(
                    f"{_STRATEGY}/archive",
                    json={**_ARCHIVE, "expected_content_hash": digest},
                ).status_code
                == 200
            )
            return int(
                client.delete(
                    _STRATEGY, params={**_DELETE, "expected_content_hash": digest}
                ).status_code
            )

        if before_publish:

            def delete_before_write(*args: Any, **kwargs: Any) -> object:
                assert purge() == 200
                return original(*args, **kwargs)

            monkeypatch.setattr(WorkspaceRepository, "save_screen", delete_before_write)
            assert client.post(url, json=run).status_code == 409
            assert client.get(_STRATEGY).status_code == 404
            assert client.get("/api/v1/screening/snapshots").json()["total"] == 0
        else:
            assert client.post(url, json=run).json()["snapshot_id"] is not None
            assert purge() == 409
            assert client.get(f"{_STRATEGIES}?archived=true").json()["total"] == 1


@pytest.mark.parametrize("missing_root", [True, False])
def test_missing_artifacts_can_be_purged(workspace: Path, missing_root: bool) -> None:
    config = initialize_workspace()
    repo = WorkspaceRepository(config.database_path)
    with _client(config) as client:
        base = config.root / "backtest_artifacts"
        repo.save_backtest("old", base / "old", {"strategy_hash": "missing"})
        if missing_root:
            base.rmdir()
        assert client.put(f"{_RUN}/archive", json=_ARCHIVE).status_code == 200
        assert client.delete(_RUN, params=_DELETE).status_code == 200
        assert repo.backtest_run("old") is None


def test_legacy_references_require_positive_identity(workspace: Path) -> None:
    config = initialize_workspace()
    with _client(config) as client:
        digest, _ = _strategy(client)
        params = {**_DELETE, "expected_content_hash": digest}
        assert (
            client.put(
                f"{_STRATEGY}/archive",
                json={**_ARCHIVE, "expected_content_hash": digest},
            ).status_code
            == 200
        )
        repo = WorkspaceRepository(config.database_path)
        repo.save_backtest("old", config.root / "missing", {"strategy_hash": "x"})
        reason = client.delete(_STRATEGY, params=params).json()["error"]["details"]
        assert reason["reason"] == "LEGACY_REFERENCE_UNKNOWN"
        for sid in ("sample", "another"):
            with transaction(config.database_path, immediate=True) as db:
                db.execute(
                    "UPDATE backtest_runs SET summary_metrics_json=? WHERE id='old'",
                    (json.dumps({"strategy_id": sid}),),
                )
            result = client.delete(_STRATEGY, params=params)
            assert result.status_code == (409 if sid == "sample" else 200)
